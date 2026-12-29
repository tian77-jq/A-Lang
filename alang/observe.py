# -*- coding: utf-8 -*-
"""Observe —— 可观测性体检：从一批 trace/span 里读出「哪里慢、哪里错、成本花在哪、还缺什么」。

输入是 A-Lang 自己 `trace.py` 落盘的 JSONL（OpenTelemetry 语义），也容忍常见 OTel 风格字段
（start_time_unix_nano / status_code / attributes 为 key-value 列表等）。

输出遵循「先人话结论，再证据，再打分」：
1. 先看结论：健康/关注/故障 + 可观测性成熟度 X/100 + 关键数字 + SLO 是否达标；
2. 哪里慢：P50/P90/P95/P99、最慢 span、自身耗时归因、每条 trace 的关键路径（最长链路）；
3. 哪里错：失败聚类（按 span 名 + 错误签名归一）、根因候选（最深且最早失败的叶子 span）、
   循环/重复调用告警（同一 trace 内同名 span 重复 ≥ 阈值）；
4. Token 与成本去向（有记才统计，没有记会明确告诉你缺这一层）；
5. 可观测性成熟度 7 维评分：关联完整性 / 链路完整性 / 错误可见性 / 延迟可诊断 /
   成本可见性 / 失败可归因 / 容量披露；
6. 数据质量提醒（缺 trace_id、未结束 span、孤立 span、重复 span_id、负耗时、坏行）；
7. 按优先级给出可执行建议（复用 architect.ReviewItem，P0/P1/P2）。

纯标准库、确定性、只读输入、不打印（CLI 层负责 print）。
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .architect import ReviewItem

_TOKEN_KEYS = ("total_tokens", "tokens", "token_usage", "gen_ai.usage.total_tokens")
_PROMPT_KEYS = ("prompt_tokens", "input_tokens", "gen_ai.usage.input_tokens",
                "gen_ai.usage.prompt_tokens")
_COMPLETION_KEYS = ("completion_tokens", "output_tokens", "gen_ai.usage.output_tokens",
                    "gen_ai.usage.completion_tokens")
_CACHED_KEYS = ("cached_input_tokens", "cached_tokens", "prompt_cache_hit_tokens",
                "cache_read_input_tokens", "gen_ai.usage.cached_input_tokens",
                "gen_ai.usage.cache_read.input_tokens",
                "gen_ai.usage.cache_read_input_tokens")
_COST_KEYS = ("cost_usd", "cost_cny", "cost", "price")
_MODEL_KEYS = ("model", "model_name", "gen_ai.request.model")

_STATUS_LABEL = {"healthy": "健康", "degraded": "需要关注", "failing": "故障排查", "empty": "无数据"}
_GRADE_LABEL = {"A": "优秀", "B": "良好", "C": "及格", "D": "待补"}
_SCORE_WEIGHTS = (("correlation", "关联完整性", 20), ("completeness", "链路完整性", 15),
                  ("error", "错误可见性", 20), ("latency", "延迟可诊断", 15),
                  ("cost", "成本可见性", 10), ("failure", "失败可归因", 10),
                  ("capacity", "容量披露", 10))


def _as_float(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _attrs_of(raw: dict[str, Any]) -> dict[str, Any]:
    attrs = raw.get("attributes")
    if isinstance(attrs, dict):
        return attrs
    out: dict[str, Any] = {}
    if isinstance(attrs, list):                 # OTel: [{"key": k, "value": {"stringValue": v}}]
        for item in attrs:
            if not isinstance(item, dict) or "key" not in item:
                continue
            val = item.get("value")
            if isinstance(val, dict):
                val = next(iter(val.values()), None)
            out[str(item["key"])] = val
    return out


def _start_seconds(raw: dict[str, Any]) -> float | None:
    for key, scale in (("start_ns", 1e9), ("start_ms", 1e3), ("start_time_unix_nano", 1e9),
                       ("start_time", 1.0), ("start", 1.0)):
        v = _as_float(raw.get(key))
        if v is not None:
            return v / scale
    return None


def _end_seconds(raw: dict[str, Any], start: float | None) -> float | None:
    for key, scale in (("end_ns", 1e9), ("end_ms", 1e3), ("end_time_unix_nano", 1e9),
                       ("end_time", 1.0), ("end", 1.0)):
        v = _as_float(raw.get(key))
        if v is not None:
            return v / scale
    dur = _as_float(raw.get("duration_ms"))
    if dur is not None and start is not None:
        return start + dur / 1000.0
    return None


def _status_from_obj(raw: dict[str, Any]) -> tuple[bool, str, bool]:
    st = raw.get("status")
    if isinstance(st, dict) and st:
        err = str(st.get("code", "")).upper() in ("ERROR", "STATUS_CODE_ERROR", "2")
        return err, str(st.get("message", "") or ""), True
    if isinstance(st, str) and st:
        return st.upper() in ("ERROR", "ERR", "FAILED"), "", True
    return False, "", False


def _status_from_code(raw: dict[str, Any]) -> tuple[bool, str, bool]:
    err, msg, has = False, "", False
    code = raw.get("status_code")
    if code is not None:
        has = True
        err = str(code).upper() in ("ERROR", "STATUS_CODE_ERROR", "2")
    raw_err = raw.get("error")
    if isinstance(raw_err, bool):
        has, err = True, err or raw_err
    elif isinstance(raw_err, str) and raw_err.strip():
        has = True
        if raw_err.strip().lower() not in ("ok", "none", "false", "0"):
            err, msg = True, raw_err
    elif isinstance(raw_err, (int, float)) and not isinstance(raw_err, bool):
        has, err = True, err or bool(raw_err)
    return err, msg, has


def _status_of(raw: dict[str, Any], attrs: dict[str, Any]) -> tuple[bool, str, bool]:
    err, msg, has_status = _status_from_obj(raw)
    e2, m2, h2 = _status_from_code(raw)
    err, has_status, msg = err or e2, has_status or h2, msg or m2
    if attrs.get("error") not in (None, False, "", "false", "0", 0):
        has_status, err = True, True
        msg = msg or str(attrs.get("error"))
    for key in ("error_message", "error_msg", "exception"):
        if raw.get(key):
            has_status, err = True, True
            msg = msg or str(raw[key])
            break
    return err, msg, has_status


def _normalize_span(raw: Any, index: int) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    attrs = _attrs_of(raw)
    start = _start_seconds(raw)
    end = _end_seconds(raw, start)
    explicit_dur = _as_float(raw.get("duration_ms"))
    if start is not None and end is not None:
        dur = (end - start) * 1000.0
    elif explicit_dur is not None:
        dur = explicit_dur
    else:
        dur = 0.0
    negative = dur < 0
    dur = max(0.0, dur)
    timed = (start is not None and end is not None) or explicit_dur is not None
    if start is None:
        start = (end - dur / 1000.0) if end is not None else 0.0
    err, msg, has_status = _status_of(raw, attrs)
    rid = raw.get("trace_id") or raw.get("traceId") or ""
    sid = raw.get("span_id") or raw.get("spanId") or ""
    pid = raw.get("parent_id") or raw.get("parentId") or raw.get("parent_span_id") or ""
    name = raw.get("name") or raw.get("span_name") or "unnamed"
    kind = raw.get("kind") or raw.get("span_kind") or ""
    return {"trace_id": str(rid), "span_id": str(sid), "parent_id": str(pid),
            "name": str(name), "kind": str(kind), "start": float(start),
            "end": end, "duration_ms": round(dur, 3), "timed": bool(timed),
            "negative": bool(negative), "error": bool(err),
            "error_msg": msg.strip()[:200], "has_status": bool(has_status),
            "attributes": attrs, "index": int(index)}


def _foreign_adapt(data: Any, trace_format: str = "auto") -> tuple[Any, str]:
    """非 ALang 原生 trace 先适配再体检；同时返回实际采用的格式。

    返回 (data, fmt)：未发生适配时 fmt 固定为 "alang"；发生适配时 fmt 为
    otlp / openai-agents / langgraph / smolagents / google-adk。
    """
    from .trace_adapters import adapt_trace, detect_format
    if trace_format == "alang":
        return data, "alang"
    fmt = detect_format(data) if trace_format == "auto" else trace_format
    if fmt in ("alang", "auto"):
        return data, "alang"
    return adapt_trace(data, fmt), fmt


def _parse_jsonl_file_meta(path: Path, trace_format: str = "auto"
                           ) -> tuple[list[dict[str, Any]], int, list[str], dict[str, Any]]:
    """流式读取 JSONL 文件，避免把整份大 trace 先读成字符串再试探 json.loads。

    对 .jsonl/.ndjson 文件逐行解析；若整份文件其实是 pretty-printed JSON
    （没有任何一行能独立解析成对象/数组），回退到全文解析保持兼容。
    """
    warnings: list[str] = []
    parsed: list[Any] = []
    bad = 0
    skipped_lists = 0
    any_nonempty = False
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for lineno, raw_line in enumerate(fh, 1):
                line = raw_line.strip()
                if not line:
                    continue
                any_nonempty = True
                try:
                    obj = json.loads(line)
                except ValueError:
                    bad += 1
                    if len(warnings) < 3:
                        warnings.append("第 %d 行不是合法 JSON，已跳过" % lineno)
                    continue
                if isinstance(obj, dict):
                    parsed.append(obj)
                elif isinstance(obj, list):
                    parsed.append(obj)
                    skipped_lists += 1
                else:
                    bad += 1
                    if len(warnings) < 3:
                        warnings.append("第 %d 行不是 JSON 对象，已跳过" % lineno)
    except OSError:
        raise
    if not any_nonempty:
        return [], 0, ["trace 文件为空"], {
            "trace_format": "none", "source_kind": "file",
            "layout": "empty", "adapted": False}
    if not parsed:
        # 可能不是 JSONL，而是缩进/多行的单个 JSON 文件：回退全文解析。
        return _parse_text_meta(path.read_text(encoding="utf-8", errors="replace"), trace_format)
    fmt = "alang"
    adapted, fmt = _foreign_adapt(parsed, trace_format)
    if adapted is not parsed:
        items = [x for x in adapted if isinstance(x, dict)]
        return items, bad + len(adapted) - len(items), warnings, {
            "trace_format": fmt, "source_kind": "file",
            "layout": "jsonl", "adapted": True}
    if skipped_lists:
        parsed = [x for x in parsed if isinstance(x, dict)]
        bad += skipped_lists
        if len(warnings) < 3:
            warnings.append("有 %d 行不是 JSON 对象，已跳过" % skipped_lists)
    if bad > 3:
        warnings.append("共跳过 %d 行无效数据" % bad)
    return parsed, bad, warnings, {
        "trace_format": fmt, "source_kind": "file",
        "layout": "jsonl", "adapted": False}


def _parse_text_meta(text: str, trace_format: str = "auto"
                     ) -> tuple[list[dict[str, Any]], int, list[str], dict[str, Any]]:
    """解析文本 trace，并返回来源元数据（实际格式 / 布局 / 是否适配）。"""
    if not text.strip():
        return [], 0, ["trace 文件为空"], {
            "trace_format": "none", "source_kind": "file",
            "layout": "empty", "adapted": False}
    warnings: list[str] = []
    layout = "json"
    try:
        data: Any = json.loads(text)
    except ValueError:
        data = None
        layout = "jsonl"
    if data is not None:
        adapted, fmt = _foreign_adapt(data, trace_format)
        if adapted is not data:
            items = [x for x in adapted if isinstance(x, dict)]
            return items, len(adapted) - len(items), warnings, {
                "trace_format": fmt, "source_kind": "file",
                "layout": layout, "adapted": True}
        if isinstance(data, dict) and isinstance(data.get("spans"), list):
            data = data["spans"]
        if isinstance(data, dict) and "name" in data:
            data = [data]
    if isinstance(data, list):
        items = [x for x in data if isinstance(x, dict)]
        skipped = len(data) - len(items)
        if skipped:
            warnings.append("JSON 数组里有 %d 个非对象元素，已跳过" % skipped)
        return items, skipped, warnings, {
            "trace_format": "alang", "source_kind": "file",
            "layout": layout, "adapted": False}
    parsed: list[Any] = []
    bad = 0
    skipped_lists = 0
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            bad += 1
            if len(warnings) < 3:
                warnings.append("第 %d 行不是合法 JSON，已跳过" % lineno)
            continue
        if isinstance(obj, dict):
            parsed.append(obj)
        elif isinstance(obj, list):
            # smolagents get_full_steps 的 JSONL 是「每行一个步骤数组」；
            # 先把数组留给格式适配器识别，非 smolagents 输入再按非法对象跳过。
            parsed.append(obj)
            skipped_lists += 1
        else:
            bad += 1
            if len(warnings) < 3:
                warnings.append("第 %d 行不是 JSON 对象，已跳过" % lineno)
    fmt = "alang"
    if parsed:
        adapted, fmt = _foreign_adapt(parsed, trace_format)
        if adapted is not parsed:
            items = [x for x in adapted if isinstance(x, dict)]
            return items, bad + len(adapted) - len(items), warnings, {
                "trace_format": fmt, "source_kind": "file",
                "layout": layout, "adapted": True}
        if skipped_lists:
            parsed = [x for x in parsed if isinstance(x, dict)]
            bad += skipped_lists
            if len(warnings) < 3:
                warnings.append("有 %d 行不是 JSON 对象，已跳过" % skipped_lists)
    if bad > 3:
        warnings.append("共跳过 %d 行无效数据" % bad)
    return parsed, bad, warnings, {
        "trace_format": fmt, "source_kind": "file",
        "layout": layout, "adapted": False}


def _parse_text(text: str, trace_format: str = "auto"
                ) -> tuple[list[dict[str, Any]], int, list[str]]:
    """兼容旧调用：只返回 (items, bad, warnings)，元数据走 _parse_text_meta。"""
    items, bad, warnings, _prov = _parse_text_meta(text, trace_format)
    return items, bad, warnings


def _load_source_meta(source: Any, trace_format: str = "auto"
                      ) -> tuple[list[Any], int, list[str], dict[str, Any]]:
    """读取 trace 源并附带来源元数据，避免把导入快照误当成实机原生 trace。"""
    if source is None:
        return [], 0, ["没有提供 trace 数据"], {
            "trace_format": "none", "source_kind": "none",
            "layout": "empty", "adapted": False}
    if isinstance(source, (str, Path)):
        p = Path(source)
        if p.suffix.lower() in (".jsonl", ".ndjson"):
            return _parse_jsonl_file_meta(p, trace_format)
        text = p.read_text(encoding="utf-8", errors="replace")
        return _parse_text_meta(text, trace_format)
    if isinstance(source, (list, tuple)):
        items = list(source)
        if items:
            adapted, fmt = _foreign_adapt(items, trace_format)
            if adapted is not items:
                return list(adapted), 0, [], {
                    "trace_format": fmt, "source_kind": "list",
                    "layout": "list", "adapted": True}
        return items, 0, [], {
            "trace_format": "alang", "source_kind": "list",
            "layout": "list", "adapted": False}
    if isinstance(source, dict):
        adapted, fmt = _foreign_adapt(source, trace_format)
        if adapted is not source:
            return list(adapted), 0, [], {
                "trace_format": fmt, "source_kind": "dict",
                "layout": "mapping", "adapted": True}
        if isinstance(source.get("spans"), list):
            return list(source["spans"]), 0, [], {
                "trace_format": "alang", "source_kind": "dict",
                "layout": "mapping", "adapted": False}
        return [source], 0, [], {
            "trace_format": "alang", "source_kind": "dict",
            "layout": "mapping", "adapted": False}
    raise TypeError("observe 的 source 需为文件路径、list[dict] 或 list[Span]；收到 %s"
                    % type(source).__name__)


def _load_source(source: Any, trace_format: str = "auto"
                 ) -> tuple[list[Any], int, list[str]]:
    """兼容旧调用：只返回 (items, bad_lines, warnings)。"""
    items, bad, warnings, _prov = _load_source_meta(source, trace_format)
    return items, bad, warnings


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 3)
    rank = max(1, min(len(sorted_vals), int(math.ceil(p / 100.0 * len(sorted_vals)))))
    return round(sorted_vals[rank - 1], 3)


def _pstats(vals: list[float]) -> dict[str, float]:
    if not vals:
        return {"p50": 0.0, "p90": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0, "mean": 0.0}
    s = sorted(vals)
    return {"p50": _percentile(s, 50), "p90": _percentile(s, 90),
            "p95": _percentile(s, 95), "p99": _percentile(s, 99),
            "max": round(s[-1], 3), "mean": round(sum(s) / len(s), 3)}


def _ratio(a: float, b: float) -> float:
    return (a / b) if b else 0.0


def _fmt_ms(v: float) -> str:
    """小数值保留 3 位，避免 0.04ms 被 %.1f 显示成 0.0 看起来像没测到。"""
    if v < 1:
        return "%.3f" % v
    if v < 100:
        return "%.1f" % v
    return "%.0f" % v


def _msg_sig(msg: str) -> str:
    if not msg:
        return "(无错误信息)"
    sig = re.sub(r"[0-9a-fA-F]{8,}", "#", msg)
    sig = re.sub(r"\d+", "N", sig).strip()
    return (sig[:80] or "(无错误信息)")


def _groups_of(spans: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], int, int]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    missing_trace = missing_span = 0
    for s in spans:
        if not s["span_id"]:
            missing_span += 1
        tid = s["trace_id"]
        if not tid:
            missing_trace += 1
            tid = "__no_trace_%d" % s["index"]
        groups[tid].append(s)
    return groups, missing_trace, missing_span


def _index_tree(trace_spans: list[dict[str, Any]]) -> tuple[dict[str, Any], dict, list, int, int]:
    by_id: dict[str, dict[str, Any]] = {}
    dup = 0
    for s in trace_spans:
        sid = s["span_id"]
        if not sid:
            continue
        if sid in by_id:
            dup += 1
        else:
            by_id[sid] = s
    children: dict[str, list[dict[str, Any]]] = defaultdict(list)
    roots: list[dict[str, Any]] = []
    orphans = 0
    for s in trace_spans:
        pid = s["parent_id"]
        if not pid:
            roots.append(s)
        elif pid == s["span_id"] or pid not in by_id:
            orphans += 1
            roots.append(s)
        else:
            children[pid].append(s)
    return by_id, children, roots, dup, orphans


def _critical_path(root: dict[str, Any], children: dict[str, list]) -> list[dict[str, Any]]:
    node: dict[str, Any] | None = root
    seen = {root["span_id"]} if root["span_id"] else set()
    path: list[dict[str, Any]] = []
    while node is not None and len(path) < 12:
        path.append({"name": node["name"], "duration_ms": node["duration_ms"]})
        kids = [c for c in children.get(node["span_id"], []) if c["span_id"] not in seen]
        for k in kids:
            seen.add(k["span_id"])
        node = max(kids, key=lambda x: x["duration_ms"]) if kids else None
    return path


def _index_groups(groups: dict[str, list[dict[str, Any]]]) -> dict[str, tuple]:
    """每组 trace 只建一次父子索引，供 tree/failure/loops 三个 block 复用。"""
    return {tid: _index_tree(trace_spans) for tid, trace_spans in groups.items()}


def _tree_block(groups: dict[str, list[dict[str, Any]]],
                indexes: dict[str, tuple] | None = None) -> dict[str, Any]:
    self_ms: dict[str, float] = defaultdict(float)
    critical: list[dict[str, Any]] = []
    dup = orphans = 0
    for tid, trace_spans in groups.items():
        _by_id, children, roots, d, o = (indexes[tid] if indexes is not None
                                         else _index_tree(trace_spans))
        dup += d
        orphans += o
        for s in trace_spans:
            child_total = sum(c["duration_ms"] for c in children.get(s["span_id"], []))
            self_ms[s["name"]] += max(0.0, s["duration_ms"] - child_total)
        if len(trace_spans) > 1 and roots:
            root = max(roots, key=lambda x: x["duration_ms"])
            path = _critical_path(root, children)
            if len(path) > 1:
                critical.append({"trace_id": tid, "duration_ms": root["duration_ms"],
                                 "path": path})
    total_self = sum(self_ms.values()) or 0.0
    self_rows = [{"name": n, "self_ms": round(v, 3),
                  "pct": round(100.0 * v / total_self, 1) if total_self else 0.0}
                 for n, v in self_ms.items()]
    self_rows.sort(key=lambda r: (-r["self_ms"], r["name"]))
    critical.sort(key=lambda r: (-r["duration_ms"], r["trace_id"]))
    return {"self_time": self_rows, "critical_paths": critical, "dup": dup, "orphans": orphans}


def _failure_block(groups: dict[str, list[dict[str, Any]]], top: int,
                   indexes: dict[str, tuple] | None = None) -> dict[str, list]:
    clusters: dict[tuple[str, str], dict[str, Any]] = {}
    root_causes: Counter = Counter()
    traces_by_cluster: dict[tuple[str, str], set] = defaultdict(set)
    for tid, trace_spans in groups.items():
        _by_id, children, _roots, _d, _o = (indexes[tid] if indexes is not None
                                             else _index_tree(trace_spans))
        errs = [s for s in trace_spans if s["error"]]
        if not errs:
            continue
        err_ids = {s["span_id"] for s in errs if s["span_id"]}
        leaves = [s for s in errs
                  if not any(c["span_id"] in err_ids for c in children.get(s["span_id"], []))]
        if not leaves:
            leaves = errs
        first = min(leaves, key=lambda s: (s["start"], s["index"]))
        root_causes[(first["name"], _msg_sig(first["error_msg"]))] += 1
        for s in errs:
            key = (s["name"], _msg_sig(s["error_msg"]))
            row = clusters.setdefault(key, {"name": s["name"], "message": _msg_sig(s["error_msg"]),
                                            "count": 0, "sample": s["error_msg"]})
            row["count"] += 1
            traces_by_cluster[key].add(tid)
    rows = []
    for key, row in clusters.items():
        row = dict(row)
        row["traces"] = len(traces_by_cluster[key])
        rows.append(row)
    rows.sort(key=lambda r: (-r["count"], r["name"], r["message"]))
    causes = [{"name": k[0], "message": k[1], "count": c}
              for k, c in sorted(root_causes.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {"failure_clusters": rows[:max(0, top)],
            "root_causes": causes[:max(0, top)]}


def _loops_block(groups: dict[str, list[dict[str, Any]]], threshold: int,
                 indexes: dict[str, tuple] | None = None) -> list[dict[str, Any]]:
    """同一父节点下同名子 span 重复 ≥ 阈值，或一条父子链上同名重复 ≥ 阈值。

    只看父子关系，不把同一 trace 里并列的多个根 span 当循环——压测批次
    （press + 多个并列 agent.ask）和并行 turn 共用 trace_id 时，根级计数会误报。
    PRESS 节点下的并列子调用是批次不是重试，直接跳过。
    """
    if threshold <= 1:
        return []
    rows: list[dict[str, Any]] = []
    for tid, trace_spans in groups.items():
        by_id, children, _roots, _dup, _orphans = (indexes[tid] if indexes is not None
                                                   else _index_tree(trace_spans))
        seen: set[tuple[str, str]] = set()
        for pid, kids in children.items():
            parent = by_id.get(pid)
            if parent is not None and (parent["kind"].upper() == "PRESS"
                                       or parent["name"].lower() == "press"):
                continue
            for name, c in Counter(x["name"] for x in kids).items():
                if c >= threshold and (tid, name) not in seen:
                    seen.add((tid, name))
                    rows.append({"trace_id": tid, "name": name, "count": c,
                                 "reason": "同一父节点下重复调用"})
        for s in trace_spans:
            chain: Counter = Counter()
            node: dict[str, Any] | None = s
            hops = 0
            while node is not None and hops < 64:
                chain[node["name"]] += 1
                pid = node["parent_id"]
                node = by_id.get(pid) if pid else None
                hops += 1
            for name, c in chain.items():
                if c >= threshold and (tid, name) not in seen:
                    seen.add((tid, name))
                    rows.append({"trace_id": tid, "name": name, "count": c,
                                 "reason": "父子链上重复（疑似递归循环）"})
    rows.sort(key=lambda r: (-r["count"], r["trace_id"], r["name"]))
    return rows


def _pick(attrs: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for k in keys:
        v = _as_float(attrs.get(k))
        if v is not None:
            return v
    return None


def _usage_of(span: dict[str, Any]) -> dict[str, Any]:
    attrs = span["attributes"]
    usage = attrs.get("usage") if isinstance(attrs.get("usage"), dict) else {}
    merged = dict(usage)
    merged.update(attrs)
    total = _pick(merged, _TOKEN_KEYS)
    prompt = _pick(merged, _PROMPT_KEYS)
    completion = _pick(merged, _COMPLETION_KEYS)
    if total is None and (prompt is not None or completion is not None):
        total = (prompt or 0.0) + (completion or 0.0)
    cost = _pick(merged, _COST_KEYS)
    cached = _pick(merged, _CACHED_KEYS)
    if cached is None:
        details = merged.get("prompt_tokens_details") or merged.get("input_tokens_details")
        if isinstance(details, dict):
            cached = _as_float(details.get("cached_tokens"))
    model = ""
    for k in _MODEL_KEYS:
        if merged.get(k):
            model = str(merged[k])
            break
    has_usage = total is not None or cost is not None or cached is not None
    return {"tokens": total or 0.0, "prompt": prompt or 0.0, "completion": completion or 0.0,
            "cached": cached or 0.0, "cost": cost or 0.0, "has_usage": has_usage, "model": model}


def _usage_block(spans: list[dict[str, Any]]) -> tuple[dict[str, Any], int]:
    total_tok = total_prompt = total_completion = total_cached = total_cost = 0.0
    by_name: dict[str, dict[str, float]] = defaultdict(
        lambda: {"tokens": 0.0, "cache": 0.0, "cost": 0.0, "calls": 0})
    by_model: dict[str, dict[str, float]] = defaultdict(
        lambda: {"tokens": 0.0, "cache": 0.0, "cost": 0.0, "calls": 0})
    covered = 0
    for s in spans:
        u = _usage_of(s)
        if not u["has_usage"]:
            continue
        covered += 1
        total_tok += u["tokens"]
        total_prompt += u["prompt"]
        total_completion += u["completion"]
        total_cached += u["cached"]
        total_cost += u["cost"]
        for bucket, key in ((by_name, s["name"]), (by_model, u["model"] or "unknown")):
            bucket[key]["tokens"] += u["tokens"]
            bucket[key]["cache"] += u["cached"]
            bucket[key]["cost"] += u["cost"]
            bucket[key]["calls"] += 1
    tok_rows = [{"name": k, "tokens": round(v["tokens"], 1),
                 "cache": round(v["cache"], 1), "cost": round(v["cost"], 6),
                 "calls": int(v["calls"])} for k, v in by_name.items()]
    tok_rows.sort(key=lambda r: (-r["tokens"], -r["cost"], r["name"]))
    model_rows = [{"model": k, "tokens": round(v["tokens"], 1),
                   "cache": round(v["cache"], 1), "cost": round(v["cost"], 6),
                   "calls": int(v["calls"])} for k, v in by_model.items()]
    model_rows.sort(key=lambda r: (-r["tokens"], r["model"]))
    data = {"total_tokens": round(total_tok, 1), "prompt_tokens": round(total_prompt, 1),
            "completion_tokens": round(total_completion, 1),
            "cached_tokens": round(total_cached, 1),
            "cache_hit_rate": round(_ratio(total_cached, total_prompt), 4) if total_prompt > 0 else None,
            "total_cost": round(total_cost, 6),
            "has_cost": total_cost > 0, "has_tokens": total_tok > 0,
            "by_name": tok_rows, "by_model": model_rows,
            "coverage": round(_ratio(covered, len(spans)), 3)}
    return data, covered


def _basic_stats(spans: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(spans)
    errors = [s for s in spans if s["error"]]
    finished = sum(1 for s in spans if s["timed"])
    timed = sum(1 for s in spans if s["timed"])
    status_cov = sum(1 for s in spans if s["has_status"])
    err_msg_cov = sum(1 for s in errors if s["error_msg"])
    ids_ok = sum(1 for s in spans if s["trace_id"] and s["span_id"])
    return {"span_count": n, "error_spans": len(errors), "finished": finished,
            "timed": timed, "status_cov": status_cov, "err_msg_cov": err_msg_cov,
            "ids_ok": ids_ok, "neg": sum(1 for s in spans if s["negative"]),
            "unfinished": n - finished}


def _latency_block(spans: list[dict[str, Any]],
                   groups: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    durs = [s["duration_ms"] for s in spans if s["timed"]]
    lat = _pstats(durs)
    trace_durs: list[float] = []
    starts: list[float] = []
    ends: list[float] = []
    for trace_spans in groups.values():
        timed = [s for s in trace_spans if s["timed"]]
        if not timed:
            trace_durs.append(0.0)
            continue
        t0 = min(s["start"] for s in timed)
        t1 = max((s["end"] if s["end"] is not None else s["start"] + s["duration_ms"] / 1000.0)
                 for s in timed)
        starts.append(t0)
        ends.append(t1)
        trace_durs.append(max(0.0, (t1 - t0) * 1000.0))
    window = (max(ends) - min(starts)) if starts else 0.0
    slow = sorted(spans, key=lambda s: (-s["duration_ms"], s["name"], s["index"]))[:5]
    total_dur = sum(durs) or 0.0
    slow_rows = [{"trace_id": s["trace_id"] or "(缺失)", "name": s["name"],
                  "duration_ms": s["duration_ms"],
                  "share": round(100.0 * s["duration_ms"] / total_dur, 1) if total_dur else 0.0}
                 for s in slow]
    return {"latency_ms": lat, "trace_latency_ms": _pstats(trace_durs),
            "window_seconds": round(window, 3),
            "throughput_traces_per_sec": round(len(groups) / window, 3) if window > 0 else 0.0,
            "slowest_spans": slow_rows}


def _scorecard(st: dict[str, Any]) -> tuple[list[dict[str, Any]], float, str]:
    n = st["span_count"]
    if n == 0:
        rows = [{"key": k, "name": name, "weight": w, "score": 0.0, "note": "没有 span 可分析"}
                for k, name, w in _SCORE_WEIGHTS]
        return rows, 0.0, "D"
    id_cov = _ratio(st["ids_ok"], n)
    orphan_pen = min(1.0, _ratio(st["orphans"], n))
    dup_pen = min(1.0, _ratio(st["dup"], n))
    correlation = max(0.0, 100.0 * id_cov - 30.0 * orphan_pen - 20.0 * dup_pen)
    completeness = max(0.0, 100.0 * _ratio(st["finished"], n) - (20.0 if st["neg"] else 0.0))
    status_cov = _ratio(st["status_cov"], n)
    msg_cov = _ratio(st["err_msg_cov"], st["error_spans"])
    if st["error_spans"]:
        error_score = 100.0 * status_cov * (0.5 + 0.5 * msg_cov)
        failure_score = 100.0 * msg_cov
    else:
        error_score = 100.0 * status_cov
        failure_score = 100.0 if status_cov >= 0.8 else 60.0
    latency_score = 100.0 * _ratio(st["timed"], n)
    cov = st["usage_cov"]
    cost_score = 100.0 if cov >= 0.9 else 80.0 if cov >= 0.6 else 60.0 if cov > 0 else 25.0
    capacity = max(0.0, 100.0 - 20.0 * st["bad_lines"] - 10.0 * min(3, st["warn_kinds"]))
    values = {"correlation": (correlation, "trace_id/span_id 覆盖率 %.0f%%，孤立 %d，重复 %d"
                              % (100 * id_cov, st["orphans"], st["dup"])),
              "completeness": (completeness, "已结束/可计时 span %.0f%%，负耗时 %d，未结束 %d"
                               % (100 * _ratio(st["finished"], n), st["neg"], st["unfinished"])),
              "error": (error_score, "有状态字段 %.0f%%，错误 span 带消息 %.0f%%"
                        % (100 * status_cov, 100 * msg_cov if st["error_spans"] else 100.0)),
              "latency": (latency_score, "带起止时间或时长的 span %.0f%%" % (100 * _ratio(st["timed"], n))),
              "cost": (cost_score, "token/成本属性覆盖 %.0f%%（P95 延迟与成本才能按步归因）" % (100 * cov)),
              "failure": (failure_score, "错误消息可归一 %.0f%%，根因候选 %d 类"
                          % (100 * msg_cov if st["error_spans"] else 100.0, st["root_cause_kinds"])),
              "capacity": (capacity, "无效行 %d，数据警告 %d 类" % (st["bad_lines"], st["warn_kinds"]))}
    rows = []
    total = 0.0
    for key, name, weight in _SCORE_WEIGHTS:
        score = round(max(0.0, min(100.0, values[key][0])), 1)
        rows.append({"key": key, "name": name, "weight": weight, "score": score,
                     "note": values[key][1]})
        total += score * weight
    overall = round(total / 100.0, 1)
    grade = "A" if overall >= 90 else "B" if overall >= 75 else "C" if overall >= 60 else "D"
    return rows, overall, grade


def _verdict(st: dict[str, Any], slo: dict[str, Any]) -> tuple[str, str]:
    if st["span_count"] == 0:
        return "empty", "没有可分析的 span：先确认 trace 是否落盘、是不是 JSONL/JSON 数组"
    p95 = st["latency_ms"]["p95"]
    err_rate = st["trace_error_rate"]
    target_p95 = slo.get("p95_ms") or 0.0
    if err_rate >= 0.2 or (target_p95 and p95 > 2 * target_p95):
        return "failing", "有 %.0f%% 的 trace 出错、P95 为 %s ms：先按第二节的失败聚类与最慢 span 定位" \
            % (100 * err_rate, _fmt_ms(p95))
    if err_rate >= 0.05 or slo.get("p95_ok") is False or slo.get("error_rate_ok") is False:
        return "degraded", "出现 %.0f%% 的 trace 出错 / P95 %s ms：已有波动，建议先处理前三条建议" \
            % (100 * err_rate, _fmt_ms(p95))
    return "healthy", "错误率 %.0f%%、P95 %s ms：当前链路健康；重点补齐成本与诊断字段" \
        % (100 * err_rate, _fmt_ms(p95))


def _advice(rep: "ObserveReport") -> list[ReviewItem]:
    items: list[ReviewItem] = []
    a = rep.anomalies
    if rep.status == "failing":
        items.append(ReviewItem("P0", "可观测性", "健康度",
                                "链路处于故障状态：%s" % rep.status_text,
                                "先看失败聚类与最慢 span；用 `alang diagnose --trace <jsonl>` 定位根因，"
                                "对最慢环节加超时/降级/缓存，再复跑 observe 对比"))
    if a.get("unfinished", 0) > 0:
        items.append(ReviewItem("P1", "可观测性", "链路完整性",
                                "%d 个 span 没有结束（未计时/异常退出）" % a["unfinished"],
                                "异常路径也要闭合 trace：用 tracer.span() 上下文管理器或在 finally 里 "
                                "end(span, ok=False)；工具与模型调用统一设超时"))
    if a.get("orphans", 0) > 0:
        items.append(ReviewItem("P1", "可观测性", "关联完整性",
                                "%d 个 span 的 parent_id 找不到对应父 span（孤立节点）" % a["orphans"],
                                "跨线程/异步子任务显式传 parent=span：tracer.start(name, parent=span)，"
                                "不要依赖线程局部状态；确认导出时没有丢父 span"))
    if rep.error_spans and rep.anomalies.get("no_error_message", 0) > 0:
        items.append(ReviewItem("P1", "可观测性", "错误可见性",
                                "%d 个错误 span 没有带错误消息，失败无法聚类" % a["no_error_message"],
                                "end(span, ok=False, message=...) 必填简短原因（HTTP 状态/异常类/超时值）；"
                                "不要只记 code=ERROR"))
    err_row = next((r for r in rep.scorecard if r["key"] == "error"), None)
    if err_row and err_row["score"] < 80 and not rep.error_spans:
        items.append(ReviewItem("P1", "可观测性", "错误可见性",
                                "错误可见性只有 %.0f 分（%s）" % (err_row["score"], err_row["note"]),
                                "每个 span 结束时都写 status（code + message）；异常路径 ok=False 且 message "
                                "写清原因（HTTP 状态/异常类/超时值），否则出错了也无法聚类"))
    if rep.slo and rep.slo.get("p95_ok") is False:
        items.append(ReviewItem("P1", "可观测性", "时延 SLO",
                                "P95 %.1f ms 超过目标 %.1f ms" % (rep.latency_ms["p95"], rep.slo["p95_ms"]),
                                "看「自身耗时排名」与「最慢 span」：先优化占比最高的环节；"
                                "把并行调用、缓存、截断检索上下文纳入迁移步骤，再复测"))
    if rep.slo and rep.slo.get("error_rate_ok") is False:
        items.append(ReviewItem("P1", "可观测性", "错误率 SLO",
                                "错误 trace 率 %.1f%% 超过目标 %.1f%%"
                                % (100 * rep.trace_error_rate, 100 * rep.slo["error_rate"]),
                                "按失败聚类逐类修复：超时类加重试上限与退避，限流类加队列/降级，"
                                "参数类在工具契约层前置校验"))
    if rep.loops:
        first = rep.loops[0]
        items.append(ReviewItem("P1", "可观测性", "循环与重复调用",
                                "同一 trace 内「%s」重复 %d 次（共 %d 条 trace 有此现象）"
                                % (first["name"], first["count"], len(rep.loops)),
                                "检查工具重试与循环终止条件：设最大步数/同参去重/熔断；"
                                "重复调用进入评测回归（eval_toolcalls + suite 断言调用次数）"))
    no_cp = not rep.critical_paths and rep.trace_count > 0 and rep.span_count > rep.trace_count
    if no_cp:
        items.append(ReviewItem("P1", "可观测性", "内部链路",
                                "多条 span 之间没有父子关系，看不到关键路径与自身耗时",
                                "给工具调用、检索、模型调用、校验节点各自包 span(name, kind=...)，"
                                "并确保 parent 链完整"))
    if rep.tokens["coverage"] == 0:
        items.append(ReviewItem("P2", "可观测性", "成本可见性",
                                "没有任何 token/成本属性：无法知道钱花在哪一步、哪个模型",
                                "在模型调用 span 的 attributes 记 prompt_tokens/completion_tokens"
                                "（或 total_tokens）与 cost_usd、model"))
    elif rep.tokens["coverage"] < 0.6:
        items.append(ReviewItem("P2", "可观测性", "成本可见性",
                                "只有 %.0f%% 的 span 带 token/成本属性"
                                % (100 * rep.tokens["coverage"]),
                                "补齐检索/重排/规划等同样消耗 token 的 span；"
                                "按 section 三的 by_name/by_model 看单位成本"))
    if rep.observability_score < 75:
        low = sorted(rep.scorecard, key=lambda r: r["score"])[:2]
        items.append(ReviewItem("P2", "可观测性", "成熟度短板",
                                "可观测性成熟度 %.1f/100（%s），最低维度：%s"
                                % (rep.observability_score, rep.grade_label,
                                   "、".join("%s %.0f" % (r["name"], r["score"]) for r in low)),
                                "按分数最低的维度补字段与埋点；目标是 ≥75（B）："
                                "先保证 trace_id/parent/status/token 四类字段齐全"))
    if a.get("bad_lines", 0) > 0:
        items.append(ReviewItem("P2", "可观测性", "数据质量",
                                "跳过 %d 行无效数据（非 JSON 或非对象）" % a["bad_lines"],
                                "每行只写一个完整 JSON 对象；导出前校验 JSONL；"
                                "`alang observe` 会跳过坏行并继续分析，不要把坏行静默吞掉"))
    order = {"P0": 0, "P1": 1, "P2": 2}
    items.sort(key=lambda it: order.get(it.priority, 9))
    return items


@dataclass
class ObserveReport:
    name: str = ""
    span_count: int = 0
    trace_count: int = 0
    error_spans: int = 0
    error_traces: int = 0
    span_error_rate: float = 0.0
    trace_error_rate: float = 0.0
    latency_ms: dict[str, float] = field(default_factory=dict)
    trace_latency_ms: dict[str, float] = field(default_factory=dict)
    window_seconds: float = 0.0
    throughput_traces_per_sec: float = 0.0
    slowest_spans: list[dict[str, Any]] = field(default_factory=list)
    self_time: list[dict[str, Any]] = field(default_factory=list)
    critical_paths: list[dict[str, Any]] = field(default_factory=list)
    failure_clusters: list[dict[str, Any]] = field(default_factory=list)
    root_causes: list[dict[str, Any]] = field(default_factory=list)
    loops: list[dict[str, Any]] = field(default_factory=list)
    anomalies: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    tokens: dict[str, Any] = field(default_factory=dict)
    scorecard: list[dict[str, Any]] = field(default_factory=list)
    observability_score: float = 0.0
    grade: str = "D"
    grade_label: str = "待补"
    status: str = "empty"
    status_text: str = ""
    slo: dict[str, Any] = field(default_factory=dict)
    # 来源元数据：实际格式、输入类型、是否经过适配器；用于区分原生/导入快照。
    provenance: dict[str, Any] = field(default_factory=dict)
    advice: list[ReviewItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "span_count": self.span_count,
                "trace_count": self.trace_count, "error_spans": self.error_spans,
                "error_traces": self.error_traces, "span_error_rate": self.span_error_rate,
                "trace_error_rate": self.trace_error_rate, "latency_ms": dict(self.latency_ms),
                "trace_latency_ms": dict(self.trace_latency_ms),
                "window_seconds": self.window_seconds,
                "throughput_traces_per_sec": self.throughput_traces_per_sec,
                "slowest_spans": [dict(x) for x in self.slowest_spans],
                "self_time": [dict(x) for x in self.self_time],
                "critical_paths": [dict(x) for x in self.critical_paths],
                "failure_clusters": [dict(x) for x in self.failure_clusters],
                "root_causes": [dict(x) for x in self.root_causes],
                "loops": [dict(x) for x in self.loops],
                "anomalies": dict(self.anomalies), "warnings": list(self.warnings),
                "tokens": dict(self.tokens),
                "scorecard": [dict(x) for x in self.scorecard],
                "observability_score": self.observability_score,
                "grade": self.grade, "grade_label": self.grade_label,
                "status": self.status, "status_text": self.status_text,
                "slo": dict(self.slo),
                "provenance": dict(self.provenance),
                "advice": [x.to_dict() for x in self.advice]}

    def to_markdown(self) -> str:
        lines = ["# 可观测性体检：%s" % (self.name or "trace 批次"), ""]
        lines += self._md_conclusion()
        lines += self._md_slow_fail()
        lines += self._md_cost()
        lines += self._md_scorecard()
        lines += self._md_quality()
        lines += self._md_advice()
        lines += self._md_next()
        return "\n".join(lines)

    def _md_conclusion(self) -> list[str]:
        lines = ["## 一、先看结论（人话版）", ""]
        lines.append("- **一句话**：%s（%s）" % (self.status_text, _STATUS_LABEL.get(self.status, self.status)))
        lines.append("- **可观测性成熟度**：%.1f/100（%s %s）"
                     % (self.observability_score, self.grade, self.grade_label))
        prov = self.provenance or {}
        if prov:
            fmt = prov.get("trace_format") or "alang"
            state = "已适配" if prov.get("adapted") else "原生"
            lines.append("- **数据来源**：%s（%s） · 格式 %s（%s）"
                         % (prov.get("source_kind") or "-",
                            prov.get("layout") or "-", fmt, state))
        lat = self.latency_ms
        lines.append("- **规模**：%d 条 trace / %d 个 span；错误 span %d 个，出错 trace %.1f%%；"
                     "span P50 %s ms，P95 %s ms，P99 %s ms"
                     % (self.trace_count, self.span_count, self.error_spans,
                        100 * self.trace_error_rate, _fmt_ms(lat.get("p50", 0.0)),
                        _fmt_ms(lat.get("p95", 0.0)), _fmt_ms(lat.get("p99", 0.0))))
        if self.trace_latency_ms:
            tl = self.trace_latency_ms
            lines.append("- **端到端（按 trace 算，从最早到最晚 span）**：P50 %s ms，P95 %s ms，"
                         "最慢 %s ms；观测窗口 %.3f 秒，%.2f trace/秒"
                         % (_fmt_ms(tl.get("p50", 0.0)), _fmt_ms(tl.get("p95", 0.0)),
                            _fmt_ms(tl.get("max", 0.0)),
                            self.window_seconds, self.throughput_traces_per_sec))
        if self.self_time:
            top = self.self_time[0]
            lines.append("- **最花时间的环节**：`%s` 自身耗时 %s ms（占全部自身耗时 %.1f%%）"
                         % (top["name"], _fmt_ms(top["self_ms"]), top["pct"]))
        if self.slo:
            bits = []
            if "p95_ms" in self.slo:
                bits.append("P95 %s ms / 目标 %s ms → %s"
                            % (_fmt_ms(lat.get("p95", 0.0)), _fmt_ms(self.slo["p95_ms"]),
                               "达标" if self.slo.get("p95_ok") else "未达标"))
            if "error_rate" in self.slo:
                bits.append("错误 trace 率 %.1f%% / 目标 %.1f%% → %s"
                            % (100 * self.trace_error_rate, 100 * self.slo["error_rate"],
                               "达标" if self.slo.get("error_rate_ok") else "未达标"))
            if bits:
                lines.append("- **SLO**：" + "；".join(bits))
        lines.append("")
        return lines

    def _md_slow_fail(self) -> list[str]:
        lines = ["## 二、哪里慢、哪里错", ""]
        if self.slowest_spans:
            lines += ["### 最慢的 span", "", "| 排名 | trace | span | 耗时 ms | 占全部 span 耗时 |",
                      "|---|---|---|---|---|"]
            for i, r in enumerate(self.slowest_spans, 1):
                lines.append("| %d | `%s` | %s | %s | %.1f%% |"
                             % (i, str(r["trace_id"])[:12], r["name"],
                                _fmt_ms(r["duration_ms"]), r["share"]))
            lines.append("")
        if self.self_time:
            lines += ["### 自身耗时排名（瓶颈归因，近似）", "",
                      "| 排名 | 环节 | 自身耗时 ms | 占比 |", "|---|---|---|---|"]
            for i, r in enumerate(self.self_time[:8], 1):
                lines.append("| %d | %s | %s | %.1f%% |"
                             % (i, r["name"], _fmt_ms(r["self_ms"]), r["pct"]))
            lines += ["", "_口径：自身耗时 = span 总耗时 − 直接子 span 耗时之和；有并行子调用时会低估，"
                          "只用于找大头。_", ""]
        if self.critical_paths:
            lines += ["### 最长链路（关键路径）", ""]
            for r in self.critical_paths[:5]:
                chain = " → ".join("%s(%sms)" % (p["name"], _fmt_ms(p["duration_ms"]))
                                   for p in r["path"])
                lines.append("- `%s`（%s ms）：%s"
                             % (str(r["trace_id"])[:12], _fmt_ms(r["duration_ms"]), chain))
            lines.append("")
        if self.failure_clusters:
            lines += ["### 失败聚类（按 span 名 + 错误签名归一）", "",
                      "| 次数 | 涉及 trace | span | 错误摘要 |", "|---|---|---|---|"]
            for r in self.failure_clusters:
                lines.append("| %d | %d | %s | %s |"
                             % (r["count"], r["traces"], r["name"], r["message"]))
            lines.append("")
        if self.root_causes:
            lines += ["### 根因候选（每条失败 trace 里最深且最早失败的叶子 span）", ""]
            for r in self.root_causes:
                lines.append("- %s × %d：%s" % (r["name"], r["count"], r["message"]))
            lines.append("")
        if self.loops:
            lines += ["### 重复调用（可能是循环/重试失控）", ""]
            for r in self.loops[:5]:
                lines.append("- `%s`：%s 出现 %d 次（%s）"
                             % (str(r["trace_id"])[:12], r["name"], r["count"],
                                r.get("reason", "重复调用")))
            lines.append("")
        if not (self.slowest_spans or self.failure_clusters or self.loops):
            lines += ["- 没有可展示的延迟/失败明细。", ""]
        return lines

    def _md_cost(self) -> list[str]:
        tk = self.tokens
        lines = ["## 三、Token 与成本去向", ""]
        if not tk or tk.get("coverage", 0) == 0:
            return lines + ["- 这批 span 里没有 token / cost 属性：只能看延迟与错误，看不出钱花在哪一步。",
                            "- 建议：模型调用 span 的 attributes 记 `prompt_tokens`、`completion_tokens`、"
                            "`cost_usd`、`model`。", ""]
        note = ""
        if tk.get("cached_tokens", 0.0) > 0:
            rate = tk.get("cache_hit_rate")
            note = "；缓存命中 %.0f（输入缓存命中率 %s）" % (
                tk["cached_tokens"], ("%.0f%%" % (rate * 100)) if rate is not None else "未知")
        lines.append("- 合计 %.0f tokens（输入 %.0f / 输出 %.0f），成本 %.4f；覆盖 %.0f%% 的 span%s。"
                     % (tk.get("total_tokens", 0.0), tk.get("prompt_tokens", 0.0),
                        tk.get("completion_tokens", 0.0), tk.get("total_cost", 0.0),
                        100 * tk.get("coverage", 0.0), note))
        if tk.get("by_model"):
            lines += ["", "| 模型 | 调用次数 | tokens | 缓存命中 | 成本 |", "|---|---|---|---|---|"]
            for r in tk["by_model"]:
                lines.append("| %s | %d | %.0f | %.0f | %.4f |"
                             % (r["model"], r["calls"], r["tokens"],
                                r.get("cache", 0.0), r["cost"]))
        if tk.get("by_name"):
            lines += ["", "| 环节 | 调用次数 | tokens | 成本 |", "|---|---|---|---|"]
            for r in tk["by_name"][:8]:
                lines.append("| %s | %d | %.0f | %.4f |"
                             % (r["name"], r["calls"], r["tokens"], r["cost"]))
        lines.append("")
        return lines

    def _md_scorecard(self) -> list[str]:
        lines = ["## 四、可观测性成熟度评分（7 维）", "",
                 "| 维度 | 得分 | 权重 | 说明 |", "|---|---|---|---|"]
        for r in self.scorecard:
            lines.append("| %s | %.0f | %d | %s |"
                         % (r["name"], r["score"], r["weight"], r["note"]))
        lines.append("")
        return lines

    def _md_quality(self) -> list[str]:
        a = self.anomalies
        lines = ["## 五、数据质量与完整性提醒", ""]
        lines.append("- 缺失 trace_id：%d；未结束/无计时 span：%d；孤立 span：%d；重复 span_id：%d；负耗时：%d；"
                     "错误 span 无消息：%d；跳过无效行：%d"
                     % (a.get("missing_trace_id", 0), a.get("unfinished", 0), a.get("orphans", 0),
                        a.get("duplicates", 0), a.get("negative_duration", 0),
                        a.get("no_error_message", 0), a.get("bad_lines", 0)))
        for w in self.warnings:
            lines.append("- 注意：%s" % w)
        lines.append("")
        return lines

    def _md_advice(self) -> list[str]:
        lines = ["## 六、优化建议（按优先级）", ""]
        if not self.advice:
            return lines + ["- 没有发现需要改的点，保持现有埋点与回归节奏。", ""]
        for i, it in enumerate(self.advice, 1):
            lines.append("%d. **[%s · %s %s]** %s"
                         % (i, it.priority, it.layer, it.area, it.finding))
            lines.append("   - 做法：%s" % it.action)
        lines.append("")
        return lines

    def _md_next(self) -> list[str]:
        return ["## 七、下一步命令", "",
                "- 根因定位：`alang diagnose --trace <同一份 jsonl>`",
                "- 回归对比：`alang press --agent <被测> --qps 5 --duration 10` → `alang observe --trace ...`",
                "- 断言升级：把「最慢 span 不超 X ms」「失败率 < Y%」写成 suite 断言，接入 `alang eval`",
                "- 架构与规则体检：`alang review --symptoms ...` 可对照真实项目踩坑案例", ""]


# ── 新增：15 槽位压缩视图 + 单遍流式聚合（插在 _normalize_span 之后、observe() 之前）──
_SPAN_SLOTS = ("trace_id", "span_id", "parent_id", "name", "kind", "start", "end",
               "duration_ms", "timed", "negative", "error", "error_msg",
               "has_status", "index", "attributes")

_SLOT_POS = {k: i for i, k in enumerate(_SPAN_SLOTS)}


class _SpanView(dict):
    """仍是 dict 子类（isinstance(s, dict) 为真、s["attributes"]/s.get 照旧可用），
    但值存在一个定长 tuple 里，attributes 原位保留（不再弹出），供原 _usage_block 使用。"""
    __slots__ = ("_v",)

    def __new__(cls, values):
        self = dict.__new__(cls)
        self._v = tuple(values)
        return self

    def __init__(self, values):          # 不写 dict，避免 dict 膨胀
        pass

    def __getitem__(self, key):
        if isinstance(key, str):
            pos = _SLOT_POS.get(key)
            if pos is None:
                raise KeyError(key)
            return self._v[pos]
        return tuple.__getitem__(self._v, key)

    def get(self, key, default=None):
        pos = _SLOT_POS.get(key) if isinstance(key, str) else None
        return self._v[pos] if pos is not None else default

    def __contains__(self, key):
        return key in _SLOT_POS

    def __iter__(self):
        return iter(_SPAN_SLOTS)

    def __len__(self):
        return len(_SPAN_SLOTS)

    def keys(self):
        return _SPAN_SLOTS

    def items(self):
        return zip(_SPAN_SLOTS, self._v)

    def values(self):
        return iter(self._v)

    def __setitem__(self, key, val):     # 原 block 可能往 span 上挂临时键（如 _kids）
        raise TypeError("_SpanView is immutable; use a local dict instead")

    def __repr__(self):
        return "_SpanView(%r)" % (dict(self.items()),)


def _compact_span(span: dict) -> _SpanView:
    """把 _normalize_span 的 dict 压成 15 槽位；attributes 保留在第 15 槽不从内存丢。"""
    return _SpanView(tuple(span.get(k) for k in _SPAN_SLOTS))


def _observe_streaming(path: Path, trace_format: str, *, name: str,
                       slo_p95_ms: float, slo_error_rate: float, top: int,
                       loop_threshold: int):
    """单遍逐行解析整份 .jsonl/.ndjson：json.loads → _normalize_span → 压 15 槽（attrs 留存）
    → 用原 _usage_block / _groups_of / _tree_block / ... 组装 ObserveReport。
    非 JSONL 形态（空文件 / 无 span / pretty / 单行数组 / foreign / BOM 异常）一律返回
    None，由旧 `_load_source_meta` 路径处理，保证 warnings/bad_lines/provenance 逐字节一致。"""
    if trace_format not in ("auto", "alang"):                # 非 ALang 格式 → 旧路径
        return None
    warnings: list[str] = []
    spans: list[_SpanView] = []
    bad = skipped = 0
    parsed_any = False
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for lineno, raw_line in enumerate(fh, 1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    bad += 1
                    if len(warnings) < 3:
                        warnings.append("第 %d 行不是合法 JSON，已跳过" % lineno)
                    continue
                if isinstance(obj, list):                   # 单行数组 → 旧路径
                    return None
                if not isinstance(obj, dict):
                    bad += 1
                    if len(warnings) < 3:
                        warnings.append("第 %d 行不是 JSON 对象，已跳过" % lineno)
                    continue
                if trace_format == "auto":
                    from .trace_adapters import detect_format
                    if detect_format(obj) != "alang":       # OTLP/LangGraph/smolagents → 旧路径
                        return None
                parsed_any = True
                raw = obj.to_dict() if hasattr(obj, "to_dict") else obj
                norm = _normalize_span(raw, len(spans) + skipped)
                if norm is None:                            # 记录层跳过（如 isinstance 校验）
                    skipped += 1
                    continue
                spans.append(_compact_span(norm))
    except OSError:
        raise
    if not parsed_any or not spans:                          # 空文件 / 无有效 span → 旧路径
        return None
    if skipped:                                              # 与旧路径一致：记录层跳过计入 bad
        bad += skipped
    if bad > 3:
        warnings.append("共跳过 %d 行无效数据" % bad)
    groups, missing_trace, missing_span = _groups_of(spans)
    indexes = _index_groups(groups)
    tree = _tree_block(groups, indexes)
    fail = _failure_block(groups, top, indexes)
    loops = _loops_block(groups, loop_threshold, indexes)
    usage, _covered = _usage_block(spans)                    # attrs 仍在 → 原函数可直接用
    usage["coverage"] = round(_ratio(_covered, len(spans)), 3)
    base = _basic_stats(spans)
    lat = _latency_block(spans, groups)
    error_traces = sum(1 for s in groups.values() if any(x["error"] for x in s))
    stats = dict(base)
    stats.update({"orphans": tree["orphans"], "dup": tree["dup"],
                  "usage_cov": usage["coverage"], "bad_lines": bad,
                  "warn_kinds": len(warnings),
                  "root_cause_kinds": len(fail["root_causes"]),
                  "latency_ms": lat["latency_ms"],
                  "trace_error_rate": _ratio(error_traces, len(groups))})
    scorecard, overall, grade = _scorecard(stats)
    slo: dict = {}
    if slo_p95_ms and slo_p95_ms > 0:
        slo["p95_ms"] = float(slo_p95_ms)
        slo["p95_ok"] = lat["latency_ms"]["p95"] <= slo_p95_ms
    if slo_error_rate and slo_error_rate > 0:
        slo["error_rate"] = float(slo_error_rate)
        slo["error_rate_ok"] = stats["trace_error_rate"] <= slo_error_rate
    status, status_text = _verdict(stats, slo)
    rep = ObserveReport(
        name=name, span_count=len(spans), trace_count=len(groups),
        error_spans=base["error_spans"], error_traces=error_traces,
        span_error_rate=round(_ratio(base["error_spans"], len(spans)), 4),
        trace_error_rate=round(stats["trace_error_rate"], 4),
        latency_ms=lat["latency_ms"], trace_latency_ms=lat["trace_latency_ms"],
        window_seconds=lat["window_seconds"],
        throughput_traces_per_sec=lat["throughput_traces_per_sec"],
        slowest_spans=lat["slowest_spans"], self_time=tree["self_time"],
        critical_paths=tree["critical_paths"],
        failure_clusters=fail["failure_clusters"], root_causes=fail["root_causes"],
        loops=loops,
        anomalies={"missing_trace_id": missing_trace, "missing_span_id": missing_span,
                   "unfinished": base["unfinished"], "negative_duration": base["neg"],
                   "orphans": tree["orphans"], "duplicates": tree["dup"],
                   "no_error_message": base["error_spans"] - base["err_msg_cov"],
                   "bad_lines": bad},
        warnings=warnings, tokens=usage, scorecard=scorecard,
        observability_score=overall, grade=grade, grade_label=_GRADE_LABEL[grade],
        status=status, status_text=status_text, slo=slo,
        provenance={"trace_format": "alang", "source_kind": "file",
                    "layout": "jsonl", "adapted": False})     # 仅 ALang 原生 JSONL 会到这里
    rep.advice = _advice(rep)
    return rep


def observe(source: Any, *, name: str = "", slo_p95_ms: float = 0.0,
            slo_error_rate: float = 0.0, top: int = 5,
            loop_threshold: int = 4,
            trace_format: str = "auto") -> ObserveReport:
    """对一份 trace 数据做可观测性体检，返回 ObserveReport。

    source: JSONL/JSON 文件路径，或 list[dict]（也接受 Span 对象，经 to_dict）。
    也支持 OTLP JSON、OpenAI Agents SDK tracing export、LangGraph/LangSmith runs、
    smolagents `AgentMemory.get_full_steps()` 快照、Google ADK Event/Session JSON，
    通过 trace_format="auto" 自动识别（或显式指定
    otlp/openai-agents/langgraph/smolagents/google-adk）。
    slo_p95_ms / slo_error_rate 传 0 表示不设该项 SLO。
    """
    if isinstance(source, (str, Path)) and Path(source).suffix.lower() in (".jsonl", ".ndjson"):
        _r = _observe_streaming(Path(source), trace_format, name=name, slo_p95_ms=slo_p95_ms,
                                slo_error_rate=slo_error_rate, top=top, loop_threshold=loop_threshold)
        if _r is not None:
            return _r

    raw_items, bad_lines, warnings, provenance = _load_source_meta(source, trace_format)
    spans: list[dict[str, Any]] = []
    skipped = 0
    for i, raw in enumerate(raw_items):
        if hasattr(raw, "to_dict") and not isinstance(raw, dict):
            raw = raw.to_dict()
        norm = _normalize_span(raw, i)
        if norm is None:
            skipped += 1
            continue
        spans.append(norm)
    if raw_items and not spans:
        warnings.append("共 %d 条记录但没有一条能解析成 span" % len(raw_items))
    bad_lines += skipped
    groups, missing_trace, missing_span = _groups_of(spans)
    indexes = _index_groups(groups)
    tree = _tree_block(groups, indexes)
    fail = _failure_block(groups, top, indexes)
    loops = _loops_block(groups, loop_threshold, indexes)
    usage, _covered = _usage_block(spans)
    usage["coverage"] = round(_ratio(_covered, len(spans)), 3)
    base = _basic_stats(spans)
    lat = _latency_block(spans, groups)
    error_traces = sum(1 for s in groups.values() if any(x["error"] for x in s))
    stats = dict(base)
    stats.update({"orphans": tree["orphans"], "dup": tree["dup"],
                  "usage_cov": usage["coverage"], "bad_lines": bad_lines,
                  "warn_kinds": len(warnings),
                  "root_cause_kinds": len(fail["root_causes"]),
                  "latency_ms": lat["latency_ms"],
                  "trace_error_rate": _ratio(error_traces, len(groups))})
    scorecard, overall, grade = _scorecard(stats)
    slo: dict[str, Any] = {}
    if slo_p95_ms and slo_p95_ms > 0:
        slo["p95_ms"] = float(slo_p95_ms)
        slo["p95_ok"] = lat["latency_ms"]["p95"] <= slo_p95_ms
    if slo_error_rate and slo_error_rate > 0:
        slo["error_rate"] = float(slo_error_rate)
        slo["error_rate_ok"] = stats["trace_error_rate"] <= slo_error_rate
    status, status_text = _verdict(stats, slo)
    rep = ObserveReport(
        name=name, span_count=len(spans), trace_count=len(groups),
        error_spans=base["error_spans"], error_traces=error_traces,
        span_error_rate=round(_ratio(base["error_spans"], len(spans)), 4),
        trace_error_rate=round(stats["trace_error_rate"], 4),
        latency_ms=lat["latency_ms"], trace_latency_ms=lat["trace_latency_ms"],
        window_seconds=lat["window_seconds"],
        throughput_traces_per_sec=lat["throughput_traces_per_sec"],
        slowest_spans=lat["slowest_spans"], self_time=tree["self_time"],
        critical_paths=tree["critical_paths"],
        failure_clusters=fail["failure_clusters"], root_causes=fail["root_causes"],
        loops=loops,
        anomalies={"missing_trace_id": missing_trace, "missing_span_id": missing_span,
                   "unfinished": base["unfinished"], "negative_duration": base["neg"],
                   "orphans": tree["orphans"], "duplicates": tree["dup"],
                   "no_error_message": base["error_spans"] - base["err_msg_cov"],
                   "bad_lines": bad_lines},
        warnings=warnings, tokens=usage, scorecard=scorecard,
        observability_score=overall, grade=grade, grade_label=_GRADE_LABEL[grade],
        status=status, status_text=status_text, slo=slo,
        provenance=provenance)
    rep.advice = _advice(rep)
    return rep


def _sp(trace: str, sid: str, parent: str, name: str, kind: str, start_ms: float,
        end_ms: float, ok: bool = True, msg: str = "",
        attrs: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"trace_id": trace, "span_id": sid, "parent_id": parent, "name": name,
            "kind": kind, "start_ns": int(start_ms * 1_000_000),
            "end_ns": int(end_ms * 1_000_000),
            "attributes": attrs or {}, "status": {"code": "OK" if ok else "ERROR", "message": msg},
            "events": []}


def demo_trace() -> list[dict[str, Any]]:
    """一份确定性的演示 trace：慢检索、工具重复调用、限流失败、token 属性都有。"""
    llm1 = {"model": "demo-llm", "prompt_tokens": 900, "completion_tokens": 120, "cost_usd": 0.002}
    llm2 = {"model": "demo-llm", "prompt_tokens": 1400, "completion_tokens": 180, "cost_usd": 0.003}
    spans = [
        _sp("demo-trace-a", "a0", "", "agent.turn", "TURN", 0, 900),
        _sp("demo-trace-a", "a1", "a0", "retrieve", "TOOL", 50, 250),
        _sp("demo-trace-a", "a2", "a0", "llm.plan", "LLM", 250, 500, attrs=llm1),
        _sp("demo-trace-a", "a3", "a0", "tool.search", "TOOL", 500, 600),
        _sp("demo-trace-a", "a4", "a0", "tool.search", "TOOL", 600, 680),
        _sp("demo-trace-a", "a5", "a0", "tool.search", "TOOL", 680, 740),
        _sp("demo-trace-a", "a6", "a0", "tool.search", "TOOL", 740, 880, ok=False,
            msg="timeout: HTTP 504 for request 12345"),
        _sp("demo-trace-b", "b0", "", "agent.turn", "TURN", 1000, 2400),
        _sp("demo-trace-b", "b1", "b0", "retrieve", "TOOL", 1000, 1200),
        _sp("demo-trace-b", "b2", "b0", "llm.plan", "LLM", 1200, 1600, attrs=llm1),
        _sp("demo-trace-b", "b3", "b0", "tool.verify", "TOOL", 1600, 2200),
        _sp("demo-trace-b", "b4", "b0", "llm.answer", "LLM", 2200, 2400, attrs=llm2),
        _sp("demo-trace-c", "c0", "", "agent.turn", "TURN", 2500, 3500, ok=False,
            msg="rate limit 429 after 2 retries"),
        _sp("demo-trace-c", "c1", "c0", "retrieve", "TOOL", 2500, 2700),
        _sp("demo-trace-c", "c2", "c0", "llm.answer", "LLM", 2700, 3500, ok=False,
            msg="rate limit 429 after 2 retries", attrs=llm2),
    ]
    return spans