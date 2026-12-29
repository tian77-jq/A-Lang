"""A-Lang GameDev Loop —— 游戏开发/迭代智能体的零模型门禁与效率体检。

定位：把游戏开发过程中每轮「构建 -> 端到端通关 -> 规则/策略校验 -> 视觉评审 -> 产物冻结」
变成可审计的 ``alang_gamedev_v1`` 记录，用确定性代码回答三个问题：

1. 完成度：声明的门禁是否真的通过（加权通过率 + 失败门禁点名）；
2. 可靠性：是否有回归、是否把 flaky 当稳定通过、冻结产物是否带 sha256；
3. 效率：本轮 tokens / 耗时 / 模型调用 / 工具调用，以及每通过 1 权重门禁花了多少成本。

它不替代真实执行证据，也不编造未提供的成本：缺 tokens 时对应指标返回 ``None``，
提示里要求补齐。可作为智能体循环中的内嵌自检模块：每轮产出 JSONL -> ``gamedev_audit``
-> 失败门禁与 flaky 成为下一轮 hint；``--strict`` 时未达 pass 退出码 1，直接当 CI 门禁。
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

GAMEDEV_SCHEMA = "alang_gamedev_v1"
GAMEDEV_AUDIT_SCHEMA = "alang_gamedev_audit_v1"
_STAGES = ("iteration", "freeze")
_COST_KEYS = ("tokens", "elapsed_s", "model_calls", "tool_calls")


def _is_num(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _nonneg(value: Any) -> float | None:
    if value is None:
        return None
    if not _is_num(value) or float(value) < 0:
        raise ValueError("必须是非负数")
    return float(value)


def _normalize_gate(raw: Any, idx: int) -> tuple[dict[str, Any] | None, str]:
    if not isinstance(raw, dict):
        return None, "第 %d 个门禁不是对象" % idx
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        return None, "第 %d 个门禁缺少非空 name" % idx
    passed = raw.get("passed")
    if not isinstance(passed, bool):
        return None, "门禁 %s 的 passed 必须是 true/false" % name
    weight = raw.get("weight", 1.0)
    if not _is_num(weight) or float(weight) <= 0:
        return None, "门禁 %s 的 weight 必须是正数" % name
    flaky = raw.get("flaky", False)
    if not isinstance(flaky, bool):
        return None, "门禁 %s 的 flaky 必须是 true/false" % name
    detail = raw.get("detail", "")
    if detail is None:
        detail = ""
    if not isinstance(detail, str):
        return None, "门禁 %s 的 detail 必须是字符串" % name
    gate: dict[str, Any] = {
        "name": name.strip(),
        "passed": passed,
        "weight": float(weight),
        "flaky": flaky,
        "detail": detail.strip(),
    }
    if "score" in raw and raw["score"] is not None:
        if not _is_num(raw["score"]):
            return None, "门禁 %s 的 score 必须是数字" % name
        gate["score"] = float(raw["score"])
    if "threshold" in raw and raw["threshold"] is not None:
        if not _is_num(raw["threshold"]):
            return None, "门禁 %s 的 threshold 必须是数字" % name
        gate["threshold"] = float(raw["threshold"])
    return gate, ""


def _normalize_record(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """严格校验并规范化一条 ``alang_gamedev_v1`` 记录；坏记录返回原因。"""
    if not isinstance(raw, dict):
        return None, "记录不是 JSON 对象"
    if raw.get("schema") != GAMEDEV_SCHEMA:
        return None, "schema 不是 %s" % GAMEDEV_SCHEMA
    iteration = raw.get("iteration")
    if isinstance(iteration, bool) or not isinstance(iteration, int) or iteration < 1:
        return None, "iteration 必须是 >=1 的整数"
    project = raw.get("project", "default")
    if not isinstance(project, str) or not project.strip():
        return None, "project 必须是非空字符串"
    stage = raw.get("stage", "iteration")
    if stage not in _STAGES:
        return None, "stage 必须是 iteration 或 freeze"
    gates_raw = raw.get("gates")
    if not isinstance(gates_raw, list) or not gates_raw:
        return None, "gates 必须是非空数组"
    gates: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for i, item in enumerate(gates_raw, 1):
        gate, why = _normalize_gate(item, i)
        if gate is None:
            return None, why
        if gate["name"] in seen_names:
            return None, "门禁 name 重复：%s" % gate["name"]
        seen_names.add(gate["name"])
        gates.append(gate)

    regressions_raw = raw.get("regressions", [])
    if not isinstance(regressions_raw, list) or any(
            not isinstance(x, str) or not x.strip() for x in regressions_raw):
        return None, "regressions 必须是非空字符串数组"
    regressions = [x.strip() for x in regressions_raw]

    artifact_raw = raw.get("artifact")
    artifact: dict[str, Any] | None = None
    if artifact_raw is not None:
        if not isinstance(artifact_raw, dict):
            return None, "artifact 必须是对象"
        artifact = {}
        if "path" in artifact_raw and artifact_raw["path"] is not None:
            if not isinstance(artifact_raw["path"], str):
                return None, "artifact.path 必须是字符串"
            artifact["path"] = artifact_raw["path"]
        if "sha256" in artifact_raw and artifact_raw["sha256"] is not None:
            sha = artifact_raw["sha256"]
            if not isinstance(sha, str) or len(sha.strip()) != 64 or any(
                    c not in "0123456789abcdefABCDEF" for c in sha.strip()):
                return None, "artifact.sha256 必须是 64 位十六进制"
            artifact["sha256"] = sha.strip().lower()
        if "bytes" in artifact_raw and artifact_raw["bytes"] is not None:
            size = artifact_raw["bytes"]
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                return None, "artifact.bytes 必须是 >=0 的整数"
            artifact["bytes"] = size

    def _cost_like(key: str, strict_positive: bool = False) -> dict[str, float]:
        out: dict[str, float] = {}
        section = raw.get(key)
        if section is None:
            return out
        if not isinstance(section, dict):
            raise ValueError("%s 必须是对象" % key)
        for name in _COST_KEYS:
            if name in section and section[name] is not None:
                val = _nonneg(section[name])
                if val is not None and strict_positive and val <= 0:
                    raise ValueError("%s.%s 必须大于 0" % (key, name))
                if val is not None:
                    out[name] = val
        return out

    try:
        cost = _cost_like("cost")
        budget = _cost_like("budget", strict_positive=True)
    except ValueError as exc:
        return None, str(exc)

    notes = raw.get("notes", "")
    if notes is None:
        notes = ""
    if not isinstance(notes, str):
        return None, "notes 必须是字符串"

    record: dict[str, Any] = {
        "schema": GAMEDEV_SCHEMA,
        "project": project.strip(),
        "iteration": iteration,
        "stage": stage,
        "gates": gates,
        "regressions": regressions,
        "artifact": artifact,
        "cost": cost,
        "budget": budget,
        "notes": notes.strip(),
    }
    if "label" in raw and isinstance(raw["label"], str):
        record["label"] = raw["label"]
    return record, ""


@dataclass
class GameIterationReport:
    project: str
    iteration: int
    stage: str
    verdict: str
    completion_rate: float
    passed_weight: float
    total_weight: float
    passed_gates: list[str]
    failed_gates: list[str]
    flaky_gates: list[str]
    regressions: list[str]
    artifact: dict[str, Any] | None
    cost: dict[str, float]
    budget: dict[str, float]
    tokens_per_passed_weight: float | None
    hints: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _build_hints(rec: dict[str, Any], failed_gates: list[str], flaky_gates: list[str],
                 artifact_missing: bool, completion_rate: float,
                 cost: dict[str, float], budget: dict[str, float],
                 tokens_per_passed_weight: float | None) -> list[str]:
    hints: list[str] = []
    gate_by_name = {g["name"]: g for g in rec["gates"]}
    for name in failed_gates:
        detail = gate_by_name[name].get("detail", "")
        tail = "（%s）" % detail if detail else ""
        hints.append("先修硬门禁 %s%s；它未通过前不要写完成总结或进入下一轮" % (name, tail))
    if rec["regressions"]:
        hints.append("处理回归：%s；与上一轮截图/产物/SHA256 对照修复" % "、".join(rec["regressions"]))
    if artifact_missing:
        hints.append("freeze 阶段缺少可核验产物：补 artifact.sha256（64 位十六进制）与 bytes")
    for name in flaky_gates:
        hints.append("门禁 %s 本次通过但标记 flaky：冻结前重跑并通过，不把 flaky 当稳定通过" % name)
    for key, limit in budget.items():
        spent = cost.get(key)
        if spent is not None and spent > limit:
            hints.append("本轮 %s=%s 超出预算 %s：先砍范围或复用缓存，再继续堆功能" % (key, spent, limit))
    if completion_rate < 1.0 and not failed_gates:
        hints.append("完成度未到 100%：检查门禁权重与记录是否完整")
    if "tokens" not in cost:
        hints.append("本轮未记录 tokens，无法计算每权重成本：下一轮把调用统计写入 cost.tokens")
    return hints


def evaluate_game_iteration(raw: dict[str, Any]) -> GameIterationReport:
    """对单轮游戏开发记录做确定性体检；不调用模型、不推测缺失数据。"""
    rec, why = _normalize_record(raw)
    if rec is None:
        raise ValueError(why)
    gates = rec["gates"]
    total_weight = sum(g["weight"] for g in gates)
    passed = [g for g in gates if g["passed"]]
    failed = [g["name"] for g in gates if not g["passed"]]
    flaky = [g["name"] for g in gates if g["passed"] and g["flaky"]]
    passed_weight = sum(g["weight"] for g in passed)
    completion_rate = passed_weight / total_weight if total_weight else 0.0

    artifact = rec["artifact"]
    artifact_missing = rec["stage"] == "freeze" and not (artifact or {}).get("sha256")
    reasons: list[str] = []
    if failed:
        reasons.append("failed_gates=" + ",".join(failed))
    if rec["regressions"]:
        reasons.append("regressions=%d" % len(rec["regressions"]))
    if artifact_missing:
        reasons.append("artifact_sha256_missing")
    if reasons:
        verdict = "fail"
    elif flaky:
        verdict = "pass_with_caveat"
    else:
        verdict = "pass"

    cost = rec["cost"]
    budget = rec["budget"]
    tokens = cost.get("tokens")
    tokens_per_passed_weight = (tokens / passed_weight) if (
        tokens is not None and passed_weight > 0) else None

    hints = _build_hints(rec, failed, flaky, artifact_missing,
                         completion_rate, cost, budget, tokens_per_passed_weight)
    if failed and rec["stage"] == "freeze" and not artifact_missing:
        hints.append("冻结轮次的门禁未全过：先别打包，修复后以同一套门禁重跑")
    return GameIterationReport(
        project=rec["project"], iteration=rec["iteration"], stage=rec["stage"],
        verdict=verdict, completion_rate=round(completion_rate, 6),
        passed_weight=passed_weight, total_weight=total_weight,
        passed_gates=[g["name"] for g in passed], failed_gates=failed,
        flaky_gates=flaky, regressions=list(rec["regressions"]), artifact=artifact,
        cost=cost, budget=budget,
        tokens_per_passed_weight=round(tokens_per_passed_weight, 4)
        if tokens_per_passed_weight is not None else None,
        hints=hints, notes=rec["notes"],
    )


def game_iteration_hints(raw: dict[str, Any]) -> list[str]:
    """只取确定性下一轮提示（失败门禁/回归/flaky/预算/缺成本）。"""
    return evaluate_game_iteration(raw).hints


def _parse_file(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """读取单文件：JSONL、单对象或数组 JSON（含 BOM）均可。"""
    path = Path(path)
    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return [], [{"file": str(path), "line": 0, "error": "读取失败：%s" % exc}]
    if not text.strip():
        return [], [{"file": str(path), "line": 0, "error": "文件为空"}]

    def add(obj: Any, line: int, where: str = "") -> None:
        rec, why = _normalize_record(obj)
        if rec is None:
            errors.append({"file": str(path), "line": line,
                           "error": (where + "：" if where else "") + why})
        else:
            records.append(rec)

    lines = text.splitlines()
    saw_jsonl_object = False
    bad_lines: list[int] = []
    for lineno, raw_line in enumerate(lines, 1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            bad_lines.append(lineno)
            continue
        if isinstance(obj, dict):
            saw_jsonl_object = True
            add(obj, lineno)
        elif isinstance(obj, list):
            saw_jsonl_object = True
            for i, item in enumerate(obj, 1):
                add(item, lineno, "第 %d 个元素" % i)
        else:
            bad_lines.append(lineno)
    if saw_jsonl_object:
        for lineno in bad_lines:
            errors.append({"file": str(path), "line": lineno, "error": "不是合法 JSON 对象/数组"})
        return records, errors

    try:
        full = json.loads(text)
    except ValueError:
        for lineno in bad_lines:
            errors.append({"file": str(path), "line": lineno, "error": "不是合法 JSON"})
        return records, errors
    if isinstance(full, dict):
        add(full, 1)
    elif isinstance(full, list):
        for i, item in enumerate(full, 1):
            add(item, 1, "第 %d 个元素" % i)
    else:
        errors.append({"file": str(path), "line": 1, "error": "顶层必须是对象或数组"})
    return records, errors


def _collect(source: Any, pattern: str) -> tuple[list[tuple[dict[str, Any], str]], list[dict[str, Any]]]:
    items: list[tuple[dict[str, Any], str]] = []
    errors: list[dict[str, Any]] = []
    if isinstance(source, (str, Path)):
        root = Path(source)
        if root.is_dir():
            files = sorted(root.glob(pattern))
            alias = root / "alang_gamedev.jsonl"
            if alias.exists() and alias not in files:
                files.append(alias)
            if not files:
                raise ValueError("目录下没有匹配 %s 的记录文件：%s" % (pattern, root))
        else:
            if not root.exists():
                raise ValueError("输入文件不存在：%s" % root)
            files = [root]
        for file in files:
            recs, errs = _parse_file(file)
            items.extend((r, str(file)) for r in recs)
            errors.extend(errs)
    elif isinstance(source, (list, tuple)):
        for i, raw in enumerate(source, 1):
            rec, why = _normalize_record(raw)
            if rec is None:
                errors.append({"file": "<memory>", "line": i, "error": why})
            else:
                items.append((rec, "<memory>"))
    else:
        raise ValueError("source 必须是路径或记录列表")
    return items, errors


@dataclass
class GameDevAuditReport:
    schema: str
    name: str
    total: int
    pass_count: int
    caveat_count: int
    fail_count: int
    invalid_count: int
    avg_completion_rate: float | None
    total_tokens: float | None
    total_elapsed_s: float | None
    total_model_calls: float | None
    total_tool_calls: float | None
    tokens_per_passed_weight: float | None
    latest: list[dict[str, Any]]
    iterations: list[dict[str, Any]]
    errors: list[dict[str, Any]]
    warnings: list[str]
    strict_ok: bool
    strict_failures: list[str]
    hints: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_markdown(self) -> str:
        def fmt(value: float | None, suffix: str = "") -> str:
            if value is None:
                return "未记录"
            if float(value).is_integer():
                return "%d%s" % (int(value), suffix)
            return "%s%s" % (value, suffix)

        lines = [
            "# A-Lang GameDev 体检：%s" % self.name,
            "",
            "- 记录数：%d（pass %d / pass_with_caveat %d / fail %d / 坏记录 %d）"
            % (self.total, self.pass_count, self.caveat_count, self.fail_count, self.invalid_count),
            "- 平均门禁完成度：%s" % (
                "%.1f%%" % (self.avg_completion_rate * 100)
                if self.avg_completion_rate is not None else "未知"),
            "- 成本合计：tokens=%s，耗时=%s，模型调用=%s，工具调用=%s" % (
                fmt(self.total_tokens), fmt(self.total_elapsed_s, "s"),
                fmt(self.total_model_calls), fmt(self.total_tool_calls)),
            "- 每通过 1 权重门禁的 tokens：%s" % fmt(self.tokens_per_passed_weight),
            "- 严格门禁：%s" % ("通过" if self.strict_ok else "未通过"),
            "",
            "| 项目 | 轮次 | 阶段 | 结论 | 完成度 | 失败门禁 | flaky | 回归 |",
            "|---|---:|---|---|---:|---|---|---|",
        ]
        for it in self.iterations:
            lines.append("| %s | %d | %s | %s | %.1f%% | %s | %s | %s |" % (
                it["project"], it["iteration"], it["stage"], it["verdict"],
                it["completion_rate"] * 100,
                "、".join(it["failed_gates"]) or "—",
                "、".join(it["flaky_gates"]) or "—",
                "、".join(it["regressions"]) or "—"))
        if self.strict_failures:
            lines += ["", "## 严格门禁未通过项", ""]
            lines += ["- " + x for x in self.strict_failures]
        if self.hints:
            lines += ["", "## 下一轮提示（确定性）", ""]
            lines += ["- " + x for x in self.hints]
        if self.warnings:
            lines += ["", "## 告警", ""]
            lines += ["- " + x for x in self.warnings]
        if self.errors:
            lines += ["", "## 坏记录", ""]
            for err in self.errors:
                lines.append("- %s 第 %s 行：%s" % (
                    err.get("file", ""), err.get("line", 0), err.get("error", "")))
        return "\n".join(lines).rstrip() + "\n"


def gamedev_audit(source: Any, *, pattern: str = "*.alang_gamedev.jsonl",
                  name: str | None = None) -> GameDevAuditReport:
    """汇总游戏开发迭代记录，输出完成度/可靠性/成本体检与确定性提示。"""
    items, errors = _collect(source, pattern)
    evaluations: list[GameIterationReport] = []
    key_counts: dict[tuple[str, int], int] = {}
    for rec, _origin in items:
        key = (rec["project"], rec["iteration"])
        key_counts[key] = key_counts.get(key, 0) + 1
        evaluations.append(evaluate_game_iteration(rec))
    evaluations.sort(key=lambda r: (r.project, r.iteration))

    warnings: list[str] = []
    duplicates = sorted(k for k, n in key_counts.items() if n > 1)
    for project, iteration in duplicates:
        warnings.append("重复记录：%s 第 %d 轮出现 %d 次" % (
            project, iteration, key_counts[(project, iteration)]))

    pass_count = sum(1 for r in evaluations if r.verdict == "pass")
    caveat_count = sum(1 for r in evaluations if r.verdict == "pass_with_caveat")
    fail_count = sum(1 for r in evaluations if r.verdict == "fail")
    avg_completion = (sum(r.completion_rate for r in evaluations) / len(evaluations)
                      if evaluations else None)

    def _sum_cost(key: str) -> float | None:
        vals = [r.cost[key] for r in evaluations if key in r.cost]
        return sum(vals) if vals else None

    token_rows = [(r.cost["tokens"], r.passed_weight) for r in evaluations
                  if "tokens" in r.cost and r.passed_weight > 0]
    tokens_per_weight = None
    if token_rows:
        total_tok = sum(t for t, _ in token_rows)
        total_pw = sum(w for _, w in token_rows)
        tokens_per_weight = round(total_tok / total_pw, 4) if total_pw else None

    latest_map: dict[str, GameIterationReport] = {}
    for r in evaluations:
        prev = latest_map.get(r.project)
        if prev is None or r.iteration > prev.iteration:
            latest_map[r.project] = r
    latest = [latest_map[p].to_dict() for p in sorted(latest_map)]

    seen_hints: set[str] = set()
    hints: list[str] = []
    for r in evaluations:
        for h in r.hints:
            tagged = "%s#%d：%s" % (r.project, r.iteration, h)
            if tagged not in seen_hints:
                seen_hints.add(tagged)
                hints.append(tagged)

    strict_failures: list[str] = []
    for err in errors:
        strict_failures.append("坏记录 %s#%s：%s" % (
            err.get("file", ""), err.get("line", 0), err.get("error", "")))
    for project, iteration in duplicates:
        strict_failures.append("重复记录：%s#%d" % (project, iteration))
    for r in evaluations:
        if r.verdict != "pass":
            why: list[str] = []
            if r.failed_gates:
                why.append("failed_gates=" + ",".join(r.failed_gates))
            if r.flaky_gates:
                why.append("flaky=" + ",".join(r.flaky_gates))
            if r.regressions:
                why.append("regressions=%d" % len(r.regressions))
            if r.stage == "freeze" and not (r.artifact or {}).get("sha256"):
                why.append("artifact_sha256_missing")
            strict_failures.append("%s#%d %s%s" % (
                r.project, r.iteration, r.verdict,
                "（%s）" % "; ".join(why) if why else ""))

    return GameDevAuditReport(
        schema=GAMEDEV_AUDIT_SCHEMA,
        name=name or "gamedev",
        total=len(evaluations), pass_count=pass_count, caveat_count=caveat_count,
        fail_count=fail_count, invalid_count=len(errors),
        avg_completion_rate=round(avg_completion, 6) if avg_completion is not None else None,
        total_tokens=_sum_cost("tokens"), total_elapsed_s=_sum_cost("elapsed_s"),
        total_model_calls=_sum_cost("model_calls"), total_tool_calls=_sum_cost("tool_calls"),
        tokens_per_passed_weight=tokens_per_weight, latest=latest,
        iterations=[r.to_dict() for r in evaluations], errors=errors,
        warnings=warnings, strict_ok=not strict_failures,
        strict_failures=strict_failures, hints=hints,
    )


def gamedev_markdown(report: GameDevAuditReport) -> str:
    """把体检报告渲染为 Markdown。"""
    return report.to_markdown()