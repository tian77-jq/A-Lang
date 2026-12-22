"""A2P——智能体运行状态上报协议（Agent-to-Protocol，`a2p/1`）。

ALP（`alp/1`）解决的是「怎么问、怎么答」：把异构智能体归一成统一回答。
A2P 解决的是另一半——「长程跑得怎么样」：让外部 runner / 评测器知道一次运行
是否中断、是否恢复、恢复了几次、步数预算有没有耗尽、跨轮状态检查是否通过。

协议不是 SDK：实现方不需要 import `alang`，只要按 `docs/A2P_SPEC.md` 写出 JSON
（单个对象、`{"reports": [...]}` 容器或 JSONL 每行一条），或把同一 JSON 通过任意
通道交给评测方即可。`alang horizon --input runs.a2p.jsonl` 会直接消费它。

模块提供：
- `build_state_report(...)`：参考构造函数（不是强制依赖）；
- `A2PRecorder`：可选的运行状态记录器（边跑边记事件/中断/恢复/状态检查，收尾产出报告）；
- `validate_state_report(report)`：纯标准库校验器（错误 / 警告分开）；
- `state_report_schema()`：JSON Schema（draft 2020-12）；
- `load_reports(...)` / `validate_reports(...)`：读取与批量校验；
- `to_horizon_case(...)` / `reports_to_horizon_input(...)`：转成 `alang horizon` 输入；
- `try_cases_from_text(...)` / `try_cases_from_obj(...)`：供 `horizon` 自动识别。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

A2P_VERSION = "a2p/1"
A2P_SCHEMA = "a2p-state/1.0"
A2P_SCHEMA_URL = "https://github.com/tian77-jq/A-Lang/blob/main/docs/A2P_STATE.schema.json"

ALLOWED_STATUS = ("completed", "failed", "interrupted", "recovered", "stalled", "running")
STANDARD_EVENT_TYPES = (
    "run.started", "run.interrupted", "run.resumed", "recovery.attempt",
    "state.check", "run.completed", "run.failed", "run.stalled",
)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_nonneg_num(v: Any) -> bool:
    return _is_num(v) and v >= 0


def state_report_schema() -> dict[str, Any]:
    """返回 A2P 状态报告的 JSON Schema（draft 2020-12），供第三方直接使用。"""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": A2P_SCHEMA_URL,
        "title": "A2P Agent State Report v1",
        "description": "A2P（a2p/1）长程运行状态上报：只上报可核对的最小状态证据，不要求上传完整轨迹。",
        "type": "object",
        "required": ["protocol", "run_id", "status", "outcome", "lifecycle", "state_checks"],
        "properties": {
            "protocol": {"const": A2P_VERSION},
            "run_id": {"type": "string", "minLength": 1},
            "case_id": {"type": "string"},
            "agent": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "version": {"type": "string"},
                },
            },
            "status": {"enum": list(ALLOWED_STATUS)},
            "outcome": {
                "type": "object",
                "required": ["passed"],
                "properties": {
                    "passed": {"type": "boolean"},
                    "failure_reason": {"type": ["string", "null"]},
                },
            },
            "lifecycle": {
                "type": "object",
                "required": ["steps", "interrupted", "recovered", "recovery_attempts",
                             "step_budget_exceeded"],
                "properties": {
                    "steps": {"type": "number", "minimum": 0},
                    "interrupted": {"type": "boolean"},
                    "recovered": {"type": ["boolean", "null"]},
                    "recovery_attempts": {"type": ["number", "null"], "minimum": 0},
                    "step_budget_exceeded": {"type": "boolean"},
                },
            },
            "state_checks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["name", "passed"],
                    "properties": {
                        "name": {"type": "string", "minLength": 1},
                        "passed": {"type": "boolean"},
                        "observed": {},
                        "expected": {},
                    },
                },
            },
            "interruptions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "at_step": {"type": "number", "minimum": 0},
                        "reason": {"type": "string"},
                        "resumed": {"type": "boolean"},
                    },
                },
            },
            "state_summary": {"type": "object"},
            "events": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["type"],
                    "properties": {
                        "seq": {"type": "integer", "minimum": 1},
                        "type": {"type": "string", "minLength": 1},
                        "at": {"type": "string"},
                        "data": {"type": "object"},
                    },
                },
            },
            "metrics": {"type": "object"},
            "artifacts": {"type": "object"},
            "timestamps": {"type": "object"},
        },
    }


def build_state_report(
    run_id: str,
    *,
    case_id: str | None = None,
    status: str = "completed",
    passed: bool = True,
    failure_reason: str | None = None,
    steps: float = 0,
    interrupted: bool = False,
    recovered: bool | None = None,
    recovery_attempts: float | None = None,
    step_budget_exceeded: bool = False,
    state_checks: list[dict[str, Any]] | None = None,
    agent: dict[str, str] | None = None,
    interruptions: list[dict[str, Any]] | None = None,
    state_summary: dict[str, Any] | None = None,
    events: list[dict[str, Any]] | None = None,
    metrics: dict[str, Any] | None = None,
    artifacts: dict[str, Any] | None = None,
    timestamps: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造一条 A2P v1 状态报告；只是参考实现，第三方可手写同等 JSON。"""
    if status not in ALLOWED_STATUS:
        raise ValueError("status 必须是 %s 之一，收到 %r" % (" / ".join(ALLOWED_STATUS), status))
    report: dict[str, Any] = {
        "protocol": A2P_VERSION,
        "run_id": str(run_id),
        "status": status,
        "outcome": {"passed": bool(passed)},
        "lifecycle": {
            "steps": steps,
            "interrupted": bool(interrupted),
            "recovered": recovered,
            "recovery_attempts": recovery_attempts,
            "step_budget_exceeded": bool(step_budget_exceeded),
        },
        "state_checks": list(state_checks or []),
    }
    if case_id:
        report["case_id"] = str(case_id)
    if failure_reason:
        report["outcome"]["failure_reason"] = str(failure_reason)
    if agent:
        report["agent"] = dict(agent)
    if interruptions:
        report["interruptions"] = list(interruptions)
    if state_summary:
        report["state_summary"] = dict(state_summary)
    if events:
        report["events"] = list(events)
    if metrics:
        report["metrics"] = dict(metrics)
    if artifacts:
        report["artifacts"] = dict(artifacts)
    if timestamps:
        report["timestamps"] = dict(timestamps)
    return report


