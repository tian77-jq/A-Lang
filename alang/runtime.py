# -*- coding: utf-8 -*-
"""Runtime —— 运行时自评卡审计：把「赛内零模型自评」接回 A-Lang 的场外证据链。

解决什么问题
------------
A-Lang 的 ``observe`` 看的是 trace（慢/错/钱），但「这题是否完成、flag 是否收齐、
工具错误/重复调用是否偏高、给下一题的提示是什么」属于运行时自评信息。若每个项目
都自己写一份审计脚本，字段口径会漂、失败记录会被漏掉、也难以做 CI 门禁。

本模块定义并审计 ``alang_runtime_v1``：零模型、确定性、纯标准库的运行时自评卡，
可读取单个 JSONL 文件或目录中的 ``*.alang_runtime.jsonl``（含 ``alang_runtime.jsonl``），
并可与 trace 目录做一一对应检查：缺卡、孤儿卡、坏记录、重复 task_id 都会明确报出。

边界
----
- 自评卡是「内部自诊断」，不是官方评分公式，也不替代 ``alang eval`` 的断言结果；
- 默认只读输入，不调用模型、不发网络请求；
- 不把任何具体题的 flag/答案写进框架。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

RUNTIME_SCHEMA = "alang_runtime_v1"
_AUDIT_SCHEMA = "alang_runtime_audit_v1"
_DEFAULT_PATTERN = "*.alang_runtime.jsonl"
_NUMERIC_FIELDS = (
    "flag_total", "flags_accepted", "completion_rate", "steps", "prompt_tokens",
    "completion_tokens", "tokens", "calls", "elapsed_ms", "tool_errors",
    "repeat_guards", "tool_count", "unique_tool_count",
)


def _num(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int = 0) -> int:
    return int(round(_num(value, float(default))))


def _text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(x) for x in value if isinstance(x, (str, int, float)) and str(x).strip()]


def _normalize_record(obj: Any) -> tuple[dict[str, Any] | None, str]:
    """校验并归一一条 ``alang_runtime_v1`` 记录；返回 (record, error)。"""
    if not isinstance(obj, dict):
        return None, "记录不是 JSON 对象"
    schema = obj.get("schema")
    if schema != RUNTIME_SCHEMA:
        return None, "schema 不是 %s（收到 %r）" % (RUNTIME_SCHEMA, schema)
    task_id = obj.get("task_id")
    if not isinstance(task_id, str) or not task_id.strip():
        return None, "缺少非空 task_id"
    completed = obj.get("completed")
    if not isinstance(completed, bool):
        return None, "completed 不是布尔值"
    scores = obj.get("scores")
    if not isinstance(scores, dict):
        return None, "缺少 scores 对象"
    health = scores.get("health")
    if isinstance(health, bool) or not isinstance(health, (int, float)):
        return None, "scores.health 缺失或不是数值"
    rec = dict(obj)
    rec["task_id"] = task_id.strip()
    rec["category"] = str(obj.get("category") or "unknown")
    rec["stop_reason"] = str(obj.get("stop_reason") or "")
    rec["findings"] = _text_list(obj.get("findings"))
    rec["next_hints"] = _text_list(obj.get("next_hints"))
    rec["score_values"] = {str(k): _num(v) for k, v in scores.items() if not isinstance(v, bool)}
    for key in _NUMERIC_FIELDS:
        if key in obj:
            rec[key] = _num(obj[key])
    return rec, ""


def _parse_whole_json(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """pretty JSON 回退：整份文件是一个对象或一个数组。"""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        return [], [{"file": str(path), "line": 0, "error": "读取失败：%s" % exc}]
    try:
        whole = json.loads(text)
    except ValueError as exc:
        return [], [{"file": str(path), "line": 0,
                     "error": "不是合法 JSON/JSONL：%s" % exc}]
    items = whole if isinstance(whole, list) else [whole]
    recs, errs = [], []
    for i, obj in enumerate(items, 1):
        rec, why = _normalize_record(obj)
        if rec is None:
            errs.append({"file": str(path), "line": i, "error": why})
        else:
            recs.append(rec)
    return recs, errs


def _parse_file(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """读取一个 scorecard 文件；兼容逐行 JSONL 与单对象/数组 JSON。

    大文件：单遍逐行流式，不把整份文本读进内存。
    回退：只有在没有任何一行形成 mapping 记录时才认定是 pretty JSON，
          才做整文件解析（此时输入通常是一份单对象/数组，体积可控）。
    """
    path = Path(path)
    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    try:
        fh = path.open("r", encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        return [], [{"file": str(path), "line": 0, "error": "读取失败：%s" % exc}]

    any_content = False
    saw_mapping = False
    list_rows: list[int] = []
    bad_syntax: list[int] = []
    with fh:
        for lineno, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line:
                continue
            any_content = True
            try:
                obj = json.loads(line)
            except ValueError:
                # 允许整份文件是 pretty-printed JSON（单对象或数组）：逐行阶段先记下，
                # 若全文解析成功就不算坏行；若全文也失败则逐行坏行会被报出。
                bad_syntax.append(lineno)
                continue
            if isinstance(obj, dict):
                saw_mapping = True
                rec, why = _normalize_record(obj)
                if rec is None:
                    errors.append({"file": str(path), "line": lineno, "error": why})
                else:
                    records.append(rec)
            elif isinstance(obj, list):
                # 单行数组也按“数组 = 一组记录”处理，兼容单行 pretty 数组；
                # 混在 JSONL 里的列表行不再被误判为“记录不是 JSON 对象”。
                list_rows.append(lineno)
                for i, item in enumerate(obj, 1):
                    rec, why = _normalize_record(item)
                    if rec is None:
                        errors.append({"file": str(path), "line": lineno,
                                       "error": "第 %d 个元素：%s" % (i, why)})
                    else:
                        records.append(rec)
            else:
                bad_syntax.append(lineno)

    if not any_content:
        return [], [{"file": str(path), "line": 0, "error": "文件为空"}]

    if saw_mapping:
        for lineno in bad_syntax:
            errors.append({"file": str(path), "line": lineno, "error": "不是合法 JSON"})
        return records, errors

    # 没有任何 dict 行：可能整份是 pretty JSON（单对象/数组），回退全文。
    if not list_rows:
        return _parse_whole_json(path)

    for lineno in bad_syntax:
        errors.append({"file": str(path), "line": lineno, "error": "不是合法 JSON"})
    return records, errors


def _scorecard_files(source: Any, pattern: str = _DEFAULT_PATTERN) -> list[Path]:
    p = Path(source)
    if p.is_file():
        return [p]
    if p.is_dir():
        files = sorted(p.glob(pattern))
        if pattern == _DEFAULT_PATTERN:
            # 常见落盘名 state/alang_runtime.jsonl（没有前导点）
            files.extend(sorted(p.glob("alang_runtime.jsonl")))
        seen: set[Path] = set()
        out: list[Path] = []
        for f in files:
            if f.is_file() and f not in seen:
                seen.add(f)
                out.append(f)
        return out
    raise FileNotFoundError("输入路径不存在：%s" % p)


def _trace_task_ids(trace_dir: Any) -> set[str]:
    p = Path(trace_dir)
    if not p.is_dir():
        raise FileNotFoundError("trace 目录不存在：%s" % p)
    ids: set[str] = set()
    for f in sorted(p.glob("*.jsonl")):
        if f.name == "alang_runtime.jsonl" or f.name.endswith(".alang_runtime.jsonl"):
            continue
        ids.add(f.stem)
    return ids


@dataclass
class RuntimeAuditReport:
    """``alang runtime`` 的机器可读结果。"""

    name: str = ""
    source: str = ""
    pattern: str = _DEFAULT_PATTERN
    files: int = 0
    records: int = 0
    completed: int = 0
    completion_rate: float = 0.0
    flags_accepted: float = 0.0
    flag_total: float = 0.0
    total_tokens: float = 0.0
    total_prompt_tokens: float = 0.0
    total_completion_tokens: float = 0.0
    total_calls: float = 0.0
    total_steps: float = 0.0
    total_elapsed_s: float = 0.0
    total_tool_errors: float = 0.0
    total_repeat_guards: float = 0.0
    avg_health: float = 0.0
    avg_scores: dict[str, float] = field(default_factory=dict)
    by_category: dict[str, dict[str, Any]] = field(default_factory=dict)
    findings: dict[str, int] = field(default_factory=dict)
    next_hints: dict[str, int] = field(default_factory=dict)
    duplicate_task_ids: list[str] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    trace_count: int | None = None
    missing_task_ids: list[str] = field(default_factory=list)
    orphan_task_ids: list[str] = field(default_factory=list)
    strict_ok: bool = True
    strict_failures: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["schema"] = _AUDIT_SCHEMA
        return d

    def to_markdown(self) -> str:
        return runtime_markdown(self)


def _top(counter: dict[str, int], limit: int = 10) -> list[tuple[str, int]]:
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:max(0, limit)]


def runtime_markdown(report: RuntimeAuditReport, *, top: int = 10) -> str:
    """先人话结论，再对应关系/成本/题型/建议，最后审计边界。"""
    lines = ["# A-Lang Runtime 自评审计：%s" % (report.name or report.source or "(未命名)"), ""]
    lines.append("## 一、先看结论")
    lines.append("")
    verdict = "通过" if report.strict_ok else "未通过"
    lines.append("- 审计结论：**%s**（%s）" % (verdict, "strict" if report.strict_failures else "记录完整"))
    lines.append("- 完成度：**%d / %d 题**（%.1f%%）；平均内部健康分 **%.1f**"
                 % (report.completed, report.records, 100.0 * report.completion_rate,
                    report.avg_health))
    lines.append("- 成本：**%d tokens** / %d 次模型调用 / %d 步 / %.1f 秒"
                 % (report.total_tokens, report.total_calls, report.total_steps,
                    report.total_elapsed_s))
    if report.trace_count is not None:
        lines.append("- 与 trace 对应：trace %d 条 / scorecard %d 条；缺卡 %d，孤儿卡 %d"
                     % (report.trace_count, report.records, len(report.missing_task_ids),
                        len(report.orphan_task_ids)))
    if report.strict_failures:
        lines.append("- 未通过原因：" + "；".join(report.strict_failures[:6]))
    lines.append("")

    lines.append("## 二、审计范围与数据质量")
    lines.append("")
    lines.append("- 来源：`%s`（pattern `%s`），共读取 %d 个文件" % (report.source, report.pattern, report.files))
    lines.append("- 有效 scorecard：%d；坏记录：%d；重复 task_id：%d"
                 % (report.records, len(report.errors), len(report.duplicate_task_ids)))
    if report.errors:
        for e in report.errors[:5]:
            loc = "%s:%s" % (e.get("file", "?"), e.get("line", 0))
            lines.append("  - %s %s" % (loc, e.get("error", "坏记录")))
    if report.duplicate_task_ids:
        lines.append("- 重复 task_id：%s" % "、".join(report.duplicate_task_ids[:10]))
    if report.missing_task_ids:
        lines.append("- trace 有但 scorecard 缺：%s" % "、".join(report.missing_task_ids[:10]))
    if report.orphan_task_ids:
        lines.append("- scorecard 有但 trace 缺：%s" % "、".join(report.orphan_task_ids[:10]))
    lines.append("")

    lines.append("## 三、成本与完成度")
    lines.append("")
    lines.append("- 收齐 flag：%d / %d；工具错误 %d 次；重复调用拦截 %d 次"
                 % (report.flags_accepted, report.flag_total, report.total_tool_errors,
                    report.total_repeat_guards))
    lines.append("- tokens：总 %d（prompt %d / completion %d）；调用 %d 次；%d 步"
                 % (report.total_tokens, report.total_prompt_tokens,
                    report.total_completion_tokens, report.total_calls, report.total_steps))
    if report.avg_scores:
        parts = ["%s %.1f" % (k, v) for k, v in sorted(report.avg_scores.items())]
        lines.append("- 平均自评分：%s" % "，".join(parts))
    lines.append("")

    if report.by_category:
        lines.append("## 四、按题型")
        lines.append("")
        lines.append("| 题型 | 题数 | 完成 | tokens | 平均健康分 |")
        lines.append("|---|---:|---:|---:|---:|")
        for cat, row in sorted(report.by_category.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
            lines.append("| %s | %d | %d | %d | %.1f |"
                         % (cat, row["count"], row["completed"], row["tokens"], row["avg_health"]))
        lines.append("")

    lines.append("## 五、高频诊断与下一题提示")
    lines.append("")
    if report.findings:
        lines.append("- findings：" + "；".join("%s ×%d" % (k, v) for k, v in _top(report.findings, top)))
    else:
        lines.append("- findings：无")
    if report.next_hints:
        lines.append("- next_hints：" + "；".join("%s ×%d" % (k, v) for k, v in _top(report.next_hints, top)))
    else:
        lines.append("- next_hints：无")
    lines.append("")

    lines.append("## 六、边界")
    lines.append("")
    lines.append("- 自评卡是**内部自诊断**（完成度/可靠性/效率），不是官方评分公式，也不替代 `alang eval` 的断言结论。")
    lines.append("- `--strict` 只校验记录合法、无重复 task_id、与 trace 一一对应；失败题的 scorecard 仍是有效证据，不会被静默丢弃。")
    lines.append("")
    return "\n".join(lines)


class _Accumulator:
    """单遍聚合器：只接收“首次出现”的记录，重复 task_id 按原顺序记入 dup。

    与旧版逐字段等价：
    - 顶层计数字段用 ``r.get(key)`` + ``_num``（原始字段口径）；
    - avg_scores / by_category.health 用 ``r["score_values"]``（归一后口径），
      两套来源互不混用；
    - 所有 round() 都推迟到报告组装时统一执行，累加过程只用 float。
    """

    __slots__ = (
        "n", "completed", "sum_flags_acc", "sum_flags_total", "sum_tokens",
        "sum_prompt", "sum_completion", "sum_calls", "sum_steps", "sum_elapsed_ms",
        "sum_tool_errors", "sum_repeat_guards", "health_sum", "score_sums",
        "findings", "hints", "by_category", "seen", "dup",
    )

    def __init__(self) -> None:
        self.n = 0
        self.completed = 0
        # 初值与旧版内置 sum(...) 的 int 0 一致：0 条记录时 round(0, n) 仍为 int 0，
        # 有记录时 0 + float 才变 float，从而 to_dict() 逐字节等价（0 vs 0.0 不漂移）。
        self.sum_flags_acc = 0
        self.sum_flags_total = 0
        self.sum_tokens = 0
        self.sum_prompt = 0
        self.sum_completion = 0
        self.sum_calls = 0
        self.sum_steps = 0
        self.sum_elapsed_ms = 0
        self.sum_tool_errors = 0
        self.sum_repeat_guards = 0
        self.health_sum = 0.0
        self.score_sums: dict[str, float] = {}
        self.findings: dict[str, int] = {}
        self.hints: dict[str, int] = {}
        self.by_category: dict[str, dict[str, Any]] = {}
        self.seen: set[str] = set()
        self.dup: list[str] = []

    def add(self, rec: dict[str, Any]) -> None:
        tid = rec["task_id"]
        if tid in self.seen:
            if tid not in self.dup:
                self.dup.append(tid)
            return
        self.seen.add(tid)

        completed = rec["completed"]
        self.n += 1
        self.completed += 1 if completed else 0
        self.sum_flags_acc += _num(rec.get("flags_accepted"))
        self.sum_flags_total += _num(rec.get("flag_total"))
        self.sum_tokens += _num(rec.get("tokens"))
        self.sum_prompt += _num(rec.get("prompt_tokens"))
        self.sum_completion += _num(rec.get("completion_tokens"))
        self.sum_calls += _num(rec.get("calls"))
        self.sum_steps += _num(rec.get("steps"))
        self.sum_elapsed_ms += _num(rec.get("elapsed_ms"))
        self.sum_tool_errors += _num(rec.get("tool_errors"))
        self.sum_repeat_guards += _num(rec.get("repeat_guards"))

        values = rec["score_values"]
        health = values.get("health", 0.0)
        self.health_sum += health
        for k, v in values.items():
            self.score_sums[k] = self.score_sums.get(k, 0.0) + v

        for f in rec["findings"]:
            self.findings[f] = self.findings.get(f, 0) + 1
        for h in rec["next_hints"]:
            self.hints[h] = self.hints.get(h, 0) + 1

        cat = rec["category"]
        row = self.by_category.setdefault(cat, {"count": 0, "completed": 0, "tokens": 0.0,
                                                "health_sum": 0.0, "avg_health": 0.0})
        row["count"] += 1
        row["completed"] += 1 if completed else 0
        row["tokens"] += _num(rec.get("tokens"))
        row["health_sum"] += health

    def avg_scores(self) -> dict[str, float]:
        if not self.n:
            return {}
        return {k: round(self.score_sums[k] / self.n, 2)
                for k in sorted(self.score_sums)}

    def finish_by_category(self) -> dict[str, dict[str, Any]]:
        for row in self.by_category.values():
            row["tokens"] = int(round(row["tokens"]))
            row["avg_health"] = (round(row.pop("health_sum") / row["count"], 2)
                                 if row["count"] else 0.0)
        return self.by_category


class _AuditRun:
    """一次遍历的产物容器：报告 + 可选收集的归一化记录（首次出现顺序）。

    第十八轮起 ``records`` 可以是 list，也可以是承载惰性序列的等价对象
    （例如 ``runtime_audit_to_spool`` 的 list 子类）；字段名与语义不变。
    """

    __slots__ = ("report", "records")

    def __init__(self, report: "RuntimeAuditReport", records: Any) -> None:
        self.report = report
        self.records = records


class _RecordSpool:
    """把归一化记录逐条追加写到临时 JSONL 文件，不在内存里留存。

    - 文件用 ``encoding="utf-8"``、``newline=""`` 打开，写入的 ``\\n`` 原样落盘；
      读回时 universal newlines 会把 ``\\r\\n`` 还原为 ``\\n``，``json.loads`` 结果不变；
    - 只追加、不 seek，故 Windows 上不会退化成 O(n^2) 的定长补写。
    """

    __slots__ = ("path", "_fh", "count")

    def __init__(self, path: Any) -> None:
        self.path = path
        self._fh = open(path, "a", encoding="utf-8", newline="")
        self.count = 0

    def write(self, rec: dict[str, Any]) -> None:
        self._fh.write(json.dumps(rec, ensure_ascii=False))
        self._fh.write("\n")
        self.count += 1

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass

    def __enter__(self) -> "_RecordSpool":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def __call__(self, rec: dict[str, Any]) -> None:      # 直接当 sink 用：sink=spool
        self.write(rec)


class _SpooledRecords(list):
    """惰性 records 序列：``isinstance(x, list) is True``，但不常驻内存。

    ``json.dump`` 对 list 子类仍走原生 encoder：用 ``__len__`` 预取长度、
    逐项迭代产出 dict，因此输出与原 list[dict] **逐字节相同**
    （缩进/分隔符/键序/数值字面量/数组顺序全部一致）。
    """

    def __init__(self, path: Any, count: int = -1) -> None:
        super().__init__()
        self._spool_path = str(path)
        self._count = count

    def __len__(self) -> int:
        if self._count < 0:
            n = 0
            with open(self._spool_path, "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        n += 1
            self._count = n
        return self._count

    def __iter__(self):
        with open(self._spool_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    yield json.loads(line)

    def __bool__(self) -> bool:
        return len(self) > 0

    def __repr__(self) -> str:          # 避免基类打印整个空 list 造成误导
        return "<_SpooledRecords path=%r count=%d>" % (self._spool_path, len(self))

    def __reduce__(self):
        raise TypeError("_SpooledRecords 不支持 pickle")


def _run_audit(source: Any, *, trace_dir: Any = None,
               pattern: str = _DEFAULT_PATTERN, name: str = "",
               keep_records: bool = False,
               keep_order: str = "iter",
               record_sink: Callable[[dict[str, Any]], None] | None = None) -> _AuditRun:
    """单遍实现：一次 ``_scorecard_files`` / ``_parse_file`` 遍历同时完成聚合与记录收集。

    ``keep_records=False`` 且 ``record_sink is None`` 时在累加后立即丢弃归一化记录；
    ``record_sink`` 非空时把“首次出现（按 task_id 去重）”的记录**逐条**交给 sink，
    调用方自行决定落临时文件，主进程不保留任何 records 列表。
    """
    acc = _Accumulator()
    errors: list[dict[str, Any]] = []
    files: list[str] = []
    collected: list[dict[str, Any]] = []
    seen_tid: set[str] = set()
    sink_count = 0

    def _keep(rec: dict[str, Any]) -> None:
        nonlocal sink_count
        if record_sink is not None:
            # 与 _dedup_records(iter_runtime_records(source)) 完全同序：首现 task_id 才交 sink
            tid = str(rec.get("task_id") or "")
            if tid in seen_tid:
                return
            seen_tid.add(tid)
            record_sink(rec)
            sink_count += 1
            return
        if not keep_records:
            return
        if keep_order == "iter":
            # 与 _dedup_records(iter_runtime_records(source)) 完全同序：
            # 按出现顺序、只保留首次出现的 task_id（含首次即重复的记录，均保留第一条）。
            tid = str(rec.get("task_id") or "")
            if tid in seen_tid:
                return
            seen_tid.add(tid)
        collected.append(rec)

    if isinstance(source, (list, tuple)):
        for i, obj in enumerate(source, 1):
            rec, why = _normalize_record(obj)
            if rec is None:
                errors.append({"file": "(inline)", "line": i, "error": why})
            else:
                _keep(rec)
                acc.add(rec)
    elif isinstance(source, dict):
        rec, why = _normalize_record(source)
        if rec is None:
            errors.append({"file": "(inline)", "line": 1, "error": why})
        else:
            _keep(rec)
            acc.add(rec)
    else:
        for path in _scorecard_files(source, pattern):
            files.append(str(path))
            recs, errs = _parse_file(path)
            for rec in recs:
                _keep(rec)
                acc.add(rec)
            errors.extend(errs)
            del recs

    seen = acc.seen
    dup = acc.dup
    n = acc.n

    trace_ids: set[str] | None = None
    missing: list[str] = []
    orphan: list[str] = []
    if trace_dir is not None:
        trace_ids = _trace_task_ids(trace_dir)
        missing = sorted(trace_ids - seen)
        orphan = sorted(seen - trace_ids)

    completed = acc.completed
    avg_health = acc.health_sum / n if n else 0.0
    avg_scores = acc.avg_scores()
    by_category = acc.finish_by_category()

    strict_failures: list[str] = []
    if errors:
        strict_failures.append("坏记录 %d 条" % len(errors))
    if dup:
        strict_failures.append("重复 task_id %d 个" % len(dup))
    if trace_ids is not None:
        if missing:
            strict_failures.append("缺 scorecard %d 条" % len(missing))
        if orphan:
            strict_failures.append("孤儿 scorecard %d 条" % len(orphan))
    if n == 0:
        strict_failures.append("没有可审计的 scorecard")

    report = RuntimeAuditReport(
        name=name or (Path(source).name if isinstance(source, (str, Path)) else "inline"),
        source=str(source) if not isinstance(source, (list, tuple, dict)) else "(inline)",
        pattern=pattern,
        files=len(files),
        records=n,
        completed=completed,
        completion_rate=round(completed / n, 4) if n else 0.0,
        flags_accepted=round(acc.sum_flags_acc, 2),
        flag_total=round(acc.sum_flags_total, 2),
        total_tokens=round(acc.sum_tokens, 1),
        total_prompt_tokens=round(acc.sum_prompt, 1),
        total_completion_tokens=round(acc.sum_completion, 1),
        total_calls=round(acc.sum_calls, 1),
        total_steps=round(acc.sum_steps, 1),
        total_elapsed_s=round(acc.sum_elapsed_ms / 1000.0, 3),
        total_tool_errors=round(acc.sum_tool_errors, 1),
        total_repeat_guards=round(acc.sum_repeat_guards, 1),
        avg_health=round(avg_health, 2),
        avg_scores=avg_scores,
        by_category=by_category,
        findings=dict(sorted(acc.findings.items(), key=lambda kv: (-kv[1], kv[0]))),
        next_hints=dict(sorted(acc.hints.items(), key=lambda kv: (-kv[1], kv[0]))),
        duplicate_task_ids=dup,
        errors=errors,
        trace_count=len(trace_ids) if trace_ids is not None else None,
        missing_task_ids=missing,
        orphan_task_ids=orphan,
        strict_ok=not strict_failures,
        strict_failures=strict_failures,
    )
    if record_sink is not None:
        # sink 路径下 records 由调用方承载（list 或惰性序列），这里返回空 list 占位
        return _AuditRun(report, [])
    return _AuditRun(report, collected)


def runtime_audit_with_record_sink(source: Any,
                                   record_sink: Callable[[dict[str, Any]], None], *,
                                   trace_dir: Any = None,
                                   pattern: str = _DEFAULT_PATTERN, name: str = ""
                                   ) -> RuntimeAuditReport:
    """单遍审计 + 把“首次出现”的归一化记录**逐条**交给 ``record_sink``。

    与 ``runtime_audit_with_records`` 的 report 完全相同、records 交出的顺序也完全
    相同（出现顺序、按 task_id 首次去重），区别只是不把 records 攒在内存里。
    ``record_sink`` 可为普通 callable，也可为 ``_RecordSpool`` 实例。
    """
    if not callable(record_sink):
        raise TypeError("record_sink 必须是可调用对象")
    return _run_audit(source, trace_dir=trace_dir, pattern=pattern, name=name,
                      keep_records=False, keep_order="iter",
                      record_sink=record_sink).report


def runtime_audit_to_spool(source: Any, spool_path: Any, *,
                           trace_dir: Any = None,
                           pattern: str = _DEFAULT_PATTERN, name: str = ""
                           ) -> tuple[RuntimeAuditReport, "_SpooledRecords"]:
    """单遍审计 + 记录落临时 JSONL spool，返回 (report, 惰性 records 序列)。

    返回的第二个元素是 ``list`` 子类（``_SpooledRecords``），``isinstance(x, list)``
    为真、``len()``/迭代/``json.dump`` 行为与原 list[dict] 逐字节一致，
    但**不常驻内存**；调用方在序列化完成后自行删除 ``spool_path``。
    ``spool_path`` 建议由调用方创建于系统临时目录（``tempfile.mkdtemp``），
    禁止写入 trace 输入目录。
    """
    path = Path(spool_path)
    spool = _RecordSpool(path)
    try:
        report = runtime_audit_with_record_sink(
            source, spool.write, trace_dir=trace_dir, pattern=pattern, name=name)
        count = spool.count
    finally:
        spool.close()
    return report, _SpooledRecords(path, count)


def runtime_audit_with_records(source: Any, *, trace_dir: Any = None,
                               pattern: str = _DEFAULT_PATTERN, name: str = ""
                               ) -> tuple[RuntimeAuditReport, list[dict[str, Any]]]:
    """单遍审计 + 同时返回归一化记录（按出现顺序、首次 task_id 去重）。

    返回的 records 与旧脚本 ``_dedup_records(iter_runtime_records(source))`` 逐项等价，
    字段顺序与内容即 ``_normalize_record`` 的产物，可直接写入历史报告。
    """
    run = _run_audit(source, trace_dir=trace_dir, pattern=pattern, name=name,
                     keep_records=True, keep_order="iter")
    return run.report, run.records


def runtime_audit(source: Any, *, trace_dir: Any = None,
                  pattern: str = _DEFAULT_PATTERN, name: str = "") -> RuntimeAuditReport:
    """审计 ``alang_runtime_v1`` 自评卡；支持单文件、目录或 list[dict]。

    单遍实现：文件/目录分支逐个文件 ``_parse_file`` 后立刻喂给累加器，
    不保留全量 records；inline 分支复用同一累加器，输出与旧版逐字节一致。
    """
    return _run_audit(source, trace_dir=trace_dir, pattern=pattern, name=name,
                      keep_records=False, keep_order="iter").report

def iter_runtime_records(source: Any, *, pattern: str = _DEFAULT_PATTERN) -> Iterable[dict[str, Any]]:
    """低层辅助：逐条产出合法记录（不聚合）。"""
    if isinstance(source, (list, tuple)):
        for obj in source:
            rec, _ = _normalize_record(obj)
            if rec is not None:
                yield rec
        return
    for path in _scorecard_files(source, pattern):
        recs, _ = _parse_file(path)
        yield from recs