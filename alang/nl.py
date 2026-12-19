"""自然语言驱动层（nl）—— 一句话驱动 A语言 评测。

把「用户想比较某框架 / 压测 / 切片 / 评测知识库」这类自然语言，映射成 A语言 的 DSL 调用：

    from alang import nl
    nl.run("帮我比较 langgraph 和 llamaindex，题目用 finance")

架构（对应「本地微调模型做意图识别 + 大模型做深度推理」的分工）：

1. heuristic 后端 —— 扮演「本地微调意图识别模型」：关键词 + 规则，零依赖、确定性、
   永远可用，快速产出 {action, targets, params}（识别「要干什么」）。
2. api 后端 —— 扮演「大模型深度推理」：OpenAI 兼容接口，理解复杂/模糊表述，
   补全参数、消歧（推理「具体怎么干」）。

策略：有 base_url + api_key 就试 api，失败回退 heuristic（source 如实标注）。
语言本体纯标准库，不依赖 torch / openai 包。
"""
from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from .config import api_circuit_open, api_circuit_trip, cloud_preferred, resolve_diagnose

# 动作枚举：NL 意图 → A语言 DSL
ACTIONS: tuple[str, ...] = (
    "compare",   # 框架/后端对比
    "press",     # 并发压测
    "chunk",     # 切片
    "kb_eval",   # 知识库/图谱/本体论评测
    "eval",      # 套件评测
    "diagnose",  # 排错
    "algos",     # 算法目录（「有哪些算法」不该被 list 抢走）
    "tune",      # 知识库调参扫描 + 优化建议
    "review",    # 架构与产品评审（选型/过度设计/产品建议）
    "observe",   # 可观测性体检（trace → 慢/错/成本/成熟度）
    "list",      # 列出套件/适配器
)

# compare 未显式给题时的默认题集：只比延迟/错误（不做断言判分），
# 让「帮我比较 A 和 B」这类最自然的表达也能直接跑通。
_COMPARE_DEFAULT_QUESTIONS = (
    "帮我规划一次三天两晚的短途旅行",
    "把这段文本按句子切成块",
    "列出当前可用的评测套件",
)


# 动作关键词（中英）→ 动作名。按顺序首个命中生效。
_ACTION_PATTERNS: list[tuple[str, list[str]]] = [
    ("compare", ["比较", "对比", "横向", "谁好", "谁更", "pk", "compare", "vs", "versus"]),
    ("press", ["压测", "并发", "压力", "吞吐", "qps", "stress", "press", "load"]),
    ("review", ["架构", "评审", "产品建议", "产品定位", "商业化", "过度设计",
                "职责漂移", "规则过载", "踩坑", "review", "blueprint"]),
    ("tune", ["调优", "调参", "优化建议", "怎么优化", "如何优化", "扫描", "sweep", "tune"]),
    ("chunk", ["切片", "切块", "分块", "切分", "切成", "小块", "分段",
               "chunk", "split"]),
    ("kb_eval", ["知识库", "知识图谱", "本体论", "向量", "向量索引", "切片策略", "rag",
                 "knowledge base", "knowledge graph", "ontology"]),
    ("observe", ["可观测", "观测", "trace", "span", "链路", "关键路径", "p95", "慢在哪",
                 "瓶颈", "错误聚类", "失败聚类", "observability"]),
    ("diagnose", ["诊断", "排错", "定位", "debug", "diagnose", "报错"]),
    ("algos", ["算法", "algorithm", "algos"]),
    ("list", ["列出", "有哪些", "清单", "list", "show"]),
    ("eval", ["评测", "评估", "打分", "套件", "用例", "跑一下", "跑一遍",
              "eval", "evaluate", "benchmark", "suite"]),
]

# 目标分隔词（compare 多目标）
_TARGET_SEP = re.compile(r"[和与及、,，]|vs\.?|\band\b", re.IGNORECASE)

# 参数键别名归一化：大模型返回的任意键名 → DSL 规范键名
_PARAM_ALIASES: dict[str, str] = {
    "mode": "strategy", "length": "chunk_size", "size": "chunk_size",
    "chunk_len": "chunk_size", "overlap": "overlap",
    "suite_name": "suite", "dataset": "questions", "data": "questions",
    "q": "questions", "rate": "qps", "rps": "qps", "seconds": "duration",
    "concurrency": "concurrency", "text": "text",
}

