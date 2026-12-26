"""Trace 适配器：把主流 Agent 框架的导出格式转成 A-Lang observe 能读的 span。

支持四类（纯标准库、无第三方依赖）：

1. **OTLP JSON / gen_ai.* **：OpenTelemetry Collector、Pydantic AI、
   OpenAI Agents SDK（OTel exporter）、LangGraph（OTel）等导出的 `resourceSpans`。
2. **OpenAI Agents SDK tracing export**：`object` 为 `trace` / `trace.span`，
   带 `span_data`、`started_at`、`ended_at` 的 JSON。
3. **LangGraph / LangSmith runs**：带 `run_type`、`parent_run_id`、`start_time`、
   `end_time` 的运行列表。
4. **smolagents AgentMemory 快照**：`agent.memory.get_full_steps()` 的 JSON 数组，
   可一份变成一条 trace，也可 JSONL 每行一份运行记录（一行一个数组）。
5. **Google ADK Event / Session JSON**：`events[].content.parts[]` 中的
   thought、text、function_call、function_response 全量解析，并行工具调用不丢，
   thought 不充当最终答案。

统一输出 A-Lang 的扁平 span 字典（trace_id/span_id/parent_id/name/kind/start_ns/
end_ns/duration_ms/attributes/status），observe() 可直接消费。
"""
from __future__ import annotations

import datetime as _dt
import json
from typing import Any

TRACE_FORMATS = ("auto", "alang", "otlp", "openai-agents", "langgraph", "smolagents", "google-adk")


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
# smolagents AgentMemory 快照（get_full_steps / get_succinct_steps）
# ---------------------------------------------------------------------------
def _smol_step_kind(step: Any) -> str:
    """识别 smolagents MemoryStep.dict() 的四种步骤；不是则返回空串。"""
    if not isinstance(step, dict):
        return ""
    if "step_number" in step and any(
            k in step for k in ("timing", "model_output", "tool_calls", "action_output",
                                "code_action", "observations", "is_final_answer")):
        return "action"
    if "plan" in step and "timing" in step and "model_output_message" in step:
        return "planning"
    if "task" in step and set(step).issubset({"task", "task_images"}):
        return "task"
    if set(step) == {"output"}:
        return "final"
    return ""


def _smol_run_like(items: Any) -> bool:
    if not isinstance(items, (list, tuple)) or not items:
        return False
    kinds = [_smol_step_kind(x) for x in items]
    return any(k in ("action", "planning") for k in kinds)


def _is_smolagents_payload(data: Any) -> bool:
    if isinstance(data, dict):
        if isinstance(data.get("steps"), list) and _smol_run_like(data["steps"]):
            return True
        runs = data.get("runs")
        if isinstance(runs, list):
            return any((isinstance(r, (list, tuple)) and _smol_run_like(r))
                       or (isinstance(r, dict) and isinstance(r.get("steps"), list)
                           and _smol_run_like(r["steps"])) for r in runs)
        return False
    if isinstance(data, (list, tuple)) and data:
        if _smol_run_like(data):
            return True
        return any((isinstance(x, (list, tuple)) and _smol_run_like(x))
                   or (isinstance(x, dict) and isinstance(x.get("steps"), list)
                       and _smol_run_like(x["steps"])) for x in data)
    return False


def _smol_timing(step: dict[str, Any]) -> tuple[float | None, float | None, float | None]:
    timing = step.get("timing")
    if not isinstance(timing, dict):
        return None, None, None
    start = _to_float_seconds(timing.get("start_time"))
    end = _to_float_seconds(timing.get("end_time"))
    dur_s = _num(timing.get("duration"))
    dur_ms = max(0.0, float(dur_s) * 1000.0) if dur_s is not None else None
    if start is not None and end is None and dur_s is not None:
        end = start + float(dur_s)
    if start is None or end is None:
        return start, end, dur_ms
    if dur_ms is None:
        dur_ms = max(0.0, (end - start) * 1000.0)
    return start, end, dur_ms