def validate_state_report(report: Any) -> dict[str, Any]:
    """按 `a2p/1` 校验单条状态报告，返回错误与警告（不抛异常）。"""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(report, dict):
        return {"ok": False, "protocol": A2P_VERSION, "run_id": None,
                "errors": ["报告必须是 JSON 对象"], "warnings": []}

    run_id = report.get("run_id")
    if report.get("protocol") != A2P_VERSION:
        errors.append("protocol 必须等于 %r，收到 %r" % (A2P_VERSION, report.get("protocol")))
    if not isinstance(run_id, str) or not run_id.strip():
        errors.append("run_id 必须是非空字符串")
    if report.get("status") not in ALLOWED_STATUS:
        errors.append("status 必须是 %s 之一，收到 %r"
                      % (" / ".join(ALLOWED_STATUS), report.get("status")))

    outcome = report.get("outcome")
    if not isinstance(outcome, dict):
        errors.append("outcome 必须是对象")
    else:
        if not isinstance(outcome.get("passed"), bool):
            errors.append("outcome.passed 必须是布尔值")
        fr = outcome.get("failure_reason")
        if fr is not None and not isinstance(fr, str):
            errors.append("outcome.failure_reason 必须是字符串或 null")

    lifecycle = report.get("lifecycle")
    interrupted = recovered = None
    if not isinstance(lifecycle, dict):
        errors.append("lifecycle 必须是对象")
    else:
        steps = lifecycle.get("steps")
        if not _is_nonneg_num(steps):
            errors.append("lifecycle.steps 必须是非负数值")
        if not isinstance(lifecycle.get("interrupted"), bool):
            errors.append("lifecycle.interrupted 必须是布尔值")
        else:
            interrupted = lifecycle["interrupted"]
        rec = lifecycle.get("recovered")
        if rec is not None and not isinstance(rec, bool):
            errors.append("lifecycle.recovered 必须是布尔值或 null")
        elif isinstance(rec, bool):
            recovered = rec
        attempts = lifecycle.get("recovery_attempts")
        if attempts is not None and not _is_nonneg_num(attempts):
            errors.append("lifecycle.recovery_attempts 必须是非负数值或 null")
        if not isinstance(lifecycle.get("step_budget_exceeded"), bool):
            errors.append("lifecycle.step_budget_exceeded 必须是布尔值")
        if interrupted is True and rec is None:
            warnings.append("lifecycle.interrupted=true 但 recovered=null，将按未恢复计")
        if interrupted is False and rec is True:
            warnings.append("lifecycle.interrupted=false 但 recovered=true，语义不一致")
        if report.get("status") == "stalled" and lifecycle.get("step_budget_exceeded") is False:
            warnings.append("status=stalled 但 step_budget_exceeded=false，建议核对")
        if report.get("status") == "completed" and outcome and outcome.get("passed") is False:
            warnings.append("status=completed 但 outcome.passed=false，请确认是否应为 failed")

    checks = report.get("state_checks")
    if not isinstance(checks, list):
        errors.append("state_checks 必须是数组（无检查时写 []）")
    else:
        if not checks:
            warnings.append("state_checks=[]：无法判断跨轮状态保持率")
        for i, item in enumerate(checks):
            if not isinstance(item, dict):
                errors.append("state_checks[%d] 必须是对象" % i)
                continue
            if not isinstance(item.get("name"), str) or not item.get("name").strip():
                errors.append("state_checks[%d].name 必须是非空字符串" % i)
            if not isinstance(item.get("passed"), bool):
                errors.append("state_checks[%d].passed 必须是布尔值" % i)

    events = report.get("events")
    if events is not None:
        if not isinstance(events, list):
            errors.append("events 必须是数组")
        else:
            last_seq = 0
            for i, ev in enumerate(events):
                if not isinstance(ev, dict):
                    errors.append("events[%d] 必须是对象" % i)
                    continue
                if not isinstance(ev.get("type"), str) or not ev.get("type").strip():
                    errors.append("events[%d].type 必须是非空字符串" % i)
                seq = ev.get("seq")
                if seq is not None:
                    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
                        errors.append("events[%d].seq 必须是 >=1 的整数" % i)
                    elif seq <= last_seq:
                        warnings.append("events[%d].seq=%s 未严格递增" % (i, seq))
                    else:
                        last_seq = seq

    return {
        "ok": not errors,
        "protocol": A2P_VERSION,
        "run_id": run_id if isinstance(run_id, str) else None,
        "errors": errors,
        "warnings": warnings,
    }


