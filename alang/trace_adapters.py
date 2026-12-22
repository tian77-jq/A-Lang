"""Trace 适配器：把主流 Agent 框架的导出格式转成 A-Lang observe 能读的 span。

支持三类（纯标准库、无第三方依赖）：

1. **OTLP JSON / gen_ai.***：OpenTelemetry Collector、Pydantic AI、
   OpenAI Agents SDK（OTel exporter）、LangGraph（OTel）等导出的 `resourceSpans`。
2. **OpenAI Agents SDK tracing export**：`object` 为 `trace` / `trace.span`，
   带 `span_data`、`started_at`、`ended_at` 的 JSON。
3. **LangGraph / LangSmith runs**：带 `run_type`、`parent_run_id`、`start_time`、
   `end_time` 的运行列表。

统一输出 A-Lang 的扁平 span 字典（trace_id/span_id/parent_id/name/kind/start_ns/
end_ns/duration_ms/attributes/status），observe() 可直接消费。
"""
from __future__ import annotations

import datetime as _dt
import json
from typing import Any

TRACE_FORMATS = ("auto", "alang", "otlp", "openai-agents", "langgraph")


def _otel_value(v: Any) -> Any:
    """解开 OTLP AnyValue（{"stringValue": "..."} / {"intValue": "123"} 等）。"""
    if isinstance(v, dict):
        if "stringValue" in v:
            return v.get("stringValue")
        if "intValue" in v:
            try:
                return int(v.get("intValue"))
            except (TypeError, ValueError):
                return v.get("intValue")
        if "doubleValue" in v:
            try:
                return float(v.get("doubleValue"))
            except (TypeError, ValueError):
                return v.get("doubleValue")
        if "boolValue" in v:
            return bool(v.get("boolValue"))
        if "bytesValue" in v:
            return v.get("bytesValue")
        if "arrayValue" in v:
            arr = v.get("arrayValue") or {}
            vals = arr.get("values") if isinstance(arr, dict) else arr
            return [_otel_value(x) for x in (vals or [])]
        if "kvlistValue" in v:
            kv = v.get("kvlistValue") or {}
            items = kv.get("values") if isinstance(kv, dict) else kv
            return {str(x.get("key")): _otel_value(x.get("value"))
                    for x in (items or []) if isinstance(x, dict) and "key" in x}
        if len(v) == 1:
            return _otel_value(next(iter(v.values())))
        return v
    return v


def _flatten_attrs(attrs: Any) -> dict[str, Any]:
    """把 OTel attributes（列表或字典）统一成扁平 dict。"""
    if isinstance(attrs, dict):
        return {str(k): _otel_value(v) for k, v in attrs.items()}
    out: dict[str, Any] = {}
    if isinstance(attrs, list):
        for item in attrs:
            if not isinstance(item, dict) or "key" not in item:
                continue
            out[str(item["key"])] = _otel_value(item.get("value"))
    return out


def _num(v: Any) -> int | float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        if isinstance(v, int):
            return v
        if isinstance(v, float):
            return int(v) if v.is_integer() else v
        s = str(v).strip()
        if not s:
            return None
        f = float(s)
        return int(f) if f.is_integer() else f
    except (TypeError, ValueError):
        return None


def _map_genai_attrs(attrs: dict[str, Any]) -> dict[str, Any]:
    """把 OTel GenAI 语义约定字段映射成 A-Lang observe 认识的字段。"""
    out = dict(attrs)
    aliases = {
        "gen_ai.usage.input_tokens": "prompt_tokens",
        "gen_ai.usage.prompt_tokens": "prompt_tokens",
        "gen_ai.usage.output_tokens": "completion_tokens",
        "gen_ai.usage.completion_tokens": "completion_tokens",
        "gen_ai.usage.total_tokens": "total_tokens",
        "gen_ai.request.model": "model",
        "gen_ai.provider.name": "provider",
        "gen_ai.system": "provider",
    }
    for src, dst in aliases.items():
        if src in attrs and dst not in out:
            val = attrs[src]
            if dst.endswith("_tokens"):
                val = _num(val)
            out[dst] = val
    for key in ("gen_ai.usage.cached_input_tokens", "gen_ai.usage.cache_read.input_tokens",
                "gen_ai.usage.cache_read_input_tokens", "gen_ai.prompt.cached_tokens"):
        if key in attrs and "cached_input_tokens" not in out:
            val = _num(attrs[key])
            if val is not None:
                out["cached_input_tokens"] = val
    return out


