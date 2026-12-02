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
from typing import Any, Callable

from .config import api_circuit_open, api_circuit_trip, resolve_diagnose

# 动作枚举：NL 意图 → A语言 DSL
ACTIONS: tuple[str, ...] = (
    "compare",   # 框架/后端对比
    "press",     # 并发压测
    "chunk",     # 切片
    "kb_eval",   # 知识库/图谱/本体论评测
    "eval",      # 套件评测
    "diagnose",  # 排错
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
    ("chunk", ["切片", "切块", "分块", "切分", "chunk", "split"]),
    ("kb_eval", ["知识库", "知识图谱", "本体论", "向量", "向量索引", "切片策略", "rag",
                 "knowledge base", "knowledge graph", "ontology"]),
    ("diagnose", ["诊断", "排错", "定位", "debug", "diagnose", "报错"]),
    ("eval", ["评测", "评估", "打分", "eval", "evaluate", "benchmark"]),
    ("list", ["列出", "有哪些", "清单", "list", "show"]),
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
            "dataset", "the", "a", "an", "and", "to", "of"}
    prefixes = ("帮我", "请", "把", "给", "用", "对", "跑", "测")
    out: list[str] = []
    for g in groups:
        toks: list[str] = []
        for t in re.split(r"\s+", g):
            tt = t
            for pre in prefixes:
                if tt.startswith(pre) and tt != pre:
                    tt = tt[len(pre):]
                    break
            if tt and tt not in stop and len(tt) <= 32:
                toks.append(tt)
        if toks:
            out.append("".join(toks))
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
    m_qps = re.search(r"(\d+)\s*(?:qps|每秒|并发|个并发)", low)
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
        params["suite"] = targets[0]

    return NLIntent(action=action, targets=targets, params=params,
                    confidence=0.7 if targets else 0.5, source="heuristic")


# --------------------------------------------------------------------------
# 后端二：大模型深度推理（OpenAI 兼容）
# --------------------------------------------------------------------------
_SYS = (
    "你是 A语言 的自然语言意图解析器。把用户对「智能体评测」的口语需求，"
    "解析成一个 JSON 对象，字段："
    '{"action": "<compare|press|chunk|kb_eval|eval|diagnose|list>", '
    '"targets": ["<目标名1>", ...], "params": {"<key>": <value>}, "confidence": <0~1>}。'
    "只输出 JSON，不要解释。动作定义：compare=对比多个后端/框架（targets 是后端名）；"
    "press=并发压测（params 用 qps/duration/concurrency）；chunk=文本切片（params 用 "
    "strategy（fixed/sentence/recursive/semantic/parent_child/ontology 之一）和 chunk_size/overlap）；"
    "kb_eval=知识库/知识图谱/本体论评测；eval=套件评测（params 用 suite）；"
    "diagnose=排错诊断；list=列出可用资源。"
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
            except json.JSONDecodeError:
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
                 use_cloud: bool = False) -> NLIntent:
    """把自然语言解析成意图。

    默认**本地优先**（毫秒级、离线可用——意图识别是轻量任务，不需要云端大模型）：
    1. 本地微调小模型（配置了 local_model 时）—— 零成本、毫秒级，7 类动作识别；
    2. 本地启发式（永远可用兜底）—— 关键词 + 规则，确定性。

    云端大模型做「深度推理」（理解复杂/模糊表述、补全参数消歧），需显式 use_cloud=True
    开启；开启且配置了 base_url + api_key 时优先走云端，失败回退本地（带熔断，
    失败后短时间内直接走本地，不反复卡 timeout）。

    source 字段如实标注最终用了哪一级（api / local_model / heuristic）。
    """
    api_err: dict[str, str] | None = None
    # 0) 云端大模型（显式 opt-in；带熔断）
    if use_cloud:
        b, k, m, _src = resolve_diagnose(base_url, api_key, model, provider)
        if b and k:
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
            api_err = {"api_skipped": "use_cloud=True 但未配置 base_url+api_key，走本地"}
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
    it.source = "heuristic(fallback)" if (api_err or local_err) else "heuristic"
    it.raw = {**(api_err or {}), **(local_err or {})}
    return it


# --------------------------------------------------------------------------
# 执行：NL 意图 → DSL
# --------------------------------------------------------------------------
_registry: dict[str, Any] = {}


def register(name: str, spec: Any) -> None:
    """把可 load() 的后端注册到自然语言可寻址的命名空间。"""
    _registry[name] = spec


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


def run(utterance: str, *, base_url: str | None = None, api_key: str | None = None,
        model: str | None = None, provider: str | None = None,
        timeout: float = 8.0, local_model: str | None = None,
        local_adapter: str | None = None, local_device: str = "auto",
        use_cloud: bool = False, **overrides: Any) -> Any:
    """解析自然语言并执行对应 DSL 操作。

    utterance 是自然语言句子；overrides 用于在运行时补齐/覆盖 params
    （例如显式传入 questions / docs / ontology / text / strategy）。
    local_model / local_adapter / local_device 透传给 parse_intent（本地微调小模型）。
    use_cloud=True 时才启用云端大模型做深度意图推理（默认本地，毫秒级）。
    返回对应 DSL 的报告对象（CompareReport / PressReport / ChunkingReport / KBReport / 列表）。
    """
    it = parse_intent(utterance, base_url=base_url, api_key=api_key,
                      model=model, provider=provider, timeout=timeout,
                      local_model=local_model, local_adapter=local_adapter,
                      local_device=local_device, use_cloud=use_cloud)
    params = dict(it.params)
    params.update(overrides)

    if it.action == "compare":
        from .compare import compare
        agents = _resolve_agents(it.targets)
        labels = params.pop("labels", None) or it.targets
        if "questions" not in params and "suite" not in params:
            params["questions"] = _COMPARE_DEFAULT_QUESTIONS
        return compare(*agents, labels=labels, **params)
    if it.action == "press":
        from .press import press
        agents = _resolve_agents(it.targets or ["mock"])
        questions = params.pop("questions", None) or ["默认问题"] * 10
        # 自然语言未显式指定 QPS 时用合理默认（否则 qps=1 × 10 题要等 10 秒）
        params.setdefault("qps", 100.0)
        return press(agents[0], questions, **params)
    if it.action == "chunk":
        from .rag import chunk
        text_arg = params.pop("text", None)
        if text_arg is None and it.targets:
            text_arg = it.targets[0]
        return chunk(text_arg or "", params.pop("strategy", "fixed"), **params)
    if it.action == "kb_eval":
        from .rag import eval_knowledge_base
        docs = params.pop("docs", None) or (it.targets or ["无内容"])
        return eval_knowledge_base(docs, **params)
    if it.action == "eval":
        from .eval import eval_suite
        suite_name = params.pop("suite", None) or (it.targets[0] if it.targets else None)
        if not suite_name:
            raise ValueError("eval 需要指定 suite（targets 或 params['suite']）")
        return eval_suite(None, suite_name, **params)
    if it.action == "diagnose":
        from .diagnose import diagnose
        return diagnose(use_cloud=use_cloud, **params)
    if it.action == "list":
        from .eval import list_suites, list_agents
        return {"suites": list_suites(), "agents": list_agents()}
    raise ValueError("未知动作 %r" % it.action)