def _smol_usage(step: dict[str, Any]) -> dict[str, Any]:
    usage = step.get("token_usage")
    if not isinstance(usage, dict):
        msg = step.get("model_output_message")
        usage = msg.get("token_usage") if isinstance(msg, dict) else None
    if not isinstance(usage, dict):
        return {}
    prompt = _num(usage.get("input_tokens"))
    if prompt is None:
        prompt = _num(usage.get("prompt_tokens"))
    completion = _num(usage.get("output_tokens"))
    if completion is None:
        completion = _num(usage.get("completion_tokens"))
    total = _num(usage.get("total_tokens"))
    if total is None and (prompt is not None or completion is not None):
        total = (prompt or 0) + (completion or 0)
    attrs: dict[str, Any] = {}
    if prompt is not None:
        attrs["prompt_tokens"] = prompt
    if completion is not None:
        attrs["completion_tokens"] = completion
    if total is not None:
        attrs["total_tokens"] = total
    return attrs


def _smol_model(step: dict[str, Any]) -> str:
    msg = step.get("model_output_message") if isinstance(step.get("model_output_message"), dict) else {}
    candidates = [step, msg]
    raw = msg.get("raw") if isinstance(msg.get("raw"), dict) else None
    if raw:
        candidates.append(raw)
        for nested_key in ("response", "model_response", "data"):
            nested = raw.get(nested_key)
            if isinstance(nested, dict):
                candidates.append(nested)
    for obj in candidates:
        for key in ("model", "model_name", "model_id"):
            val = obj.get(key)
            if val not in (None, ""):
                return str(val)
    return ""


def _smol_error_text(err: Any) -> str:
    if isinstance(err, dict):
        parts: list[str] = []
        for key in ("type", "error_type", "class"):
            if err.get(key):
                parts.append(str(err[key]))
                break
        for key in ("message", "msg", "error", "detail"):
            if err.get(key):
                parts.append(str(err[key]))
                break
        if not parts:
            try:
                parts.append(json.dumps(err, ensure_ascii=False))
            except (TypeError, ValueError):
                parts.append(str(err))
        return ": ".join(parts)[:300]
    return str(err)[:300]


def _smol_preview(value: Any, limit: int = 240) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _iter_smol_runs(data: Any):
    """产出 (显式 trace_id, steps)；支持单 run、run 列表、JSONL 多行数组与 steps 包装。"""
    if isinstance(data, dict):
        if isinstance(data.get("steps"), list):
            tid = str(data.get("trace_id") or data.get("run_id") or data.get("id") or "")
            yield tid, data["steps"]
        elif isinstance(data.get("runs"), list):
            for item in data["runs"]:
                if isinstance(item, (list, tuple)):
                    yield "", list(item)
                elif isinstance(item, dict) and isinstance(item.get("steps"), list):
                    tid = str(item.get("trace_id") or item.get("run_id") or item.get("id") or "")
                    yield tid, item["steps"]
        return
    if not isinstance(data, (list, tuple)):
        return
    if _smol_run_like(data):
        yield "", list(data)
        return
    for item in data:
        if isinstance(item, (list, tuple)) and _smol_run_like(item):
            yield "", list(item)
        elif isinstance(item, dict) and isinstance(item.get("steps"), list):
            tid = str(item.get("trace_id") or item.get("run_id") or item.get("id") or "")
            yield tid, item["steps"]