def _to_float_seconds(v: Any) -> float | None:
    """时间字段可能是秒/毫秒/纳秒数字，也可能是 ISO 字符串。返回秒。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        # 常见量级判断：>1e17 纳秒，>1e11 毫秒，否则秒
        if abs(f) > 1e17:
            return f / 1e9
        if abs(f) > 1e11:
            return f / 1e3
        return f
    s = str(v).strip()
    if not s:
        return None
    try:
        f = float(s)
        return _to_float_seconds(f)
    except ValueError:
        pass
    try:
        iso = s.replace("Z", "+00:00")
        dt = _dt.datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _status_obj(code: Any, message: str = "") -> dict[str, Any]:
    """把 OTLP 数字状态码 / 字符串状态统一成 observe 能读的 status 对象。"""
    c = str(code).upper() if code is not None else ""
    if c in ("2", "ERROR", "STATUS_CODE_ERROR") or code == 2:
        return {"code": "ERROR", "message": message or ""}
    if c in ("1", "OK", "STATUS_CODE_OK") or code == 1:
        return {"code": "OK"}
    return {"code": "UNSET"}


def _build_span(*, trace_id: str, span_id: str, parent_id: str, name: str,
                kind: str, start_s: float | None, end_s: float | None,
                duration_ms: float | None, attrs: dict[str, Any],
                status: dict[str, Any], adapter: str) -> dict[str, Any]:
    span: dict[str, Any] = {
        "trace_id": trace_id, "span_id": span_id, "parent_id": parent_id,
        "name": name or "unnamed", "kind": kind or "",
        "attributes": attrs, "status": status, "events": [],
        "_adapter": adapter,
    }
    if start_s is not None:
        span["start_ns"] = int(round(start_s * 1e9))
    if end_s is not None:
        span["end_ns"] = int(round(end_s * 1e9))
    if duration_ms is not None:
        span["duration_ms"] = float(duration_ms)
    elif start_s is not None and end_s is not None:
        span["duration_ms"] = max(0.0, round((end_s - start_s) * 1000.0, 3))
    return span


def _kind_name(k: Any) -> str:
    m = {1: "INTERNAL", 2: "SERVER", 3: "CLIENT", 4: "PRODUCER", 5: "CONSUMER"}
    try:
        return m.get(int(k), str(k))
    except (TypeError, ValueError):
        return str(k) if k is not None else ""


# ---------------------------------------------------------------------------
# OTLP / OpenTelemetry（Pydantic AI、OpenAI Agents SDK OTel exporter、LangGraph）
# ---------------------------------------------------------------------------
def _otlp_scope_framework(scope_name: str, attrs: dict[str, Any]) -> str:
    s = scope_name.lower()
    if "pydantic" in s:
        return "pydantic-ai"
    if "openai" in s and ("agent" in s or "tracing" in s):
        return "openai-agents"
    if "langgraph" in s or "langchain" in s:
        return "langgraph"
    return "otlp"


def _adapt_otlp_span(sp: dict[str, Any], *, resource_attrs: dict[str, Any],
                     scope_name: str, default_trace: str = "") -> dict[str, Any]:
    attrs = _map_genai_attrs(_flatten_attrs(sp.get("attributes")))
    # 资源属性只在 span 自身没写时补 provider/service 信息（避免覆盖调用级 model）
    if resource_attrs:
        for k in ("gen_ai.system", "gen_ai.provider.name"):
            if k in resource_attrs and "provider" not in attrs:
                attrs["provider"] = resource_attrs[k]
    trace_id = str(sp.get("traceId") or sp.get("trace_id") or default_trace or "")
    span_id = str(sp.get("spanId") or sp.get("span_id") or "")
    parent_id = str(sp.get("parentSpanId") or sp.get("parent_span_id")
                    or sp.get("parentId") or "")
    start = _to_float_seconds(sp.get("startTimeUnixNano")
                              if sp.get("startTimeUnixNano") is not None
                              else sp.get("start_time_unix_nano"))
    end = _to_float_seconds(sp.get("endTimeUnixNano")
                            if sp.get("endTimeUnixNano") is not None
                            else sp.get("end_time_unix_nano"))
    dur = sp.get("duration_ms")
    dur = _num(dur) if dur is not None else None
    if start is not None and dur is not None and end is None:
        end = start + float(dur) / 1000.0
    st = sp.get("status")
    status = _status_obj(st.get("code") if isinstance(st, dict) else st,
                         str(st.get("message") or "") if isinstance(st, dict) else "")
    attrs.setdefault("_scope", scope_name)
    return _build_span(
        trace_id=trace_id, span_id=span_id, parent_id=parent_id,
        name=str(sp.get("name") or sp.get("span_name") or "unnamed"),
        kind=_kind_name(sp.get("kind")),
        start_s=start, end_s=end, duration_ms=float(dur) if dur is not None else None,
        attrs=attrs, status=status,
        adapter=_otlp_scope_framework(scope_name, attrs),
    )


def _adapt_otlp_envelope(data: dict[str, Any]) -> list[dict[str, Any]]:
    spans: list[dict[str, Any]] = []
    resource_spans = data.get("resourceSpans") or data.get("resource_spans") or []
    for rs in resource_spans:
        if not isinstance(rs, dict):
            continue
        resource = rs.get("resource") or {}
        resource_attrs = _flatten_attrs(resource.get("attributes"))
        scopes = rs.get("scopeSpans") or rs.get("scope_spans") or []
        for ss in scopes:
            if not isinstance(ss, dict):
                continue
            scope = ss.get("scope") or ss.get("instrumentationScope") or {}
            scope_name = str(scope.get("name") or "") if isinstance(scope, dict) else ""
            for sp in ss.get("spans") or []:
                if isinstance(sp, dict):
                    spans.append(_adapt_otlp_span(
                        sp, resource_attrs=resource_attrs, scope_name=scope_name))
    return spans


def adapt_otlp(data: Any) -> list[dict[str, Any]]:
    """把 OTLP JSON 或扁平 OTel span 列表转成 A-Lang span 列表。"""
    if isinstance(data, dict) and ("resourceSpans" in data or "resource_spans" in data):
        return _adapt_otlp_envelope(data)
    raw_items: list[Any] = []
    if isinstance(data, dict):
        if isinstance(data.get("spans"), list):
            raw_items = data["spans"]
        elif "spanId" in data or "span_id" in data or "traceId" in data:
            raw_items = [data]
    elif isinstance(data, (list, tuple)):
        raw_items = list(data)
    out: list[dict[str, Any]] = []
    for sp in raw_items:
        if not isinstance(sp, dict):
            continue
        # 兼容 {"resourceSpans": ...} 嵌套在 list 中
        if "resourceSpans" in sp or "resource_spans" in sp:
            out.extend(_adapt_otlp_envelope(sp))
            continue
        # 兼容单个 {"scopeSpans": ...} 片段
        if "scopeSpans" in sp or "scope_spans" in sp:
            out.extend(_adapt_otlp_envelope({"resourceSpans": [sp]}))
            continue
        scope_name = str((sp.get("scope") or {}).get("name") or "") \
            if isinstance(sp.get("scope"), dict) else str(sp.get("instrumentation_scope") or "")
        out.append(_adapt_otlp_span(sp, resource_attrs={}, scope_name=scope_name))
    return out


# ---------------------------------------------------------------------------
# OpenAI Agents SDK tracing export
# ---------------------------------------------------------------------------
def _openai_usage(span_data: dict[str, Any], top: dict[str, Any]) -> dict[str, Any]:
    attrs: dict[str, Any] = {}
    usage = span_data.get("usage") if isinstance(span_data.get("usage"), dict) else None
    if usage is None:
        usage = top.get("usage") if isinstance(top.get("usage"), dict) else {}
    if isinstance(usage, dict):
        for src, dst in (("input_tokens", "prompt_tokens"),
                         ("prompt_tokens", "prompt_tokens"),
                         ("output_tokens", "completion_tokens"),
                         ("completion_tokens", "completion_tokens"),
                         ("total_tokens", "total_tokens")):
            if src in usage and dst not in attrs:
                v = _num(usage[src])
                if v is not None:
                    attrs[dst] = v
        details = usage.get("input_tokens_details") or usage.get("prompt_tokens_details") or {}
        if isinstance(details, dict) and details.get("cached_tokens") is not None:
            v = _num(details.get("cached_tokens"))
            if v is not None:
                attrs["cached_input_tokens"] = v
    if span_data.get("model"):
        attrs["model"] = str(span_data["model"])
    elif top.get("model"):
        attrs["model"] = str(top["model"])
    # 保留响应/工具信息，方便 observe 做失败归因
    for k in ("name", "type", "tool_name", "handoffs", "tools", "response_id", "request_id"):
        if k in span_data and k not in ("name", "type"):
            attrs["openai_agents." + k] = span_data[k]
    return attrs


def _collect_openai_children(node: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key in ("spans", "children"):
        if isinstance(node.get(key), list):
            out.extend(_openai_trace_spans(node[key]))
    return out


def _openai_trace_spans(node: Any, fallback_trace: str = "") -> list[dict[str, Any]]:
    if isinstance(node, list):
        out: list[dict[str, Any]] = []
        for x in node:
            out.extend(_openai_trace_spans(x, fallback_trace))
        return out
    if not isinstance(node, dict):
        return []
    obj = str(node.get("object") or "")
    if isinstance(node.get("traces"), list):
        out = []
        for t in node["traces"]:
            out.extend(_openai_trace_spans(t, fallback_trace))
        return out
    trace_id = str(node.get("trace_id") or node.get("traceId")
                   or (node.get("id") if obj == "trace" else "") or fallback_trace or "")
    if obj == "trace" or ("id" in node and "span_data" not in node
                          and "started_at" not in node and isinstance(node.get("workflow_name"), str)):
        out = []
        for child in node.get("spans") or []:
            out.extend(_openai_trace_spans(child, trace_id))
        return out
    if "span_data" not in node and not obj.startswith("trace.") and "started_at" not in node:
        return _collect_openai_children(node)
    span_data = node.get("span_data") if isinstance(node.get("span_data"), dict) else {}
    attrs = _openai_usage(span_data, node)
    err = node.get("error")
    status = {"code": "ERROR", "message": str(err)} if err else {"code": "OK"}
    start = _to_float_seconds(node.get("started_at") if node.get("started_at") is not None
                              else node.get("start_time"))
    end = _to_float_seconds(node.get("ended_at") if node.get("ended_at") is not None
                            else node.get("end_time"))
    dur = _num(node.get("duration_ms"))
    span = _build_span(
        trace_id=trace_id,
        span_id=str(node.get("span_id") or node.get("id") or ""),
        parent_id=str(node.get("parent_id") or node.get("parentId") or ""),
        name=str(span_data.get("name") or span_data.get("type")
                 or node.get("name") or "openai-agent-span"),
        kind=str(span_data.get("type") or obj or "span"),
        start_s=start, end_s=end,
        duration_ms=float(dur) if dur is not None else None,
        attrs=attrs, status=status, adapter="openai-agents",
    )
    out = [span]
    for child in node.get("spans") or node.get("children") or []:
        out.extend(_openai_trace_spans(child, trace_id))
    return out


def adapt_openai_agents(data: Any) -> list[dict[str, Any]]:
    """把 OpenAI Agents SDK tracing export（trace / span / span_data）转成 A-Lang span。"""
    if isinstance(data, str):
        data = json.loads(data)
    out: list[dict[str, Any]] = []
    if isinstance(data, dict) and isinstance(data.get("spans"), list):
        # 兼容 {"trace_id": ..., "spans": [...]}
        tid = str(data.get("trace_id") or data.get("id") or "")
        for s in data["spans"]:
            if isinstance(s, dict):
                if not s.get("trace_id"):
                    s = dict(s)
                    s["trace_id"] = tid
                out.extend(_openai_trace_spans(s, tid))
        return out
    return _openai_trace_spans(data)


# ---------------------------------------------------------------------------
# LangGraph / LangSmith runs
# ---------------------------------------------------------------------------
def adapt_langgraph(data: Any) -> list[dict[str, Any]]:
    """把 LangSmith/LangGraph run 列表或 OTel trace 转成 A-Lang span。"""
    if isinstance(data, str):
        data = json.loads(data)
    if isinstance(data, dict) and ("resourceSpans" in data or "resource_spans" in data):
        return adapt_otlp(data)
    runs: list[Any] = []
    if isinstance(data, dict):
        if any(k in data for k in ("runs", "traces", "spans")):
            runs = list(data.get("runs") or data.get("traces") or data.get("spans") or [])
        elif any(k in data for k in ("run_type", "start_time", "parent_run_id")):
            runs = [data]
        elif "id" in data and ("name" in data or "trace_id" in data):
            runs = [data]
    elif isinstance(data, (list, tuple)):
        runs = list(data)
    out: list[dict[str, Any]] = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        if "resourceSpans" in run or "scopeSpans" in run:
            spans = adapt_otlp(run)
            for s in spans:
                s["_adapter"] = "langgraph"
            out.extend(spans)
            continue
        meta = {}
        extra = run.get("extra")
        if isinstance(extra, dict):
            meta = extra.get("metadata") if isinstance(extra.get("metadata"), dict) else {}
        attrs: dict[str, Any] = {}
        model = (meta.get("ls_model_name") or meta.get("model")
                 or run.get("model") or run.get("model_name"))
        if model:
            attrs["model"] = str(model)
        provider = meta.get("ls_provider") or meta.get("provider")
        if provider:
            attrs["provider"] = str(provider)
        for src, dst in (("prompt_tokens", "prompt_tokens"), ("input_tokens", "prompt_tokens"),
                         ("completion_tokens", "completion_tokens"),
                         ("output_tokens", "completion_tokens"),
                         ("total_tokens", "total_tokens")):
            if run.get(src) is not None and dst not in attrs:
                v = _num(run[src])
                if v is not None:
                    attrs[dst] = v
        usage = run.get("usage") if isinstance(run.get("usage"), dict) else {}
        for src, dst in (("input_tokens", "prompt_tokens"), ("prompt_tokens", "prompt_tokens"),
                         ("output_tokens", "completion_tokens"),
                         ("completion_tokens", "completion_tokens"),
                         ("total_tokens", "total_tokens")):
            if usage.get(src) is not None and dst not in attrs:
                v = _num(usage[src])
                if v is not None:
                    attrs[dst] = v
        if run.get("run_type"):
            attrs["langsmith.run_type"] = run["run_type"]
        err = run.get("error")
        status = {"code": "ERROR", "message": str(err)} if err else {"code": "OK"}
        start = _to_float_seconds(run.get("start_time"))
        end = _to_float_seconds(run.get("end_time"))
        dur = _num(run.get("duration_ms"))
        out.append(_build_span(
            trace_id=str(run.get("trace_id") or run.get("traceId") or ""),
            span_id=str(run.get("id") or run.get("span_id") or ""),
            parent_id=str(run.get("parent_run_id") or run.get("parent_id") or ""),
            name=str(run.get("name") or run.get("run_type") or "run"),
            kind=str(run.get("run_type") or ""),
            start_s=start, end_s=end,
            duration_ms=float(dur) if dur is not None else None,
            attrs=attrs, status=status, adapter="langgraph",
        ))
    return out


# ---------------------------------------------------------------------------
# 自动检测 & 统一入口
# ---------------------------------------------------------------------------
def detect_format(data: Any) -> str:
    """检测 trace 数据格式；无法识别时返回 alang（保持原样交给 observe）。"""
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return "alang"
    if isinstance(data, dict):
        if "resourceSpans" in data or "resource_spans" in data:
            return "otlp"
        if "scopeSpans" in data or "scope_spans" in data:
            return "otlp"
        if "span_data" in data or str(data.get("object") or "").startswith("trace"):
            return "openai-agents"
        if "run_type" in data or ("parent_run_id" in data and "start_time" in data):
            return "langgraph"
        if isinstance(data.get("runs"), list):
            return "langgraph"
        if isinstance(data.get("traces"), list):
            return detect_format(data["traces"])
        if isinstance(data.get("spans"), list):
            return detect_format(data["spans"])
        return "alang"
    if isinstance(data, (list, tuple)) and data:
        for item in data:
            if not isinstance(item, dict):
                continue
            fmt = detect_format(item)
            if fmt != "alang":
                return fmt
            if "startTimeUnixNano" in item or "spanId" in item or "traceId" in item:
                return "otlp"
    return "alang"


def adapt_trace(data: Any, fmt: str = "auto") -> list[dict[str, Any]]:
    """按格式适配 trace；未知/ALang 原生格式返回原列表内容（不做破坏性转换）。"""
    if fmt == "auto":
        fmt = detect_format(data)
    if fmt == "alang":
        if isinstance(data, dict):
            return [data]
        return list(data) if isinstance(data, (list, tuple)) else []
    if fmt == "otlp":
        return adapt_otlp(data)
    if fmt == "openai-agents":
        return adapt_openai_agents(data)
    if fmt == "langgraph":
        return adapt_langgraph(data)
    raise ValueError("未知 trace 格式 %r；可选：%s" % (fmt, ", ".join(TRACE_FORMATS)))