def validate_reports(reports: list[Any]) -> dict[str, Any]:
    """批量校验报告，返回汇总结果。"""
    rows = [validate_state_report(r) for r in reports]
    errors = []
    warnings = []
    for i, row in enumerate(rows):
        rid = row.get("run_id") or "reports[%d]" % i
        errors.extend("%s: %s" % (rid, e) for e in row["errors"])
        warnings.extend("%s: %s" % (rid, w) for w in row["warnings"])
    return {
        "ok": not errors,
        "protocol": A2P_VERSION,
        "total": len(reports),
        "valid": sum(1 for row in rows if row["ok"]),
        "errors": errors,
        "warnings": warnings,
        "reports": rows,
    }


def to_horizon_case(report: dict[str, Any], index: int = 0) -> dict[str, Any]:
    """把一条合法 A2P 报告转成 `alang.horizon` 的基础 case。"""
    check = validate_state_report(report)
    if not check["ok"]:
        raise ValueError("A2P 状态报告不合规：" + "；".join(check["errors"]))
    lifecycle = report["lifecycle"]
    outcome = report["outcome"]
    checks = []
    for i, item in enumerate(report.get("state_checks") or []):
        checks.append({
            "name": str(item.get("name") or "check-%d" % (i + 1)),
            "passed": bool(item.get("passed")),
        })
    attempts = lifecycle.get("recovery_attempts")
    if attempts is None and isinstance(report.get("events"), list):
        derived = sum(1 for ev in report["events"]
                      if isinstance(ev, dict)
                      and ev.get("type") in ("recovery.attempt", "run.resumed"))
        if derived:
            attempts = derived
    case: dict[str, Any] = {
        "id": str(report.get("case_id") or report["run_id"]),
        "passed": bool(outcome["passed"]),
        "interrupted": bool(lifecycle["interrupted"]),
        "recovered": lifecycle.get("recovered"),
        "recovery_attempts": attempts,
        "steps": lifecycle.get("steps"),
        "step_budget_exceeded": bool(lifecycle.get("step_budget_exceeded"))
                                or report.get("status") == "stalled",
        "state_checks": checks,
    }
    reason = outcome.get("failure_reason")
    if reason:
        case["failure_reason"] = str(reason)
    return case


