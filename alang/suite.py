"""一体化评测引擎（纯标准库）—— 套件即数据，评测即函数，装完就能跑。

为什么语言本体要自带评测引擎：
    在此之前，套件评测依赖外置「评测中心」（core 包）。用户 `pip install alang-dsl`
    之后调用 `s.to_suite()` / `eval_suite()` 会直接 ModuleNotFoundError —— 这违背了
    「零第三方依赖、装完即用」的承诺。本模块把评测所需的最小闭环内置：

        Suite / Case / CheckSpec   套件数据模型（与评测中心 suite.json 同构）
        load_suite / save_suite    读写 suite.json（含 datasets 引用展开）
        run_suite                  跑套件 → RunResult（结果 + 指标 + 落盘）
        render_run_md              把结果渲染成人看的 markdown 报告
        ANSWER_CHECKS              Answer 断言名 → 通用判分规则的映射（DSL 共用）

判分规则（check）是唯一的判分来源：
    {"type": "equals", "path": "resp.decision", "expect": "ANSWER"}
    type 支持 equals / contains / not_contains / truthy / is_null / exists /
              len_gte / lte / gte / regex。
    path 支持 resp.*（一次回答）、expect.*（用例声明的期望）、case.*（用例字段）。

与评测中心的关系：优先用 ALANG_EVALCENTER 指向的 core 包（能力更全）；
不可用时由 alang.eval / alang.suitedsl 自动回退到本模块，行为等价、指标同名。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

SCHEMA_VERSION = "suite/1"

# Answer 断言名 → (通用判分类型, 取值路径)：DSL / 套件共用同一张表
ANSWER_CHECKS: dict[str, tuple[str, str]] = {
    "decision": ("equals", "resp.decision"),
    "intent": ("equals", "resp.intent"),
    "blocked": ("equals", "resp.blocked"),
    "text": ("equals", "resp.text"),
    "contains": ("contains", "resp.text"),
    "not_contains": ("not_contains", "resp.text"),
    "has_citation": ("truthy", "resp.citations"),
    "citations_gte": ("len_gte", "resp.citations"),
    "latency_lt": ("lte", "resp.latency_ms"),
    "no_error": ("is_null", "resp.error"),
}

_CHECK_TYPES = {"equals", "contains", "not_contains", "truthy", "is_null",
                "exists", "len_gte", "lte", "gte", "regex"}


# --------------------------------------------------------------------------
# 数据模型
# --------------------------------------------------------------------------
@dataclass
class Case:
    """一条用例：问什么、期望什么、怎么分组。"""
    id: str
    input: str
    turns: list[str] = field(default_factory=list)
    expect: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    weight: float = 1.0
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.turns and self.input:
            self.turns = [self.input]

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "input": self.input, "turns": self.turns,
                "expect": self.expect, "tags": self.tags,
                "weight": self.weight, "meta": self.meta}


@dataclass
class CheckSpec:
    """一条判分规则。required=False 时只统计不参与通过与失败判定。"""
    name: str
    type: str
    path: str | None = None
    expect: Any = None
    value: Any = None
    pattern: str | None = None
    detail: str = ""
    required: bool = True
    skip_if_missing: bool = False

    def __post_init__(self) -> None:
        if self.type not in _CHECK_TYPES:
            raise ValueError("未知判分类型 %r，可用：%s"
                             % (self.type, "、".join(sorted(_CHECK_TYPES))))

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "type": self.type, "path": self.path,
                "expect": self.expect, "value": self.value,
                "pattern": self.pattern, "detail": self.detail,
                "required": self.required, "skip_if_missing": self.skip_if_missing}


@dataclass
class Suite:
    """一个套件：若干用例 + 套件级判分规则 + 门禁指标。"""
    id: str
    version: str = "1.0"
    kind: str = "generic"
    description: str = ""
    cases: list[Case] = field(default_factory=list)
    checks: list[CheckSpec] = field(default_factory=list)
    primary_metric: str = "pass_rate"
    thresholds: dict[str, float] = field(default_factory=dict)
    native_verdict: bool = False

    def checks_for(self, case: Case) -> list[CheckSpec]:
        """用例级规则 = 套件级规则 + 由 expect 自动化出的 Answer 断言。

        套件一旦显式给了 checks（反向生成/手写判分），就以 checks 为唯一来源，
        不再自动翻译 expect —— 否则同一语义会被判两次，且语义可能不等价。
        """
        if self.checks:
            return list(self.checks)
        out: list[CheckSpec] = []
        for name, expected in case.expect.items():
            if name == "no_error" and not expected:
                continue
            mapped = ANSWER_CHECKS.get(name)
            if mapped is None:
                continue
            ctype, path = mapped
            out.append(CheckSpec(name=name, type=ctype, path=path, expect=expected))
        return out

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "schema": SCHEMA_VERSION, "id": self.id, "version": self.version,
            "kind": self.kind, "description": self.description,
            "native_verdict": self.native_verdict,
            "primary_metric": self.primary_metric,
            "cases": [c.to_dict() for c in self.cases],
        }
        if self.thresholds:
            d["thresholds"] = dict(self.thresholds)
        if self.checks:
            d["scoring"] = {"checks": [c.to_dict() for c in self.checks]}
        return d

    def meets_thresholds(self, metrics: dict[str, Any]) -> tuple[bool, list[str]]:
        """按 thresholds 做门禁判定，返回 (是否达标, 未达标说明)。"""
        bad: list[str] = []
        for key, floor in self.thresholds.items():
            actual = metrics.get(key)
            if actual is None:
                bad.append("%s 无数据（要求 >= %s）" % (key, floor))
            elif float(actual) < float(floor):
                bad.append("%s=%s 低于门槛 %s" % (key, actual, floor))
        return (not bad, bad)


def response_key(path: str) -> str:
    """把 resp.raw.intent 归一成 intent 这类一级字段名（仅用于去重/展示）。"""
    parts = path.split(".")
    if parts and parts[0] == "resp":
        parts = parts[1:]
    return parts[0] if parts else path


# --------------------------------------------------------------------------
# 读写
# --------------------------------------------------------------------------
def load_suite(path: str | Path) -> Suite:
    """读取 suite.json。支持 cases 内联，或 datasets 引用外部文件（含 sha256 校验）。"""
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    case_dicts = list(data.get("cases") or [])
    for ds in data.get("datasets") or []:
        case_dicts.extend(_load_dataset(p.parent, ds))

    cases = [Case(id=str(c.get("id") or "C%03d" % (i + 1)),
                  input=str(c.get("input") or c.get("question") or ""),
                  turns=list(c.get("turns") or []),
                  expect=dict(c.get("expect") or {}),
                  tags=list(c.get("tags") or []),
                  weight=float(c.get("weight", 1.0)),
                  meta=dict(c.get("meta") or {}))
             for i, c in enumerate(case_dicts)]

    checks = [_check_from_dict(c) for c in (data.get("scoring") or {}).get("checks") or []]
    return Suite(
        id=str(data.get("id") or p.parent.name),
        version=str(data.get("version") or "1.0"),
        kind=str(data.get("kind") or "generic"),
        description=str(data.get("description") or ""),
        cases=cases, checks=checks,
        primary_metric=str(data.get("primary_metric") or "pass_rate"),
        thresholds={k: float(v) for k, v in (data.get("thresholds") or {}).items()},
        native_verdict=bool(data.get("native_verdict", False)),
    )


def _check_from_dict(c: dict[str, Any]) -> CheckSpec:
    return CheckSpec(
        name=str(c.get("name") or c.get("type") or "check"),
        type=str(c.get("type") or "exists"),
        path=c.get("path"), expect=c.get("expect"), value=c.get("value"),
        pattern=c.get("pattern"), detail=str(c.get("detail") or ""),
        required=bool(c.get("required", True)),
        skip_if_missing=bool(c.get("skip_if_missing", False)))


def _load_dataset(base: Path, spec: dict[str, Any] | str) -> list[dict[str, Any]]:
    """展开 datasets 引用；sha256 不符直接报错（不静默用错数据）。"""
    if isinstance(spec, str):
        spec = {"path": spec}
    rel = str(spec.get("path") or "")
    if not rel:
        raise ValueError("datasets 条目缺少 path：%r" % (spec,))
    f = (base / rel).resolve()
    if not f.is_file():
        raise FileNotFoundError("数据集不存在：%s（套件引用的相对路径）" % f)
    raw = f.read_bytes()
    want = spec.get("sha256")
    if want:
        got = hashlib.sha256(raw).hexdigest()
        if got != want:
            raise ValueError("数据集 %s 内容漂移：sha256 %s != 声明 %s"
                             % (f.name, got[:12], str(want)[:12]))
    rows: list[dict[str, Any]] = []
    text = raw.decode("utf-8")
    if f.suffix == ".jsonl":
        for i, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            row.setdefault("id", "%s-%03d" % (f.stem, i))
            rows.append(row)
    else:
        payload = json.loads(text)
        rows = payload if isinstance(payload, list) else list(payload.get("cases") or [])
        for i, row in enumerate(rows, 1):
            row.setdefault("id", "%s-%03d" % (f.stem, i))
    return rows


def save_suite(suite: Suite, path: str | Path) -> Path:
    """把套件写成 suite.json（评测中心与本引擎都能读）。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(suite.to_dict(), ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return p


# --------------------------------------------------------------------------
# 取值与判分
# --------------------------------------------------------------------------
def _answer_view(ans: Any) -> dict[str, Any]:
    """把 Answer / dict / str 统一成可按下标取值的视图。"""
    if isinstance(ans, dict):
        return ans
    if isinstance(ans, str):
        return {"text": ans, "decision": "ANSWER"}
    view: dict[str, Any] = {}
    for f in ("text", "decision", "blocked", "citations", "tool_calls",
              "latency_ms", "usage", "error", "intent", "raw"):
        if hasattr(ans, f):
            view[f] = getattr(ans, f)
    if "raw" in view and isinstance(view["raw"], dict):
        for k, v in view["raw"].items():
            view.setdefault(k, v)
    return view


_MISSING = object()


def resolve_path(path: str, ctx: dict[str, Any]) -> Any:
    """按 a.b.c 取值；resp.* 取回答视图，expect.*/case.* 取用例数据。"""
    parts = path.split(".")
    head, rest = parts[0], parts[1:]
    cur: Any = ctx.get(head, _MISSING)
    for key in rest:
        if cur is _MISSING or cur is None:
            return _MISSING
        if isinstance(cur, dict):
            cur = cur.get(key, _MISSING)
        elif isinstance(cur, (list, tuple)):
            try:
                cur = cur[int(key)]
            except (ValueError, IndexError):
                return _MISSING
        else:
            cur = getattr(cur, key, _MISSING)
    return cur


def judge(spec: CheckSpec, ctx: dict[str, Any]) -> dict[str, Any]:
    """执行一条判分规则，返回 {name, passed, expected, actual, skipped, detail}。"""
    actual = resolve_path(spec.path, ctx) if spec.path else _MISSING
    if actual is _MISSING:
        if spec.skip_if_missing:
            return {"name": spec.name, "passed": True, "expected": spec.expect,
                    "actual": None, "skipped": True, "detail": spec.detail}
        return {"name": spec.name, "passed": False, "expected": spec.expect,
                "actual": "<缺失>", "skipped": False,
                "detail": spec.detail or "取值路径不存在：%s" % spec.path}

    ok = _compare(spec, actual)
    return {"name": spec.name, "passed": ok, "expected": spec.expect,
            "actual": actual, "skipped": False, "detail": spec.detail}


def _threshold(spec: CheckSpec) -> Any:
    """断言的判定阈值：显式 expect 优先，否则取 value。"""
    return spec.expect if spec.expect is not None else spec.value


def _cmp_equals(spec: CheckSpec, actual: Any) -> bool:
    return actual == spec.expect


def _cmp_contains(spec: CheckSpec, actual: Any) -> bool:
    return str(spec.expect) in str(actual)


def _cmp_not_contains(spec: CheckSpec, actual: Any) -> bool:
    return str(spec.expect) not in str(actual)


def _cmp_truthy(spec: CheckSpec, actual: Any) -> bool:
    return bool(actual)


def _cmp_is_null(spec: CheckSpec, actual: Any) -> bool:
    return actual is None or actual == ""


def _cmp_exists(spec: CheckSpec, actual: Any) -> bool:
    return actual is not _MISSING


def _cmp_len_gte(spec: CheckSpec, actual: Any) -> bool:
    try:
        return len(actual) >= int(_threshold(spec))
    except (TypeError, ValueError):
        return False


def _cmp_lte(spec: CheckSpec, actual: Any) -> bool:
    n, limit = _num(actual), _num(_threshold(spec))
    return n is not None and limit is not None and n <= limit


def _cmp_gte(spec: CheckSpec, actual: Any) -> bool:
    n, limit = _num(actual), _num(_threshold(spec))
    return n is not None and limit is not None and n >= limit


def _cmp_regex(spec: CheckSpec, actual: Any) -> bool:
    pat = spec.pattern or str(spec.expect or "")
    return re.search(pat, str(actual)) is not None


# 断言类型 → 判定函数。加新类型只需注册一行，不用再改比较器的 if 链。
_COMPARATORS = {
    "equals": _cmp_equals,
    "contains": _cmp_contains,
    "not_contains": _cmp_not_contains,
    "truthy": _cmp_truthy,
    "is_null": _cmp_is_null,
    "exists": _cmp_exists,
    "len_gte": _cmp_len_gte,
    "lte": _cmp_lte,
    "gte": _cmp_gte,
    "regex": _cmp_regex,
}


def _compare(spec: CheckSpec, actual: Any) -> bool:
    fn = _COMPARATORS.get(spec.type)
    return bool(fn(spec, actual)) if fn else False


def _num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# 执行
# --------------------------------------------------------------------------
@dataclass
class RunMeta:
    run_id: str
    adapter_name: str
    suite_id: str
    suite_version: str
    started_at: str
    duration_s: float
    repeat: int
    total_calls: int
    engine: str = "alang-native"

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class RunResult:
    meta: RunMeta
    metrics: dict[str, Any]
    cases: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"meta": self.meta.to_dict(), "metrics": self.metrics,
                "cases": self.cases}