# 切片策略值归一化：任意叫法 → 注册表名
_STRAT_ALIASES: dict[str, str] = {
    "固定长度": "fixed", "固定": "fixed", "fixed_length": "fixed", "fixed size": "fixed",
    "句子": "sentence", "sentence": "sentence", "句": "sentence",
    "递归": "recursive", "recursive": "recursive",
    "语义": "semantic", "semantic": "semantic",
    "父子": "parent_child", "父子块": "parent_child", "parent": "parent_child",
    "parent_child": "parent_child", "parent-child": "parent_child",
    "本体论": "ontology", "ontology": "ontology", "本体": "ontology",
}


def _normalize_params(params: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in params.items():
        k2 = _PARAM_ALIASES.get(str(k).lower(), str(k))
        if k2 == "strategy" and isinstance(v, str):
            v = _STRAT_ALIASES.get(v, v)
        out[k2] = v
    return out


@dataclass
class NLIntent:
    action: str
    targets: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.6
    source: str = "heuristic"
    raw: dict[str, Any] = field(default_factory=dict)

    def __repr__(self) -> str:
        return "<NLIntent %s targets=%s params=%s conf=%.2f %s>" % (
            self.action, self.targets, self.params, self.confidence, self.source)


# --------------------------------------------------------------------------
# 目标抽取（启发式）
# --------------------------------------------------------------------------
def _extract_quoted(text: str) -> list[str]:
    return re.findall(r"[《\"'「『]([^》\"'」』]+)[》\"'」』]", text)


# 数值/量词短语不是后端名：「qps 10，持续 1 秒」里的 10、持续 1 秒。
# 否则会被 _resolve_agents 当成适配器名送进桥接层（load("10") → import core）。
_QUANTITY_RE = re.compile(
    r"^(?:持续|时长|并发|每秒|大约|约|共)?\s*\d+(?:\.\d+)?\s*"
    r"(?:秒|s|ms|毫秒|分钟|min|qps|rps|字|字符|token|个|条|次|轮|题)?$",
    re.IGNORECASE)


def _is_quantity(tok: str) -> bool:
    """判断片段是不是「数字+单位」这类参数，而非目标名。"""
    return bool(_QUANTITY_RE.match(tok.strip()))


# 目标名尾部的评价性修饰：「mock2 的回答质量」里的「的回答质量」
_QUALIFIER_RE = re.compile(r"(?:的)?(?:回答|答案|输出|响应)?(?:质量|效果|表现|结果)$")


def _strip_qualifier(tok: str) -> str:
    """剥掉尾部的评价词；剥空了就原样返回（不制造空目标）。"""
    stripped = _QUALIFIER_RE.sub("", tok).strip()
    return stripped or tok


# 「评测 A 在 B 上跑一遍」：A 是被测对象，B 是套件名。启发式会把两者拼成一串，
# 这里按「在…上」拆开；否则 eval 动作只拿到一个既非 agent 也非套件的词。
_EVAL_SPLIT_RE = re.compile(
    r"^(.+?)在(.+?)(?:上|中|里)?(?:跑|执行|评测|评估)?(?:一遍|一下)?$")


def _split_eval_targets(tok: str) -> tuple[str | None, str | None]:
    """把「mock在agent_baseline上」拆成 (agent, suite)；拆不出就返回 (None, None)。"""
    m = _EVAL_SPLIT_RE.match(tok.strip())
    if not m:
        return None, None
    agent, suite = m.group(1).strip(), m.group(2).strip()
    return (agent, suite) if agent and suite else (None, None)


def _extract_targets(text: str, action: str) -> list[str]:
    quoted = _extract_quoted(text)
    if quoted:
        return quoted
    # 去掉动作关键词，留下目标片段
    remaining = text
    for _, keys in _ACTION_PATTERNS:
        for k in keys:
            remaining = re.sub(re.escape(k), " ", remaining, flags=re.IGNORECASE)
    groups = [g.strip() for g in _TARGET_SEP.split(remaining)]
    # 停用词（整体丢弃）与停用前缀（剥离）
    stop = {"帮我", "请", "一下", "这个", "那个", "的", "用", "跑", "测", "题", "题目",
            "数据", "把", "给", "对", "我", "你", "它", "我们", "这段", "文本",
            "dataset", "the", "a", "an", "and", "to", "of",
            # 独立度量词：从「mock 3 秒」里透出来的「秒」，不是目标名
            "秒", "毫秒", "分钟", "次", "条", "个", "字", "字符", "轮", "每"}
    prefixes = ("帮我", "请", "把", "给", "用", "对", "跑", "测")
    out: list[str] = []
    for g in groups:
        if _is_quantity(g):      # 整组就是「持续 1 秒」这类参数
            continue
        toks: list[str] = []
        for t in re.split(r"\s+", g):
            tt = t
            for pre in prefixes:
                if tt.startswith(pre) and tt != pre:
                    tt = tt[len(pre):]
                    break
            if tt and tt not in stop and len(tt) <= 32 and not _is_quantity(tt):
                toks.append(_strip_qualifier(tt))
        if toks:
            out.append(_strip_qualifier("".join(toks)))
    return out


# --------------------------------------------------------------------------
# 后端一：本地启发式意图识别（扮演本地微调意图模型）
# --------------------------------------------------------------------------
def _heuristic_intent(text: str) -> NLIntent:
    low = text.lower()
    action = "eval"
    for act, keys in _ACTION_PATTERNS:
        if any(k in low for k in keys):
            action = act
            break
    targets = _extract_targets(text, action)
    params: dict[str, Any] = {}

    # 数值参数抽取
    # 数值参数抽取：两种语序都要认（"10qps" 与 "qps 10"），否则自然语言里的限速会被静默丢掉
    m_qps = (re.search(r"(\d+)\s*(?:qps|rps|每秒|并发|个并发)", low)
             or re.search(r"(?:qps|rps|每秒|并发)\s*[=:：]?\s*(\d+)", low))
    if m_qps:
        params["qps"] = int(m_qps.group(1))
    m_dur = re.search(r"(\d+)\s*(?:秒|s\b|分钟)", low)
    if m_dur:
        params["duration"] = int(m_dur.group(1))
    m_size = re.search(r"(\d+)\s*(?:字|字符|token|长度)", low)
    if m_size:
        params["chunk_size"] = int(m_size.group(1))
    m_strat = re.search(r"(固定长度|句子|递归|语义|父子|本体论|fixed|sentence|recursive|semantic|parent|ontology)", low)
    if m_strat:
        params["strategy"] = _STRAT_ALIASES.get(m_strat.group(1), m_strat.group(1))

    # compare 默认 label 即 targets；eval/kb_eval 可能需要 suite
    if action == "compare" and not targets:
        targets = ["agent_a", "agent_b"]
    if action == "eval" and targets:
        agent, suite = _split_eval_targets(targets[0])
        if agent and suite:
            params["agent"] = agent
            params["suite"] = suite
        else:
            params["suite"] = targets[0]

    return NLIntent(action=action, targets=targets, params=params,
                    confidence=0.7 if targets else 0.5, source="heuristic",
                    raw={"text": text})


# --------------------------------------------------------------------------
# 后端二：大模型深度推理（OpenAI 兼容）
# --------------------------------------------------------------------------
_SYS = (
    "你是 A语言 的自然语言意图解析器。把用户对「智能体评测」的口语需求，"
    "解析成一个 JSON 对象，字段："
    '{"action": "<compare|press|chunk|kb_eval|eval|diagnose|algos|tune|review|observe|list>", '
    '"targets": ["<目标名1>", ...], "params": {"<key>": <value>}, "confidence": <0~1>}。'
    "只输出 JSON，不要解释。动作定义：compare=对比多个后端/框架（targets 是后端名）；"
    "press=并发压测（params 用 qps/duration/concurrency）；chunk=文本切片（params 用 "
    "strategy（fixed/sentence/recursive/semantic/parent_child/ontology 之一）和 chunk_size/overlap）；"
    "kb_eval=知识库/知识图谱/本体论评测；eval=套件评测（params 用 agent 与 suite，"
    "targets 给被测对象名）；"
    "diagnose=排错诊断；algos=算法目录（问「有哪些算法」）；list=列出可用资源；"
    "tune=知识库调参扫描（切片方式/向量维度）并给出优化建议（params 可给 docs/queries）；"
    "review=智能体架构与产品评审（params 可给 domain/pattern/purpose/tool_count/agent_count/"
    "symptoms（已踩的坑）/rule_count 等），会匹配真实项目踩坑案例与规则分层建议；"
    "observe=可观测性体检（params 可给 trace（JSONL/JSON 路径）、name、top、loop_threshold、"
    "slo_p95_ms、slo_error_rate），分析延迟/错误/成本/成熟度。"
)


def _call_api(base_url: str, api_key: str, model: str, text: str,
              timeout: float) -> str:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    body = json.dumps({"model": model, "temperature": 0.0,
                       "messages": [{"role": "system", "content": _SYS},
                                    {"role": "user", "content": text}]}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + api_key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"]


def _parse_json(text: str) -> dict[str, Any]:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:  # 刻意忽略：输出非 JSON，交回上层兜底
                pass
    return {}


def _api_intent(text: str, base_url: str, api_key: str, model: str,
                timeout: float) -> NLIntent:
    reply = _call_api(base_url, api_key, model, text, timeout)
    d = _parse_json(reply)
    action = str(d.get("action") or "eval")
    if action not in ACTIONS:
        action = "eval"
    return NLIntent(
        action=action,
        targets=[str(t) for t in (d.get("targets") or [])],
        params=_normalize_params(dict(d.get("params") or {})),
        confidence=float(d.get("confidence") or 0.0),
        source="api", raw={"model": model, "reply": reply})


# --------------------------------------------------------------------------
# 主入口：parse_intent / run
# --------------------------------------------------------------------------
def parse_intent(text: str, *, base_url: str | None = None, api_key: str | None = None,
                 model: str | None = None, provider: str | None = None,
                 timeout: float = 8.0, local_model: str | None = None,
                 local_adapter: str | None = None,
                 local_device: str = "auto",
                 use_cloud: bool | None = None) -> NLIntent:
    """把自然语言解析成意图。

    默认**云端优先**（DeepSeek-V4-Pro 深度推理，理解复杂/模糊表述、补全参数消歧）：
    0. 云端大模型（配置了 base_url + api_key 时）—— 深度推理；带熔断，
       失败/无 key 时自动回退本地，不联网、不报错；
    1. 本地微调小模型（配置了 local_model 时）—— 零成本、毫秒级，7 类动作识别；
    2. 本地启发式（永远可用兜底）—— 关键词 + 规则，确定性。

    use_cloud 控制是否云端优先：默认 None（跟随环境，云端优先）；
    显式 False 或环境变量 ALANG_LOCAL_ONLY=1 时强制本地（离线/测试/CI 零延迟）。
    无 api_key 时即使云端优先也会自动走本地，不会有联网等待。

    source 字段如实标注最终用了哪一级（api / local_model / heuristic）。
    """
    api_err: dict[str, str] | None = None
    api_attempted = False  # 真正尝试过云端才可能算 fallback；无 key 跳过不算
    want_cloud = cloud_preferred(use_cloud)
    # 0) 云端大模型（默认优先；带熔断，无 key 自动降级）
    if want_cloud:
        b, k, m, _src = resolve_diagnose(base_url, api_key, model, provider)
        if b and k:
            api_attempted = True
            if api_circuit_open():
                api_err = {"api_circuit": "open（前次云端失败，熔断期内直接走本地）"}
            else:
                try:
                    it = _api_intent(text, b, k, m, timeout)
                    it.raw["config_source"] = _src
                    return it
                except Exception as exc:  # noqa: BLE001
                    api_circuit_trip()
                    api_err = {"api_error": "%s: %s" % (type(exc).__name__, exc)}
        else:
            api_err = {"api_skipped": "云端优先但未配置 api_key，自动走本地（不联网）"}
    # 1) 本地微调小模型（惰性导入，语言本体不依赖 torch）
    if local_model:
        try:
            from .intent_model import local_intent
            it = local_intent(text, model_path=local_model, adapter_path=local_adapter,
                              device=local_device)
            if api_err:
                it.raw["api_error"] = api_err
            return it
        except Exception as exc:  # noqa: BLE001
            local_err = {"local_model_error": "%s: %s" % (type(exc).__name__, exc)}
    else:
        local_err = None
    # 3) 启发式兜底
    it = _heuristic_intent(text)
    # 只有「真正尝试过云端/本地模型且失败」才算 fallback；
    # 「无 key 跳过云端」是正常本地路径，保持 source=heuristic。
    real_fail = bool(local_err) or (api_attempted and bool(api_err))
    it.source = "heuristic(fallback)" if real_fail else "heuristic"
    # 保留原始话语：下游动作（review 症状匹配 / observe 找 trace 路径）都要用，
    # 之前这里只放了错误信息，导致自然语言里的路径和症状词被丢掉。
    it.raw = {"text": text, **(api_err or {}), **(local_err or {})}
    return it


# --------------------------------------------------------------------------
# 执行：NL 意图 → DSL
# --------------------------------------------------------------------------
_registry: dict[str, Any] = {}


def register(name: str, spec: Any) -> None:
    """把可 load() 的后端注册到自然语言可寻址的命名空间。"""
    _registry[name] = spec


def registry_lookup(name: str) -> Any:
    """供 load() 查询注册名。

    注册表必须是唯一命名空间：只有 nl 内部认、load() 不认，就会出现
    「register('mybot','mock') 成功，load('mybot') 报未知后端」的割裂。
    """
    return _registry.get(name)


def unregister(name: str) -> None:
    _registry.pop(name, None)


def clear_registry() -> None:
    _registry.clear()


def _resolve_agents(targets: list[str]) -> list[Any]:
    from .agent import load
    out = []
    for t in targets:
        if t in _registry:
            out.append(load(_registry[t]))
        else:
            out.append(load(t))
    return out


def _act_compare(it: Any, params: dict[str, Any], _cloud: bool | None) -> Any:
    from .compare import compare
    agents = _resolve_agents(it.targets)
    labels = params.pop("labels", None) or it.targets
    if "questions" not in params and "suite" not in params:
        params["questions"] = _COMPARE_DEFAULT_QUESTIONS
    return compare(*agents, labels=labels, **params)


def _act_press(it: Any, params: dict[str, Any], _cloud: bool | None) -> Any:
    from .press import press
    # press 只用第一个后端：只解析它，无关词（"qps 10" 的 10）不该炸掉整条命令
    agents = _resolve_agents((it.targets or ["mock"])[:1])
    questions = params.pop("questions", None) or ["默认问题"] * 10
    # 自然语言未显式指定 QPS 时用合理默认（否则 qps=1 × 10 题要等 10 秒）
    params.setdefault("qps", 100.0)
    return press(agents[0], questions, **params)


def _act_chunk(it: Any, params: dict[str, Any], _cloud: bool | None) -> Any:
    from .rag import chunk
    text_arg = params.pop("text", None)
    if text_arg is None and it.targets:
        text_arg = it.targets[0]
    return chunk(text_arg or "", params.pop("strategy", "fixed"), **params)


def _act_kb_eval(it: Any, params: dict[str, Any], _cloud: bool | None) -> Any:
    from .rag import eval_knowledge_base
    docs = params.pop("docs", None) or (it.targets or ["无内容"])
    return eval_knowledge_base(docs, **params)


def _act_eval(it: Any, params: dict[str, Any], _cloud: bool | None) -> Any:
    from .agent import load
    from .eval import eval_suite

    # 0.19.1 之前的实现写死 eval_suite(None, suite)：agent 永远是 None，
    # 于是「评测 mock 在 agent_baseline 上」任何环境都必败（与 --local-only 无关）。
    suite_name = params.pop("suite", None)
    agent_spec = params.pop("agent", None)
    targets = list(it.targets or [])
    if not suite_name and len(targets) == 1:
        suite_name = targets[0]
    if not agent_spec:
        agent_spec = next((t for t in targets if t != suite_name), None)
    if not suite_name:
        raise ValueError("eval 需要指定套件，例如「评测 mock 在 agent_baseline 上跑一遍」")
    if not agent_spec:
        raise ValueError("eval 需要指定被测 Agent（只给了套件 %r）：例如「评测 mock 在 %s 上跑一遍」"
                         % (suite_name, suite_name))
    return eval_suite(load(agent_spec), suite_name, **params)


def _act_algos(_it: Any, _params: dict[str, Any], _cloud: bool | None) -> Any:
    from .algos import list_algorithms
    return {"algorithms": list_algorithms()}


def _act_diagnose(it: Any, params: dict[str, Any], cloud: bool | None) -> Any:
    from .diagnose import diagnose
    return diagnose(use_cloud=cloud, **params)


def _act_review(it: Any, params: dict[str, Any], _cloud: bool | None) -> Any:
    from .architect import build_profile, guess_domain, guess_pattern, review_agent
    data = dict(params)
    raw = " ".join([str(it.raw.get("text") if isinstance(it.raw, dict) else "")] + list(it.targets))
    if not data.get("purpose"):
        data["purpose"] = it.targets[0] if it.targets else raw.strip()
    if not data.get("description"):
        data["description"] = raw.strip()
    if not data.get("domain"):
        data["domain"] = guess_domain(raw + " " + str(data.get("purpose", "")))
    if not data.get("pattern"):
        data["pattern"] = guess_pattern(raw)
    for k in ("agents", "tools", "checks", "rules"):
        if k in data:
            try:
                data[k] = int(data[k])
            except (TypeError, ValueError):
                data.pop(k, None)
    return review_agent(build_profile(data))


def _find_trace_path(text: str) -> str | None:
    from pathlib import Path
    for tok in re.split(r"[\s\"'“”‘’，,;；]+", text):
        cand = tok.strip().strip("()[]{}<>")
        if not cand:
            continue
        if cand.lower().endswith((".jsonl", ".json")) or "/" in cand or "\\" in cand:
            if Path(cand).is_file():
                return cand
    return None


def _act_observe(it: Any, params: dict[str, Any], _cloud: bool | None) -> Any:
    from .observe import demo_trace, observe
    raw = " ".join([str(it.raw.get("text") if isinstance(it.raw, dict) else "")] + list(it.targets))
    data = dict(params)
    trace = data.pop("trace", None) or data.pop("path", None) or _find_trace_path(raw)
    if not trace:
        for t in it.targets:
            s = str(t).strip()
            if s.lower().endswith((".jsonl", ".json")) or "/" in s or "\\" in s:
                trace = s
                break
    allowed = ("name", "slo_p95_ms", "slo_error_rate", "top", "loop_threshold")
    opts = {k: data[k] for k in allowed if k in data}
    for k in ("slo_p95_ms", "slo_error_rate", "top", "loop_threshold"):
        if k in opts:
            try:
                opts[k] = float(opts[k]) if "slo" in k else int(opts[k])
            except (TypeError, ValueError):
                opts.pop(k, None)
    if trace:
        return observe(trace, **opts)
    if any(w in raw.lower() for w in ("演示", "示例", "demo", "样例")):
        return observe(demo_trace(), **opts)
    raise ValueError("observe 需要一个 trace 文件（JSONL/JSON）：在话里给出路径，"
                     "或说「用演示 trace 分析可观测性」")


def _act_tune(_it: Any, params: dict[str, Any], _cloud: bool | None) -> Any:
    from .pipeline import KB_DOCS, KB_QUERIES
    from .tune import tune_kb
    docs = params.pop("docs", None) or KB_DOCS
    queries = params.pop("queries", None) or KB_QUERIES
    return tune_kb(docs, queries, **params)


def _act_list(it: Any, _params: dict[str, Any], _cloud: bool | None) -> Any:
    from .eval import list_agents, list_suites
    return {"suites": list_suites(), "agents": list_agents()}


# 动作名 → 执行函数。新增动作只需加一行，不必再往 run() 里塞 if。
_ACTIONS = {
    "compare": _act_compare,
    "press": _act_press,
    "chunk": _act_chunk,
    "kb_eval": _act_kb_eval,
    "eval": _act_eval,
    "diagnose": _act_diagnose,
    "algos": _act_algos,
    "tune": _act_tune,
    "review": _act_review,
    "observe": _act_observe,
    "list": _act_list,
}


def run(utterance: str, *, base_url: str | None = None, api_key: str | None = None,
        model: str | None = None, provider: str | None = None,
        timeout: float = 8.0, local_model: str | None = None,
        local_adapter: str | None = None, local_device: str = "auto",
        use_cloud: bool | None = None, **overrides: Any) -> Any:
    """解析自然语言并执行对应 DSL 操作。

    utterance 是自然语言句子；overrides 用于在运行时补齐/覆盖 params
    （例如显式传入 questions / docs / ontology / text / strategy）。
    local_model / local_adapter / local_device 透传给 parse_intent（本地微调小模型）。
    use_cloud 默认 None：云端优先（有 key 走 DeepSeek 深度推理，带熔断）；显式 False
    或 ALANG_LOCAL_ONLY=1 时强制本地毫秒级。无 key 自动降级本地，不联网。
    返回对应 DSL 的报告对象（CompareReport / PressReport / ChunkingReport / KBReport / 列表）。
    """
    it = parse_intent(utterance, base_url=base_url, api_key=api_key,
                      model=model, provider=provider, timeout=timeout,
                      local_model=local_model, local_adapter=local_adapter,
                      local_device=local_device, use_cloud=use_cloud)
    params = dict(it.params)
    params.update(overrides)
    handler = _ACTIONS.get(it.action)
    if handler is None:
        raise ValueError("未知动作 %r" % it.action)
    return handler(it, params, use_cloud)