def report_to_horizon_input(report: dict[str, Any]) -> dict[str, Any]:
    """单条 A2P 报告 → horizon 输入容器。"""
    return {"protocol": A2P_VERSION, "cases": [to_horizon_case(report)]}


def reports_to_horizon_input(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """多条 A2P 报告 → horizon 输入容器（保留 protocol 作为来源标记）。"""
    return {"protocol": A2P_VERSION,
            "cases": [to_horizon_case(r, i) for i, r in enumerate(reports)]}


def _normalize_container(data: Any) -> list[dict[str, Any]] | None:
    """识别 A2P 容器并返回报告列表；不是 A2P 输入则返回 None。"""
    if isinstance(data, dict):
        # 单条报告
        if data.get("protocol") == A2P_VERSION and "run_id" in data:
            return [data]
        # 容器：{"protocol":"a2p/1","reports":[...]} / {"reports":[...]}
        for key in ("reports", "runs", "states"):
            items = data.get(key)
            if isinstance(items, list) and items and all(isinstance(x, dict) for x in items):
                env_protocol = data.get("protocol")
                has_a2p = env_protocol == A2P_VERSION or any(
                    x.get("protocol") == A2P_VERSION for x in items)
                if has_a2p:
                    out = []
                    for item in items:
                        if env_protocol == A2P_VERSION and "protocol" not in item:
                            item = dict(item)
                            item["protocol"] = A2P_VERSION
                        out.append(item)
                    return out
        return None
    if isinstance(data, list) and data and all(isinstance(x, dict) for x in data):
        if any(x.get("protocol") == A2P_VERSION for x in data):
            return list(data)
    return None


def _parse_text(text: str) -> Any:
    """解析 JSON 或 JSONL 文本；既不是 A2P 也解析不了时抛 ValueError。"""
    stripped = text.strip()
    if not stripped:
        raise ValueError("A2P 输入为空")
    try:
        return json.loads(stripped)
    except json.JSONDecodeError as json_exc:
        lines = [ln for ln in stripped.splitlines() if ln.strip()]
        if len(lines) <= 1:
            raise ValueError("不是合法 JSON：%s" % json_exc) from json_exc
        items: list[Any] = []
        for idx, line in enumerate(lines, 1):
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError("第 %d 行不是合法 JSON：%s" % (idx, exc)) from exc
        return items


def _read_source(source: Any) -> Any:
    if isinstance(source, (str, Path)):
        p = Path(source)
        if p.exists() and p.is_file():
            return _parse_text(p.read_text(encoding="utf-8"))
        if isinstance(source, str) and source.lstrip().startswith(("{", "[")):
            return _parse_text(source)
        raise ValueError("找不到 A2P 输入文件：%s" % source)
    return source


def load_reports(source: Any, *, validate: bool = True,
                 strict: bool = True) -> list[dict[str, Any]]:
    """从 JSON 文件 / JSONL 文件 / 对象加载 A2P 报告。"""
    data = _read_source(source)
    reports = _normalize_container(data)
    if reports is None:
        raise ValueError("不是 A2P 输入：顶层应为 protocol='a2p/1' 的对象、"
                         "{'reports': [...]} 容器，或 JSONL 报告数组")
    if validate:
        rep = validate_reports(reports)
        if strict and not rep["ok"]:
            raise ValueError("A2P 状态报告不合规：" + "；".join(rep["errors"]))
    return reports


def try_cases_from_obj(obj: Any) -> list[dict[str, Any]] | None:
    """若 obj 是 A2P 输入，校验并转成 horizon 原始 cases；否则返回 None。"""
    reports = _normalize_container(obj)
    if reports is None:
        return None
    rep = validate_reports(reports)
    if not rep["ok"]:
        raise ValueError("A2P 状态报告不合规：" + "；".join(rep["errors"]))
    return [to_horizon_case(r, i) for i, r in enumerate(reports)]


def try_cases_from_text(text: str) -> list[dict[str, Any]] | None:
    """若文本是 A2P JSON/JSONL，返回 horizon cases；否则返回 None。"""
    try:
        data = _parse_text(text)
    except ValueError:
        return None
    return try_cases_from_obj(data)


def a2p_demo() -> dict[str, Any]:
    """一条合规范例（合成，用于 `alang a2p demo` 与文档演示）。"""
    return build_state_report(
        "run-2026-12-22-001",
        case_id="L1",
        agent={"name": "demo-long-agent", "version": "0.1.0"},
        status="recovered",
        passed=True,
        steps=14,
        interrupted=True,
        recovered=True,
        recovery_attempts=2,
        step_budget_exceeded=False,
        state_checks=[
            {"name": "用户目标", "passed": True, "observed": "完成预订", "expected": "完成预订"},
            {"name": "已选商品", "passed": True, "observed": "A-1002", "expected": "A-1002"},
        ],
        interruptions=[{"at_step": 6, "reason": "process_restart", "resumed": True}],
        state_summary={"goal": "完成预订", "completed_actions": ["查询订单"],
                       "pending": ["确认支付"]},
        events=[
            {"seq": 1, "type": "run.started", "at": "2026-12-22T10:00:00+08:00"},
            {"seq": 2, "type": "run.interrupted", "at": "2026-12-22T10:00:08+08:00",
             "data": {"reason": "process_restart", "at_step": 6}},
            {"seq": 3, "type": "recovery.attempt", "at": "2026-12-22T10:00:12+08:00",
             "data": {"attempt": 1, "ok": False}},
            {"seq": 4, "type": "recovery.attempt", "at": "2026-12-22T10:00:20+08:00",
             "data": {"attempt": 2, "ok": True}},
            {"seq": 5, "type": "run.resumed", "at": "2026-12-22T10:00:20+08:00"},
            {"seq": 6, "type": "state.check", "at": "2026-12-22T10:00:26+08:00",
             "data": {"name": "用户目标", "passed": True}},
            {"seq": 7, "type": "run.completed", "at": "2026-12-22T10:00:30+08:00"},
        ],
        metrics={"input_tokens": 1200, "output_tokens": 240, "cost_cny": 0.00144,
                 "latency_ms": 30000},
        artifacts={"final_answer": "已完成预订", "trace_ref": "local://trace/001"},
    )
_UNSET = object()


class A2PRecorder:
    """可选的运行状态记录器：边跑边记录，最后 ``finish()`` 产出合法 A2P 报告。

    只是参考 SDK 糖衣；核心协议仍是 JSON 本身，第三方可完全不用它。
    典型用法::

        rec = A2PRecorder("run-1", case_id="L1", agent={"name": "my-agent"},
                          step_budget=20).start()
        rec.step()
        rec.interrupt("process_restart")
        rec.recovery_attempt(ok=False)
        rec.recovery_attempt(ok=True)
        rec.resume()
        rec.state_check("已选商品", True, observed="A-1002", expected="A-1002")
        report = rec.finish(passed=True)
    """

    def __init__(self, run_id: str, *, case_id: str | None = None,
                 agent: dict[str, str] | None = None,
                 step_budget: float | None = None) -> None:
        self.step_budget = step_budget
        self._report = build_state_report(
            run_id, case_id=case_id, agent=agent, status="running",
            passed=False, steps=0, interrupted=False, recovered=None,
            recovery_attempts=None, step_budget_exceeded=False,
            state_checks=[],
        )
        self._report["events"] = []

    def _event(self, type_: str, data: dict[str, Any] | None = None) -> None:
        ev: dict[str, Any] = {"seq": len(self._report["events"]) + 1, "type": type_}
        if data:
            ev["data"] = data
        self._report["events"].append(ev)

    def start(self) -> "A2PRecorder":
        self._event("run.started")
        return self

    def step(self, n: float = 1) -> "A2PRecorder":
        lc = self._report["lifecycle"]
        lc["steps"] += n
        if self.step_budget is not None and lc["steps"] >= self.step_budget:
            lc["step_budget_exceeded"] = True
        return self

    def interrupt(self, reason: str = "unknown", *, at_step: float | None = None) -> "A2PRecorder":
        lc = self._report["lifecycle"]
        lc["interrupted"] = True
        lc["recovered"] = False
        self._report.setdefault("interruptions", []).append({
            "at_step": lc["steps"] if at_step is None else at_step,
            "reason": reason, "resumed": False,
        })
        data: dict[str, Any] = {"reason": reason}
        if at_step is not None:
            data["at_step"] = at_step
        self._event("run.interrupted", data)
        return self

    def recovery_attempt(self, *, ok: bool = False) -> int:
        lc = self._report["lifecycle"]
        lc["recovery_attempts"] = (lc.get("recovery_attempts") or 0) + 1
        self._event("recovery.attempt", {"attempt": lc["recovery_attempts"], "ok": bool(ok)})
        return int(lc["recovery_attempts"])

    def resume(self) -> "A2PRecorder":
        lc = self._report["lifecycle"]
        lc["recovered"] = True
        self._report["status"] = "recovered"
        for item in self._report.get("interruptions", []):
            item["resumed"] = True
        self._event("run.resumed")
        return self

    def state_check(self, name: str, passed: bool, *,
                    observed: Any = _UNSET, expected: Any = _UNSET) -> "A2PRecorder":
        item: dict[str, Any] = {"name": name, "passed": bool(passed)}
        if observed is not _UNSET:
            item["observed"] = observed
        if expected is not _UNSET:
            item["expected"] = expected
        self._report["state_checks"].append(item)
        self._event("state.check", {"name": name, "passed": bool(passed)})
        return self

    def finish(self, *, passed: bool, status: str | None = None,
               failure_reason: str | None = None) -> dict[str, Any]:
        """收尾并返回报告；未显式给 status 时按生命周期推断。"""
        lc = self._report["lifecycle"]
        if status is None:
            if lc["step_budget_exceeded"]:
                status = "stalled"
            elif passed:
                status = "recovered" if (lc["interrupted"] and lc["recovered"]) else "completed"
            else:
                status = "failed"
        if status not in ALLOWED_STATUS:
            raise ValueError("status 不合法：%r" % (status,))
        self._report["status"] = status
        self._report["outcome"] = {"passed": bool(passed)}
        if failure_reason:
            self._report["outcome"]["failure_reason"] = str(failure_reason)
        ev_type = {"stalled": "run.stalled", "failed": "run.failed"}.get(status, "run.completed")
        self._event(ev_type)
        return self.report

    @property
    def report(self) -> dict[str, Any]:
        return self._report

    def to_json(self, **kwargs: Any) -> str:
        kwargs.setdefault("ensure_ascii", False)
        return json.dumps(self._report, **kwargs)