def _adapt_smol_run(steps: list[Any], run_no: int, trace_id: str = "") -> list[dict[str, Any]]:
    tid = trace_id or "smolagents-run-%d" % run_no
    prefix = "smol%d" % run_no
    out: list[dict[str, Any]] = []
    for idx, step in enumerate(steps):
        kind = _smol_step_kind(step)
        if not kind:
            continue
        sid = "%s-s%d" % (prefix, idx)
        if kind == "task":
            text = str(step.get("task") or "")
            attrs = {"smolagents.step_type": "task", "task_preview": _smol_preview(text),
                     "task_chars": len(text)}
            out.append(_build_span(
                trace_id=tid, span_id=sid, parent_id="", name="smolagents.task",
                kind="TASK", start_s=None, end_s=None, duration_ms=None,
                attrs=attrs, status={"code": "OK"}, adapter="smolagents"))
            continue
        if kind == "final":
            text = str(step.get("output") or "")
            attrs = {"smolagents.step_type": "final_answer", "final_answer_chars": len(text)}
            out.append(_build_span(
                trace_id=tid, span_id=sid, parent_id="", name="smolagents.final_answer",
                kind="FINAL_ANSWER", start_s=None, end_s=None, duration_ms=None,
                attrs=attrs, status={"code": "OK"}, adapter="smolagents"))
            continue

        start, end, dur_ms = _smol_timing(step)
        attrs = _smol_usage(step)
        model = _smol_model(step)
        if model:
            attrs["model"] = model
        attrs["smolagents.step_type"] = kind

        if kind == "planning":
            plan = str(step.get("plan") or "")
            attrs["smolagents.plan_chars"] = len(plan)
            out.append(_build_span(
                trace_id=tid, span_id=sid, parent_id="",
                name="smolagents.planning.%d" % (idx + 1),
                kind="LLM", start_s=start, end_s=end, duration_ms=dur_ms,
                attrs=attrs, status={"code": "OK"}, adapter="smolagents"))
            continue

        # ActionStep：模型调用是主 span；tool_calls 作为子 span（无独立计时，不伪造延迟）
        step_no = _num(step.get("step_number"))
        if step_no is None:
            step_no = idx + 1
        attrs["smolagents.step_number"] = step_no
        attrs["smolagents.is_final_answer"] = bool(step.get("is_final_answer"))
        tcs = step.get("tool_calls") if isinstance(step.get("tool_calls"), list) else []
        attrs["smolagents.tool_call_count"] = len(tcs)
        names: list[str] = []
        for tc in tcs:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            nm = fn.get("name") or tc.get("name")
            if nm:
                names.append(str(nm))
        if names:
            attrs["smolagents.tool_names"] = names
        err = step.get("error")
        has_err = bool(err) if isinstance(err, (dict, list, tuple)) else err not in (None, False, "")
        status = ({"code": "ERROR", "message": _smol_error_text(err)}
                  if has_err else {"code": "OK"})
        out.append(_build_span(
            trace_id=tid, span_id=sid, parent_id="",
            name="smolagents.action.%s" % step_no,
            kind="LLM", start_s=start, end_s=end, duration_ms=dur_ms,
            attrs=attrs, status=status, adapter="smolagents"))
        for k, tc in enumerate(tcs):
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            nm = str(fn.get("name") or tc.get("name") or "tool")
            tattrs: dict[str, Any] = {
                "tool_name": nm, "smolagents.step_number": step_no,
                "tool_call_id": str(tc.get("id") or fn.get("id") or ""),
            }
            out.append(_build_span(
                trace_id=tid, span_id="%s-t%d" % (sid, k), parent_id=sid,
                name=nm, kind="TOOL", start_s=None, end_s=None, duration_ms=None,
                attrs=tattrs, status={"code": "OK"}, adapter="smolagents"))
    return out


def adapt_smolagents(data: Any) -> list[dict[str, Any]]:
    """适配 smolagents `agent.memory.get_full_steps()` 快照。

    接受：单份 steps 数组；steps 数组的列表（多 run）；JSONL 每行一个 steps 数组；
    或 `{"trace_id": ..., "steps": [...]}` 包装。缺计时/Token 的步骤不会伪造字段。
    """
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return []
    spans: list[dict[str, Any]] = []
    for i, (tid, steps) in enumerate(_iter_smol_runs(data), 1):
        spans.extend(_adapt_smol_run(steps, i, tid))
    return spans


# ---------------------------------------------------------------------------
# Google ADK sessions / events（google/adk-python Event JSON）
# ---------------------------------------------------------------------------
# 背景：google/adk-python#8923 的 Eval 会话重播只读 parts[0]，会丢掉并行
# 工具调用并把 thought 文本当成最终回答；#8924 补了「思考在工具调用之前」
# 的回归测试但该分支仍失败。这里按「遍历全部 parts、thought 与可见文本分开、
# 每个 function_call 都建 TOOL span」实现，避免 A-Lang 复刻同类截断。
def _adk_is_thought(part: dict[str, Any]) -> bool:
    v = part.get("thought")
    if v is True:
        return True
    if isinstance(v, str) and v.strip().lower() in ("true", "1", "yes"):
        return True
    return str(part.get("type") or "").lower() == "thought"


