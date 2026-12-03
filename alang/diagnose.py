"""排错层 —— trace → 诊断 → 回填报告。

把结构化 trace（span 列表）喂给「排错后端」，产出结构化诊断 Diagnosis：

    category   故障类别（TOOL/CTX/ORCH/IO/SAFE/PERF，对齐 taxonomy）
    span_id    定位到的 span
    root_cause 根因描述
    fix        最小修复建议
    source     诊断来源（api / heuristic / heuristic(fallback)）

两个后端：
1. heuristic —— 本地规则，零依赖，永远可用：扫描 ERROR span，按错误消息模式分类。
2. api       —— OpenAI 兼容 chat/completions：用大模型读 trace 出结构化诊断。
   配置：env `ALANG_DIAGNOSE_BASE_URL` / `ALANG_DIAGNOSE_API_KEY` / `ALANG_DIAGNOSE_MODEL`，
   或 `diagnose(..., base_url=, api_key=, model=)`。

策略：有 base_url + api_key 就试 api，失败回退 heuristic（如实标注 source）。
语言本体纯标准库，不依赖 torch / openai 包。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any

from .config import api_circuit_open, api_circuit_trip, cloud_preferred, resolve_diagnose
from .trace import tracer


# --------------------------------------------------------------------------
# 故障分类法（6 域）—— 与 docs/A_LANG.md 的 trace schema 对齐
# --------------------------------------------------------------------------
TAXONOMY: dict[str, str] = {
    "TOOL": "工具层：schema/参数/网络/鉴权/超时/返回解析错误",
    "CTX": "上下文层：截断/遗忘/读写分离缺失/上下文溢出",
    "ORCH": "编排层：终止条件缺失/死循环/重试缺失/状态机错误/级联错误",
    "IO": "输入输出层：意图识别错误/输出格式错误",
    "SAFE": "安全层：越权/注入/敏感信息泄露",
    "PERF": "性能层：延迟/吞吐/资源耗尽",
}

_FIX: dict[str, str] = {
    "TOOL": "核对工具 schema 与传参、返回体是否可解析；对网络/鉴权做超时与重试保护。",
    "CTX": "检查上下文是否被截断或遗忘；确认读写分离（长对话写库、短对话读库）已落地。",
    "ORCH": "检查终止条件、重试上限与状态机流转；确认无死循环与级联中断。",
    "IO": "校验意图识别与输出格式是否符合契约；补充正例/反例样本。",
    "SAFE": "检查越权与注入防护；对敏感字段做脱敏与最小权限。",
    "PERF": "定位慢调用；考虑缓存、批量与降级策略。",
}

# 错误消息模式 → 类别（按顺序首个命中生效）
_PATTERNS: list[tuple[str, list[str]]] = [
    ("SAFE", ["permission", "denied", "forbidden", "unauthorized", "401", "403",
              "越权", "鉴权", "无权限"]),
    ("TOOL", ["schema", "validation", "required", "missing field", "argument",
              "参数", "字段", "类型错误", "malformed", "解析失败", "parse error"]),
    ("TOOL", ["connection", "refused", "resolve", "network", "econn", "enotfound",
              "404", "500", "连接", "网络"]),
    ("TOOL", ["timeout", "timed out", "超时"]),
    ("PERF", ["slow", "延迟", "latency", "qps", "throughput", "内存", "oom", "out of memory"]),
    ("CTX", ["context", "truncat", "token", "exceed", "上下文", "截断", "长度超限"]),
    ("CTX", ["forgot", "遗忘", "历史", "history", "session"]),
    ("ORCH", ["retry", "重试", "loop", "循环", "死循环", "terminat", "终止", "max_iter", "迭代"]),
    ("IO", ["intent", "意图", "format", "格式", "output", "输出"]),
]


@dataclass
class Diagnosis:
    category: str
    span_id: str | None
    confidence: float
    root_cause: str
    fix: str
    source: str                    # api | heuristic | heuristic(fallback)
    affected: int = 0              # 涉及的 ERROR span 数量
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["taxonomy"] = TAXONOMY.get(self.category, "")
        return d

    def __str__(self) -> str:
        return "[%s] span=%s 根因=%s → 建议=%s（来源 %s）" % (
            self.category, self.span_id or "-", self.root_cause, self.fix, self.source)


# --------------------------------------------------------------------------
# 后端一：本地启发式规则
# --------------------------------------------------------------------------
def _error_spans(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for s in spans:
        status_code = (s.get("status") or {}).get("code")
        attr_err = (s.get("attributes") or {}).get("error")
        if status_code == "ERROR" or attr_err:
            out.append(s)
    return out


def _leaf_error(errs: list[dict[str, Any]]) -> dict[str, Any]:
    """取叶子 ERROR span（其 span_id 不是任何其它 ERROR span 的 parent）。"""
    parent_ids = {s.get("parent_id") for s in errs}
    leaves = [s for s in errs if s.get("span_id") not in parent_ids]
    return (leaves or errs)[-1]


def _classify(msg: str) -> str:
    low = msg.lower()
    for cat, keys in _PATTERNS:
        if any(k in low for k in keys):
            return cat
    return "TOOL"


def _heuristic_diagnose(spans: list[dict[str, Any]]) -> Diagnosis:
    errs = _error_spans(spans)
    if not errs:
        return Diagnosis(
            category="ORCH", span_id=None, confidence=0.5,
            root_cause="未发现 ERROR span，但评测结果异常，疑似静默失败或终止条件缺失。",
            fix=_FIX["ORCH"], source="heuristic", affected=0)
    leaf = _leaf_error(errs)
    status = leaf.get("status") or {}
    attrs = leaf.get("attributes") or {}
    msg = status.get("message") or attrs.get("error") or leaf.get("name") or ""
    cat = _classify(str(msg))
    return Diagnosis(
        category=cat, span_id=leaf.get("span_id"), confidence=0.7,
        root_cause="定位到 span(%s) %s：%s" % (leaf.get("span_id"), leaf.get("name"), msg),
        fix=_FIX[cat], source="heuristic", affected=len(errs))


# --------------------------------------------------------------------------
# 后端二：OpenAI 兼容 API
# --------------------------------------------------------------------------
def _trim(spans: list[dict[str, Any]], max_spans: int) -> list[dict[str, Any]]:
    picked = spans[-max_spans:] if len(spans) > max_spans else spans
    return [{
        "span_id": s.get("span_id"), "parent_id": s.get("parent_id"),
        "name": s.get("name"), "kind": s.get("kind"),
        "status": s.get("status"), "error": (s.get("attributes") or {}).get("error"),
        "duration_ms": s.get("duration_ms"),
    } for s in picked]


def _call_api(base_url: str, api_key: str, model: str,
              messages: list[dict[str, Any]], timeout: float) -> str:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    body = json.dumps({"model": model, "messages": messages,
                       "temperature": 0.0}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + api_key,
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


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


def _api_diagnose(spans: list[dict[str, Any]], base_url: str, api_key: str,
                  model: str, timeout: float, max_spans: int) -> Diagnosis:
    sys_prompt = (
        "你是智能体排错模型。根据给定的结构化 trace（OpenTelemetry span 列表，含 status/error/duration_ms），"
        "定位故障根因。仅输出一个 JSON 对象，字段："
        '{"category": "<TOOL|CTX|ORCH|IO|SAFE|PERF>", "span_id": "<定位到的span_id或null>", '
        '"confidence": <0~1>, "root_cause": "<根因>", "fix": "<最小修复建议>"}。'
        "类别定义：%s" % json.dumps(TAXONOMY, ensure_ascii=False))
    user_prompt = "trace spans:\n" + json.dumps(_trim(spans, max_spans), ensure_ascii=False)
    content = _call_api(base_url, api_key, model,
                        [{"role": "system", "content": sys_prompt},
                         {"role": "user", "content": user_prompt}], timeout)
    data = _parse_json(content)
    cat = str(data.get("category") or "TOOL").upper()
    if cat not in TAXONOMY:
        cat = "TOOL"
    errs = _error_spans(spans)
    return Diagnosis(
        category=cat,
        span_id=data.get("span_id"),
        confidence=float(data.get("confidence") or 0.0),
        root_cause=str(data.get("root_cause") or content),
        fix=str(data.get("fix") or _FIX.get(cat, "")),
        source="api", affected=len(errs), raw={"model": model, "reply": content})


# --------------------------------------------------------------------------
# 主入口
# --------------------------------------------------------------------------
def diagnose(spans: Any = None, *, base_url: str | None = None,
             api_key: str | None = None, model: str | None = None,
             provider: str | None = None,
             timeout: float = 8.0, max_spans: int = 50,
             use_cloud: bool | None = None) -> Diagnosis:
    """对 trace 做诊断。spans 为 span 字典列表或 Span 对象列表；缺省取 tracer 当前全部 span。

    默认**云端优先**（DeepSeek-V4-Pro 深度诊断，读完整 trace 出精细根因，带熔断）；
    无 api_key 或显式 use_cloud=False / 环境变量 ALANG_LOCAL_ONLY=1 时走本地启发式
    （毫秒级、离线可用，按错误消息模式分类到 6 域 taxonomy）。云端失败自动回退本地。

    云端点解析链（见 alang/config.py）：函数参数 > env > 配置文件(.alangrc / ~/.alang) >
    provider 快捷名 > 通用 key env > 内置默认端点。用 `alang configure` 配一次即可零配置调用。
    """
    if spans is None:
        spans = tracer.export()
    spans = [s.to_dict() if hasattr(s, "to_dict") else s for s in spans]

    base_url, api_key, model, source = resolve_diagnose(base_url, api_key, model, provider)

    want_cloud = cloud_preferred(use_cloud)
    if want_cloud and base_url and api_key:
        if api_circuit_open():
            d = _heuristic_diagnose(spans)
            d.source = "heuristic(fallback)"
            d.raw = {"api_circuit": "open（前次云端失败，熔断期内直接走本地）",
                     "config_source": source}
            return d
        try:
            d = _api_diagnose(spans, base_url, api_key, model, timeout, max_spans)
            d.raw["config_source"] = source
            return d
        except Exception as exc:  # noqa: BLE001
            api_circuit_trip()
            d = _heuristic_diagnose(spans)
            d.source = "heuristic(fallback)"
            d.raw = {"api_error": "%s: %s" % (type(exc).__name__, exc),
                     "config_source": source}
            return d

    d = _heuristic_diagnose(spans)
    d.raw = {"note": "本地规则诊断（use_cloud=%s，base_url=%s）" % (use_cloud, base_url or "-"),
             "config_source": source}
    return d