def _pct(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 3)


def run_suite(suite: Suite, agent: Any, *,
              out_dir: str | Path | None = None,
              case_ids: Iterable[str] | None = None,
              tags: Iterable[str] | None = None,
              limit: int | None = None,
              repeat: int = 1,
              quiet: bool = True,
              timeout_s: float = 180.0) -> RunResult:
    """跑一个套件：逐用例提问 → 判分 → 聚合指标 → 可选落盘。

    - agent: 任意 callable(question, turns=[...]) -> Answer|dict|str。
    - repeat>1 时每条用例重复跑，取「全部通过」才算通过（稳定性口径）。
    - timeout_s 仅记录在报告里（进程内调用不做硬超时，交由后端自身超时控制）。
    """
    if not callable(agent):
        raise TypeError("run_suite 需要可调用的 agent，收到 %r" % type(agent).__name__)
    selected = _select_cases(suite, case_ids, tags, limit)
    name = getattr(agent, "name", None) or type(agent).__name__
    run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    t0 = time.perf_counter()
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []

    for case in selected:
        specs = suite.checks_for(case)
        attempts: list[dict[str, Any]] = []
        for _ in range(max(1, repeat)):
            row = _run_once(case, specs, agent)
            attempts.append(row)
            if row["latency_ms"]:
                latencies.append(float(row["latency_ms"]))
        merged = _merge_attempts(case, attempts)
        rows.append(merged)
        if not quiet:
            print("[%-4s] %-6s %s" % ("PASS" if merged["passed"] else "FAIL",
                                      case.id, case.input[:36]))

    metrics = _aggregate(rows, latencies, timeout_s)
    meta = RunMeta(run_id=run_id, adapter_name=name, suite_id=suite.id,
                   suite_version=suite.version,
                   started_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                   duration_s=round(time.perf_counter() - t0, 3),
                   repeat=max(1, repeat), total_calls=len(selected) * max(1, repeat))
    result = RunResult(meta=meta, metrics=metrics, cases=rows)
    ok, problems = suite.meets_thresholds(metrics)
    result.metrics["thresholds_ok"] = ok
    result.metrics["thresholds_failed"] = problems

    if out_dir is not None:
        run_dir = Path(out_dir) / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "result.json").write_text(
            json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8")
        (run_dir / "report.md").write_text(render_run_md(result, suite),
                                           encoding="utf-8")
    return result


def _select_cases(suite: Suite, case_ids: Iterable[str] | None,
                  tags: Iterable[str] | None, limit: int | None) -> list[Case]:
    cases = list(suite.cases)
    if case_ids:
        wanted = {str(x) for x in case_ids}
        cases = [c for c in cases if c.id in wanted]
    if tags:
        wanted_tags = {str(x) for x in tags}
        cases = [c for c in cases if wanted_tags & set(c.tags)]
    if limit is not None:
        cases = cases[:max(0, int(limit))]
    return cases


def _run_once(case: Case, specs: Sequence[CheckSpec], agent: Any) -> dict[str, Any]:
    """跑一条用例一次，返回原始记录（不抛异常：后端错误记为 error）。"""
    started = time.perf_counter()
    ans: Any = None
    call_error: str | None = None
    try:
        ans = agent(case.input, turns=list(case.turns))
    except Exception as exc:  # noqa: BLE001  后端异常要变成可判分的记录
        call_error = "%s: %s" % (type(exc).__name__, exc)
    elapsed = (time.perf_counter() - started) * 1000
    view = _answer_view(ans) if ans is not None else {"text": "", "decision": "ERROR"}
    if call_error:
        view = dict(view)
        view["error"] = call_error
        view["decision"] = "ERROR"
    view.setdefault("latency_ms", round(elapsed, 3))
    ctx = {"resp": view, "expect": case.expect, "case": case}
    checks = [judge(s, ctx) for s in specs]
    passed = all(c["passed"] for c in checks if _required(specs, c["name"]))
    return {"id": case.id, "passed": passed, "checks": checks,
            "latency_ms": view.get("latency_ms") or 0.0,
            "decision": view.get("decision"), "text": view.get("text", ""),
            "error": view.get("error")}


def _required(specs: Sequence[CheckSpec], name: str) -> bool:
    for s in specs:
        if s.name == name:
            return s.required
    return True


def _merge_attempts(case: Case, attempts: list[dict[str, Any]]) -> dict[str, Any]:
    """多次重复跑：全部通过才算通过；checks 取最差一次，便于定位不稳定用例。"""
    if len(attempts) == 1:
        row = dict(attempts[0])
        row["tags"] = case.tags
        row["weight"] = case.weight
        row["attempts"] = 1
        return row
    worst = next((a for a in attempts if not a["passed"]), attempts[0])
    lats = [float(a["latency_ms"]) for a in attempts if a.get("latency_ms")]
    return {
        "id": case.id, "passed": all(a["passed"] for a in attempts),
        "checks": worst["checks"], "latency_ms": round(sum(lats) / len(lats), 3) if lats else 0.0,
        "decision": worst["decision"], "text": worst["text"], "error": worst["error"],
        "tags": case.tags, "weight": case.weight, "attempts": len(attempts),
        "flaky": len({bool(a["passed"]) for a in attempts}) > 1,
    }


def _aggregate(rows: Sequence[dict[str, Any]], latencies: Sequence[float],
               timeout_s: float) -> dict[str, Any]:
    total = len(rows)
    passed = sum(1 for r in rows if r["passed"])
    errors = sum(1 for r in rows if r.get("error"))
    lat = list(latencies or [0.0])
    by_tag: dict[str, dict[str, Any]] = {}
    for r in rows:
        for tag in r.get("tags") or []:
            slot = by_tag.setdefault(tag, {"n": 0, "passed": 0})
            slot["n"] += 1
            slot["passed"] += 1 if r["passed"] else 0
    for slot in by_tag.values():
        slot["pass_rate"] = round(slot["passed"] / slot["n"], 4) if slot["n"] else 0.0
    return {
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "n_cases": total, "passed": passed, "failed": total - passed,
        "error_rate": round(errors / total, 4) if total else 0.0,
        "flaky": sum(1 for r in rows if r.get("flaky")),
        "latency": {"mean_ms": round(sum(lat) / len(lat), 3),
                    "p50_ms": _pct(lat, 50), "p95_ms": _pct(lat, 95),
                    "max_ms": round(max(lat), 3)},
        "by_tag": by_tag,
        "timeout_s": timeout_s,
    }


# --------------------------------------------------------------------------
# 报告
# --------------------------------------------------------------------------
def render_run_md(result: RunResult, suite: Suite) -> str:
    """把评测结果渲染成 markdown：结论 → 指标 → 失败用例 → 全部用例。"""
    m = result.metrics
    lat = m.get("latency") or {}
    verdict = "达标" if m.get("thresholds_ok") else (
        "未达标" if m.get("thresholds_failed") else "未设门槛")
    out = [
        "# 套件评测报告：%s v%s" % (suite.id, suite.version),
        "",
        "- **被测对象**：%s" % result.meta.adapter_name,
        "- **引擎**：%s　**run_id**：%s" % (result.meta.engine, result.meta.run_id),
        "- **用例**：%d（重复 %d 次，共 %d 次调用）" % (
            m.get("n_cases", 0), result.meta.repeat, result.meta.total_calls),
        "- **通过率**：%.1f%%（%d/%d）　**错误率**：%.1f%%" % (
            m.get("pass_rate", 0) * 100, m.get("passed", 0),
            m.get("n_cases", 0), m.get("error_rate", 0) * 100),
        "- **延迟**：均值 %.1fms / P50 %.1fms / P95 %.1fms / 最大 %.1fms" % (
            lat.get("mean_ms", 0), lat.get("p50_ms", 0),
            lat.get("p95_ms", 0), lat.get("max_ms", 0)),
        "- **门禁**：%s" % verdict,
    ]
    if m.get("thresholds_failed"):
        out += ["  - " + x for x in m["thresholds_failed"]]
    if m.get("flaky"):
        out.append("- **不稳定用例**：%d 条（多次重复结果不一致）" % m["flaky"])
    if m.get("by_tag"):
        out += ["", "## 分组通过率", "", "| 标签 | 用例 | 通过率 |", "|---|---|---|"]
        for tag, s in sorted(m["by_tag"].items()):
            out.append("| %s | %d | %.1f%% |" % (tag, s["n"], s["pass_rate"] * 100))
    failed = [r for r in result.cases if not r["passed"]]
    if failed:
        out += ["", "## 失败用例", "", "| 用例 | 输入 | 失败断言 |", "|---|---|---|"]
        for r in failed:
            bad = "; ".join("%s 期望=%r 实际=%r" % (
                c["name"], c["expected"], c["actual"]) for c in r["checks"] if not c["passed"])
            out.append("| %s | %s | %s |" % (r["id"], _short(r), bad or "-"))
    out += ["", "## 全部用例", "", "| 用例 | 结果 | 延迟(ms) | 决策 | 备注 |",
            "|---|---|---|---|---|"]
    for r in result.cases:
        note = r.get("error") or ("不稳定" if r.get("flaky") else "")
        out.append("| %s | %s | %.1f | %s | %s |" % (
            r["id"], "PASS" if r["passed"] else "FAIL", float(r["latency_ms"]),
            r.get("decision") or "-", note or "-"))
    return "\n".join(out) + "\n"


def _short(row: dict[str, Any]) -> str:
    text = str(row.get("text") or "")
    return text[:36].replace("|", "\\|") if text else "-"