def _adk_parts(event: dict[str, Any]) -> list[dict[str, Any]]:
    content = event.get("content")
    if isinstance(content, dict):
        parts = content.get("parts")
        if isinstance(parts, list):
            return [p for p in parts if isinstance(p, dict)]
    if isinstance(event.get("parts"), list):
        return [p for p in event["parts"] if isinstance(p, dict)]
    return []


def _adk_is_event(x: Any) -> bool:
    if not isinstance(x, dict):
        return False
    content = x.get("content")
    has_parts = isinstance(content, dict) and isinstance(content.get("parts"), list)
    if not has_parts and isinstance(x.get("parts"), list) and ("role" in x or "author" in x):
        has_parts = True
    if not has_parts:
        return False
    if any(k in x for k in ("author", "invocation_id", "timestamp", "partial",
                            "turn_complete", "actions")):
        return True
    role = str((content.get("role") if isinstance(content, dict) else x.get("role")) or "").lower()
    return role in ("user", "model", "assistant", "tool")


def _adk_session_events(x: Any) -> list[dict[str, Any]] | None:
    if isinstance(x, dict) and isinstance(x.get("events"), list):
        return [e for e in x["events"] if isinstance(e, dict)]
    return None


def _is_google_adk_payload(data: Any) -> bool:
    if isinstance(data, dict):
        if isinstance(data.get("sessions"), list):
            return any(any(_adk_is_event(e) for e in (_adk_session_events(s) or []))
                       for s in data["sessions"])
        if isinstance(data.get("events"), list):
            return any(_adk_is_event(e) for e in data["events"])
        return _adk_is_event(data)
    if isinstance(data, (list, tuple)) and data:
        for x in data:
            evs = _adk_session_events(x)
            if evs is not None and any(_adk_is_event(e) for e in evs):
                return True
            if _adk_is_event(x):
                return True
    return False


def _iter_adk_sessions(data: Any):
    if isinstance(data, dict):
        if isinstance(data.get("sessions"), list):
            for j, s in enumerate(data["sessions"], 1):
                evs = _adk_session_events(s)
                if evs is None:
                    continue
                tid = str(s.get("session_id") or s.get("id") or ("adk-session-%d" % j))
                yield tid, evs
            return
        if isinstance(data.get("events"), list):
            tid = str(data.get("session_id") or data.get("trace_id")
                      or data.get("id") or "adk-session-1")
            yield tid, [e for e in data["events"] if isinstance(e, dict)]
            return
        if _adk_is_event(data):
            yield "adk-session-1", [data]
        return
    if isinstance(data, (list, tuple)):
        if any(isinstance(x, dict) and isinstance(x.get("events"), list) for x in data):
            j = 0
            for x in data:
                evs = _adk_session_events(x)
                if evs is None:
                    continue
                j += 1
                tid = str(x.get("session_id") or x.get("id") or ("adk-session-%d" % j))
                yield tid, evs
            return
        evs = [x for x in data if isinstance(x, dict)]
        if any(_adk_is_event(e) for e in evs):
            yield "adk-session-1", evs


def _adk_json_chars(v: Any) -> int:
    if v is None:
        return 0
    if isinstance(v, str):
        return len(v)
    try:
        return len(json.dumps(v, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        return len(str(v))


def _adk_usage(event: dict[str, Any]) -> dict[str, Any]:
    u = (event.get("usage_metadata") or event.get("usageMetadata")
         or event.get("usage") or event.get("token_usage"))
    if not isinstance(u, dict):
        return {}
    out: dict[str, Any] = {}

    def pick(*keys: str) -> int | float | None:
        for k in keys:
            if k in u and u[k] is not None:
                val = _num(u[k])
                if val is not None:
                    return val
        return None

    mapping = (
        ("prompt_tokens", ("prompt_token_count", "promptTokenCount", "input_tokens")),
        ("completion_tokens", ("candidates_token_count", "candidatesTokenCount", "output_tokens")),
        ("total_tokens", ("total_token_count", "totalTokenCount", "total_tokens")),
    )
    for dst, keys in mapping:
        val = pick(*keys)
        if val is not None:
            out[dst] = val
    cached = pick("cached_content_token_count", "cachedContentTokenCount", "cached_input_tokens")
    if cached is not None:
        out["cached_input_tokens"] = cached
    return out


def _adk_error(event: dict[str, Any]) -> str:
    err = event.get("error") or event.get("error_message") or event.get("errorMessage")
    code = event.get("error_code") or event.get("errorCode")
    if err in (None, "", False) and code in (None, "", 0):
        return ""
    if isinstance(err, dict):
        msg = str(err.get("message") or err.get("type") or err)
    elif err not in (None, "", False):
        msg = str(err)
    else:
        msg = "error_code=%s" % code
    return msg[:200]


def _adk_attach_response(fr: dict[str, Any], call_by_id: dict[str, dict[str, Any]],
                         call_by_name: dict[str, list[dict[str, Any]]]) -> None:
    rid = str(fr.get("id") or fr.get("call_id") or "")
    nm = str(fr.get("name") or "")
    target = call_by_id.get(rid) if rid else None
    if target is None and nm:
        cands = call_by_name.get(nm) or []
        target = cands[-1] if cands else None
    if target is None:
        return
    resp = fr.get("response")
    target["attributes"]["adk.tool_response_chars"] = _adk_json_chars(resp)
    if isinstance(resp, dict) and (resp.get("error") or resp.get("isError")):
        target["status"] = {"code": "ERROR",
                            "message": str(resp.get("error") or resp.get("isError"))[:200]}


_ADK_KNOWN_PART_KEYS = (
    "inline_data", "inlineData", "file_data", "fileData",
    "executable_code", "executableCode", "code_execution_result",
    "codeExecutionResult", "video_metadata", "videoMetadata",
    "thought_signature", "thoughtSignature",
)


def _adk_part_kind(part: dict[str, Any]) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
    """把一个 ADK part 归类为 call / response / thought / text / other / unparsed。"""
    fc = part.get("function_call") or part.get("functionCall") or part.get("fc")
    fr = part.get("function_response") or part.get("functionResponse") or part.get("fr")
    fc = fc if isinstance(fc, dict) else None
    fr = fr if isinstance(fr, dict) else None
    if fc is not None:
        return "call", fc, fr
    if fr is not None:
        return "response", None, fr
    text = part.get("text")
    if isinstance(text, str) and text:
        return ("thought" if _adk_is_thought(part) else "text"), None, None
    return ("other" if any(k in part for k in _ADK_KNOWN_PART_KEYS) else "unparsed"), None, None


def _adk_scan_parts(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """遍历全部 parts（不是 parts[0]），统计调用/返回/thought/可见文本。"""
    scan: dict[str, Any] = {
        "calls": [], "responses": [],
        "thought_parts": 0, "thought_chars": 0,
        "text_parts": 0, "visible_chars": 0,
        "other_parts": 0, "unparsed": 0,
        "first_thought": None, "first_call": None, "first_text": None,
    }
    for pi, part in enumerate(parts):
        kind, fc, fr = _adk_part_kind(part)
        if kind == "call" and fc is not None:
            scan["calls"].append((pi, fc))
            if scan["first_call"] is None:
                scan["first_call"] = pi
            if fr is not None:
                scan["responses"].append((pi, fr))
        elif kind == "response" and fr is not None:
            scan["responses"].append((pi, fr))
        elif kind == "thought":
            scan["thought_parts"] += 1
            scan["thought_chars"] += len(part["text"])
            if scan["first_thought"] is None:
                scan["first_thought"] = pi
        elif kind == "text":
            scan["text_parts"] += 1
            scan["visible_chars"] += len(part["text"])
            if scan["first_text"] is None:
                scan["first_text"] = pi
        elif kind == "other":
            scan["other_parts"] += 1
        else:
            scan["unparsed"] += 1
    return scan


def _adk_visible_text(parts: list[dict[str, Any]]) -> str:
    texts = [p.get("text") for p in parts
             if isinstance(p.get("text"), str) and not _adk_is_thought(p)]
    return "\n".join(t for t in texts if t)


def _adk_llm_attrs(event: dict[str, Any], parts: list[dict[str, Any]],
                   scan: dict[str, Any]) -> dict[str, Any]:
    role = str((event.get("content") or {}).get("role") or event.get("role") or "").lower() \
        if isinstance(event.get("content"), dict) else str(event.get("role") or "").lower()
    attrs: dict[str, Any] = {
        "adk.event_id": str(event.get("id") or ""),
        "adk.author": str(event.get("author") or "") or role,
        "adk.part_count": len(parts),
        "adk.thought_parts": scan["thought_parts"],
        "adk.thought_chars": scan["thought_chars"],
        "adk.text_parts": scan["text_parts"],
        "adk.visible_text_chars": scan["visible_chars"],
        "adk.function_call_count": len(scan["calls"]),
        "adk.function_response_count": len(scan["responses"]),
        "adk.other_parts": scan["other_parts"],
        "adk.unparsed_parts": scan["unparsed"],
        "adk.parallel_tool_calls": len(scan["calls"]) > 1,
        "adk.pre_tool_thought": (
            scan["first_thought"] is not None and scan["first_call"] is not None
            and scan["first_thought"] < scan["first_call"]),
        "adk.thought_before_text": (
            scan["first_thought"] is not None and scan["first_text"] is not None
            and scan["first_thought"] < scan["first_text"]),
    }
    names = [str(fc.get("name") or "tool") for _pi, fc in scan["calls"]]
    if names:
        attrs["adk.tool_names"] = names
    attrs.update(_adk_usage(event))
    model = (event.get("model") or event.get("model_version")
             or event.get("modelVersion") or event.get("model_name"))
    if model:
        attrs["model"] = str(model)
    ts = _to_float_seconds(event.get("timestamp"))
    if ts is not None:
        attrs["adk.timestamp"] = ts
    return attrs


def _adk_tool_spans(tid: str, sid: str, calls: list[tuple[int, dict[str, Any]]],
                    call_by_id: dict[str, dict[str, Any]],
                    call_by_name: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    spans: list[dict[str, Any]] = []
    for order, (pi, fc) in enumerate(calls):
        nm = str(fc.get("name") or "tool")
        cid = str(fc.get("id") or "")
        tattrs = {
            "tool_name": nm,
            "tool_call_id": cid,
            "adk.call_part_index": pi,
            "adk.call_order": order,
            "adk.parallel": len(calls) > 1,
            "adk.args_chars": _adk_json_chars(fc.get("args")),
        }
        tsp = _build_span(
            trace_id=tid, span_id="%s-t%d" % (sid, order), parent_id=sid,
            name=nm, kind="TOOL", start_s=None, end_s=None, duration_ms=None,
            attrs=tattrs, status={"code": "OK"}, adapter="google-adk")
        spans.append(tsp)
        if cid:
            call_by_id[cid] = tsp
        call_by_name.setdefault(nm, []).append(tsp)
    return spans


def _adk_is_user_event(event: dict[str, Any], parts: list[dict[str, Any]]) -> bool:
    content = event.get("content") if isinstance(event.get("content"), dict) else {}
    role = str(content.get("role") or event.get("role") or "").lower()
    author = str(event.get("author") or "").lower()
    has_response = any(_adk_part_kind(p)[1] == "response" for p in parts)
    return (role == "user" or author == "user") and not has_response


def _adk_task_span(tid: str, prefix: str, event: dict[str, Any],
                   author: str, parts: list[dict[str, Any]]) -> dict[str, Any]:
    full = _adk_visible_text(parts)
    attrs = {
        "adk.event_id": str(event.get("id") or ""),
        "adk.author": author,
        "task_preview": _smol_preview(full),
        "task_chars": len(full),
        "adk.part_count": len(parts),
    }
    return _build_span(
        trace_id=tid, span_id="%s-task" % prefix, parent_id="",
        name="adk.task", kind="TASK", start_s=None, end_s=None,
        duration_ms=None, attrs=attrs, status={"code": "OK"},
        adapter="google-adk")


def _adapt_adk_session(events: list[dict[str, Any]], session_no: int,
                       trace_id: str = "") -> list[dict[str, Any]]:
    tid = trace_id or ("adk-session-%d" % session_no)
    prefix = "adk%d" % session_no
    out: list[dict[str, Any]] = []
    llm_no = 0
    task_done = False
    final_candidate: dict[str, Any] | None = None
    call_by_id: dict[str, dict[str, Any]] = {}
    call_by_name: dict[str, list[dict[str, Any]]] = {}

    for idx, event in enumerate(events):
        parts = _adk_parts(event) if isinstance(event, dict) else []
        if not parts:
            continue
        scan = _adk_scan_parts(parts)

        # 工具返回事件：把信息回填到对应 TOOL span，不重复建 span。
        if scan["responses"] and not scan["calls"] and not scan["visible_chars"]:
            for _pi, fr in scan["responses"]:
                _adk_attach_response(fr, call_by_id, call_by_name)
            continue

        if _adk_is_user_event(event, parts):
            if not task_done and scan["visible_chars"] > 0:
                author = str(event.get("author") or "") or "user"
                out.append(_adk_task_span(tid, prefix, event, author, parts))
                task_done = True
            continue

        llm_no += 1
        sid = "%s-llm%d" % (prefix, llm_no)
        attrs = _adk_llm_attrs(event, parts, scan)
        err = _adk_error(event)
        status = {"code": "ERROR", "message": err} if err else {"code": "OK"}
        out.append(_build_span(
            trace_id=tid, span_id=sid, parent_id="",
            name="adk.llm.%d" % llm_no, kind="LLM", start_s=None, end_s=None,
            duration_ms=None, attrs=attrs, status=status, adapter="google-adk"))
        out.extend(_adk_tool_spans(tid, sid, scan["calls"], call_by_id, call_by_name))
        for _pi, fr in scan["responses"]:
            _adk_attach_response(fr, call_by_id, call_by_name)

        # 只有「可见 text + 无工具调用/返回」的事件才能成为最终答案；
        # 纯 thought 事件不会覆盖它，更不会被当成 response。
        if scan["visible_chars"] > 0 and not scan["calls"] and not scan["responses"]:
            final_text = _adk_visible_text(parts)
            final_candidate = {"span_id": "%s-final" % prefix,
                               "text_chars": len(final_text), "event_index": idx}

    if final_candidate:
        out.append(_build_span(
            trace_id=tid, span_id=final_candidate["span_id"], parent_id="",
            name="adk.final_answer", kind="FINAL_ANSWER", start_s=None, end_s=None,
            duration_ms=None,
            attrs={"final_answer_chars": final_candidate["text_chars"],
                   "adk.final_event_index": final_candidate["event_index"]},
            status={"code": "OK"}, adapter="google-adk"))
    return out


def adapt_google_adk(data: Any) -> list[dict[str, Any]]:
    """适配 Google ADK Event / Session JSON（google/adk-python）。

    接受事件数组、单 session `{"events":[...]}`、多 session
    `{"sessions":[{"events":[...]}]}` 或 session 数组。每个 LLM 事件遍历全部
    parts：thought 只计入 thought 字段，可见 text 才可能成为最终答案，每个
    function_call 都建独立 TOOL span（并行调用不丢）。事件只带 timestamp、
    不带起止耗时，因此不伪造 duration。
    """
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return []
    spans: list[dict[str, Any]] = []
    for j, (tid, events) in enumerate(_iter_adk_sessions(data), 1):
        if any(_adk_is_event(e) for e in events):
            spans.extend(_adapt_adk_session(events, j, tid))
    return spans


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
        if _is_smolagents_payload(data):
            return "smolagents"
        if _is_google_adk_payload(data):
            return "google-adk"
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
        if _is_smolagents_payload(data):
            return "smolagents"
        if _is_google_adk_payload(data):
            return "google-adk"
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
    if fmt == "smolagents":
        return adapt_smolagents(data)
    if fmt == "google-adk":
        return adapt_google_adk(data)
    raise ValueError("未知 trace 格式 %r；可选：%s" % (fmt, ", ".join(TRACE_FORMATS)))