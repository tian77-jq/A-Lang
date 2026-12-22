"""长程 Agent 可靠性评估（Long-Horizon / Persistent Agent）。

前沿模型的「持久模式 / 长程 agentic work」不能只靠 pass@k 衡量：
任务中断后能否从检查点恢复、跨轮状态是否保持、恢复要重试几次、是否卡在步数预算里，
这些才是长程 Agent 的真实失败模式。

输入是一份长程运行结果（JSON 文件 / list[dict] / {"cases": [...]}）：::

    {
      "cases": [
        {
          "id": "L1",
          "passed": true,
          "interrupted": true,
          "recovered": true,
          "recovery_attempts": 2,
          "steps": 14,
          "step_budget_exceeded": false,
          "state_checks": [
            {"name": "用户预算", "passed": true},
            {"name": "已选商品", "passed": true}
          ]
        }
      ]
    }

字段都可缺省：未记录中断样本时恢复率返回 ``None``（不猜），未记录状态检查时
状态保持率返回 ``None``；Markdown 报告会明确写出证据不足。
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

HORIZON_SCHEMA = "alang-horizon/1.0"


def _bool(v: Any, default: bool = False) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "y", "ok", "passed", "pass"):
        return True
    if s in ("0", "false", "no", "n", "", "none", "null", "fail", "failed"):
        return False
    return default


def _rate(x: float | None) -> str:
    return "—" if x is None else "%.1f%%" % (x * 100)


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


@dataclass(frozen=True)
class HorizonRequirement:
    """长程可靠性门禁；未提供证据的指标不会被当作通过。"""

    min_pass_rate: float = 0.90
    min_interrupt_recovery_rate: float | None = 0.80
    min_state_retention_rate: float | None = 0.90
    max_avg_recovery_attempts: float | None = 3.0
    max_stalled_rate: float = 0.05

    def __post_init__(self) -> None:
        for name in ("min_pass_rate", "min_interrupt_recovery_rate", "min_state_retention_rate",
                     "max_stalled_rate"):
            v = getattr(self, name)
            if v is not None and not (0.0 <= float(v) <= 1.0):
                raise ValueError("%s 必须在 [0, 1] 内，收到 %r" % (name, v))
        for name in ("max_avg_recovery_attempts",):
            v = getattr(self, name)
            if v is not None and float(v) < 0:
                raise ValueError("%s 不能为负" % name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_pass_rate": self.min_pass_rate,
            "min_interrupt_recovery_rate": self.min_interrupt_recovery_rate,
            "min_state_retention_rate": self.min_state_retention_rate,
            "max_avg_recovery_attempts": self.max_avg_recovery_attempts,
            "max_stalled_rate": self.max_stalled_rate,
        }

    def describe(self) -> str:
        parts = ["完成率 ≥ %s" % _rate(self.min_pass_rate)]
        if self.min_interrupt_recovery_rate is not None:
            parts.append("中断恢复率 ≥ %s" % _rate(self.min_interrupt_recovery_rate))
        if self.min_state_retention_rate is not None:
            parts.append("状态保持率 ≥ %s" % _rate(self.min_state_retention_rate))
        if self.max_avg_recovery_attempts is not None:
            parts.append("平均恢复尝试 ≤ %g 次" % self.max_avg_recovery_attempts)
        parts.append("卡死率 ≤ %s" % _rate(self.max_stalled_rate))
        return "；".join(parts)


@dataclass
class HorizonReport:
    metrics: dict[str, Any]
    requirement: HorizonRequirement
    cases: list[dict[str, Any]] = field(default_factory=list)
    unmet: list[str] = field(default_factory=list)
    eligible: bool = False
    score: float | None = None
    status: str = "insufficient_evidence"
    diagnosis: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": HORIZON_SCHEMA,
            "summary": {
                "status": self.status,
                "eligible": self.eligible,
                "score": self.score,
                "unmet": list(self.unmet),
            },
            "metrics": dict(self.metrics),
            "requirement": self.requirement.to_dict(),
            "diagnosis": list(self.diagnosis),
            "failed_cases": [dict(c) for c in self.cases if not c.get("passed")],
            "cases": [dict(c) for c in self.cases],
        }

    def to_markdown(self) -> str:
        m = self.metrics
        L = ["# 长程 Agent 可靠性体检", ""]
        verdict = {"ready": "通过", "blocked": "未通过", "insufficient_evidence": "证据不足"}.get(
            self.status, self.status)
        score_txt = "—" if self.score is None else "%.1f/100" % self.score
        L.append("**结论：%s**（长程可靠性分 %s；%d 条长程样本）" % (verdict, score_txt, m["total"]))
        if self.unmet:
            L.append("")
            L.append("**未满足门禁：** " + "；".join(self.unmet))
        L.append("")
        L.append("**门禁：** " + self.requirement.describe())
        L.append("")
        L.append("| 指标 | 结果 | 证据 |")
        L.append("|---|---|---|")
        L.append("| 任务完成率 | %s | %d/%d 条通过 |" % (
            _rate(m["pass_rate"]), m["passed"], m["total"]))
        L.append("| 中断后恢复率 | %s | %d/%d 条中断样本恢复 |" % (
            _rate(m["interrupt_recovery_rate"]), m["recovered"], m["interrupted"]))
        L.append("| 跨轮状态保持率 | %s | %d/%d 项状态检查通过 |" % (
            _rate(m["state_retention_rate"]), m["state_checks_passed"], m["state_checks_total"]))
        L.append("| 平均恢复尝试次数 | %s | %s 条中断样本有尝试次数 |" % (
            "—" if m["avg_recovery_attempts"] is None else "%.2f" % m["avg_recovery_attempts"],
            m["recovery_attempt_samples"]))
        L.append("| 卡死率（步数预算耗尽） | %s | %d/%d 条卡死 |" % (
            _rate(m["stalled_rate"]), m["stalled"], m["total"]))
        L.append("")
        L.append("**评分口径：** 完成率 40% + 中断恢复 30% + 状态保持 20% + 非卡死 10%；"
                 "未提供证据的维度不参与评分，也不猜分。")
        if self.diagnosis:
            L.append("")
            L.append("**诊断：**")
            for d in self.diagnosis:
                L.append("- " + d)
        failed = [c for c in self.cases if not c.get("passed")]
        if failed:
            L.append("")
            L.append("**失败样本：**")
            for c in failed[:10]:
                L.append("- `%s`：%s" % (c.get("id", "?"), c.get("failure_reason", "未通过")))
        L.append("")
        return "\n".join(L)


def _normalize_case(raw: dict[str, Any], index: int) -> dict[str, Any]:
    state_checks = raw.get("state_checks")
    checks_total = 0
    checks_passed = 0
    if isinstance(state_checks, list):
        for item in state_checks:
            if isinstance(item, dict):
                checks_total += 1
                if _bool(item.get("passed", item.get("ok"))):
                    checks_passed += 1
            elif isinstance(item, bool):
                checks_total += 1
                if item:
                    checks_passed += 1
    if not checks_total:
        total_direct = _num(raw.get("state_checks_total"))
        passed_direct = _num(raw.get("state_checks_passed"))
        if total_direct is not None and total_direct >= 0:
            checks_total = int(total_direct)
            checks_passed = max(0, min(checks_total, int(passed_direct or 0)))
    interrupted = _bool(raw.get("interrupted"))
    recovered = raw.get("recovered")
    if recovered is None:
        recovered = raw.get("recovery_succeeded")
    attempts = _num(raw.get("recovery_attempts"))
    if attempts is not None and attempts < 0:
        attempts = None
    stalled = any(_bool(raw.get(k)) for k in
                  ("step_budget_exceeded", "stalled", "budget_exceeded"))
    passed = _bool(raw.get("passed", raw.get("ok", False)))
    case = {
        "id": str(raw.get("id") or "case-%d" % (index + 1)),
        "passed": passed,
        "interrupted": interrupted,
        "recovered": (_bool(recovered) if recovered is not None else None),
        "recovery_attempts": attempts,
        "state_checks_total": checks_total,
        "state_checks_passed": checks_passed,
        "stalled": stalled,
        "steps": _num(raw.get("steps")),
    }
    if not passed:
        if raw.get("failure_reason"):
            case["failure_reason"] = str(raw["failure_reason"])
        elif stalled:
            case["failure_reason"] = "步数预算耗尽（stalled）"
        elif interrupted and not _bool(recovered):
            case["failure_reason"] = "中断后未能恢复"
        elif checks_total and checks_passed < checks_total:
            case["failure_reason"] = "跨轮状态未保持（%d/%d）" % (checks_passed, checks_total)
        else:
            case["failure_reason"] = "任务未完成"
    return case


def _load_cases(cases: Any) -> list[dict[str, Any]]:
    # 自动识别 A2P（a2p/1）状态报告：单条 / reports 容器 / JSONL，
    # 让外部 runner「写标准状态 JSON」即可直接评估，不要求先手工改写成 horizon 格式。
    from . import a2p

    if isinstance(cases, (str, Path)):
        text = Path(cases).read_text(encoding="utf-8")
        converted = a2p.try_cases_from_text(text)
        data = converted if converted is not None else json.loads(text)
    else:
        converted = a2p.try_cases_from_obj(cases)
        data = converted if converted is not None else cases
    if isinstance(data, dict):
        if isinstance(data.get("cases"), list):
            data = data["cases"]
        elif isinstance(data.get("runs"), list):
            data = data["runs"]
        elif isinstance(data.get("results"), list):
            data = data["results"]
        else:
            data = [data]
    if not isinstance(data, (list, tuple)):
        raise TypeError("horizon 输入需为 cases JSON 文件、list[dict] 或 {'cases': [...]}")
    out: list[dict[str, Any]] = []
    for i, raw in enumerate(data):
        if not isinstance(raw, dict):
            raise ValueError("第 %d 条长程样本不是对象" % (i + 1))
        out.append(_normalize_case(raw, i))
    return out


def evaluate_horizon(cases: Any, requirement: HorizonRequirement | dict[str, Any] | None = None
                     ) -> HorizonReport:
    """评估长程任务结果，返回可用作 CI 门禁的 HorizonReport。"""
    req = requirement if isinstance(requirement, HorizonRequirement) else HorizonRequirement(
        **(requirement or {}))
    items = _load_cases(cases)
    total = len(items)
    passed = sum(1 for c in items if c["passed"])
    interrupted = [c for c in items if c["interrupted"]]
    recovered = sum(1 for c in interrupted if c["recovered"] is True)
    attempts = [c["recovery_attempts"] for c in interrupted
                if c["recovery_attempts"] is not None]
    checks_total = sum(c["state_checks_total"] for c in items)
    checks_passed = sum(c["state_checks_passed"] for c in items)
    stalled = sum(1 for c in items if c["stalled"])
    pass_rate = round(passed / total, 4) if total else 0.0
    rec_rate = round(recovered / len(interrupted), 4) if interrupted else None
    state_rate = round(checks_passed / checks_total, 4) if checks_total else None
    avg_attempts = round(sum(attempts) / len(attempts), 2) if attempts else None
    stalled_rate = round(stalled / total, 4) if total else 0.0
    metrics: dict[str, Any] = {
        "total": total,
        "passed": passed,
        "pass_rate": pass_rate,
        "interrupted": len(interrupted),
        "recovered": recovered,
        "interrupt_recovery_rate": rec_rate,
        "state_checks_total": checks_total,
        "state_checks_passed": checks_passed,
        "state_retention_rate": state_rate,
        "avg_recovery_attempts": avg_attempts,
        "max_recovery_attempts": (max(attempts) if attempts else None),
        "recovery_attempt_samples": len(attempts),
        "stalled": stalled,
        "stalled_rate": stalled_rate,
    }

    # 综合分：只对已有证据的维度加权，不把缺失当满分
    dims: list[tuple[float, float]] = [(40.0, pass_rate)]
    if rec_rate is not None:
        dims.append((30.0, rec_rate))
    if state_rate is not None:
        dims.append((20.0, state_rate))
    dims.append((10.0, 1.0 - stalled_rate))
    wsum = sum(w for w, _ in dims)
    score = round(100.0 * sum(w * v for w, v in dims) / wsum, 1) if wsum and total else None

    unmet: list[str] = []
    diagnosis: list[str] = []
    if total == 0:
        unmet.append("缺少长程样本，无法评估")
    if pass_rate < req.min_pass_rate:
        unmet.append("完成率 %s < %s" % (_rate(pass_rate), _rate(req.min_pass_rate)))
    if req.min_interrupt_recovery_rate is not None:
        if rec_rate is None:
            unmet.append("未记录中断样本，无法判断中断后恢复率")
        elif rec_rate < req.min_interrupt_recovery_rate:
            unmet.append("中断后恢复率 %s < %s" % (
                _rate(rec_rate), _rate(req.min_interrupt_recovery_rate)))
    if req.min_state_retention_rate is not None:
        if state_rate is None:
            unmet.append("未记录跨轮状态检查，无法判断状态保持率")
        elif state_rate < req.min_state_retention_rate:
            unmet.append("跨轮状态保持率 %s < %s" % (
                _rate(state_rate), _rate(req.min_state_retention_rate)))
    if req.max_avg_recovery_attempts is not None:
        if avg_attempts is None:
            unmet.append("未记录恢复尝试次数，无法判断恢复代价")
        elif avg_attempts > req.max_avg_recovery_attempts:
            unmet.append("平均恢复尝试 %.2f 次 > %g 次" % (
                avg_attempts, req.max_avg_recovery_attempts))
    if stalled_rate > req.max_stalled_rate:
        unmet.append("卡死率 %s > %s" % (_rate(stalled_rate), _rate(req.max_stalled_rate)))

    eligible = not unmet
    if not total or (rec_rate is None and req.min_interrupt_recovery_rate is not None) \
            or (state_rate is None and req.min_state_retention_rate is not None):
        status = "insufficient_evidence" if not eligible else "ready"
    else:
        status = "ready" if eligible else "blocked"

    if rec_rate is not None and rec_rate < 0.8:
        diagnosis.append("中断后恢复率偏低：优先做检查点持久化与幂等重放，别只加重试次数。")
    if state_rate is not None and state_rate < 0.9:
        diagnosis.append("跨轮状态有丢失：把用户目标、已执行动作、待确认项显式写入状态并每轮校验。")
    if req.max_avg_recovery_attempts is not None and avg_attempts is not None \
            and avg_attempts > req.max_avg_recovery_attempts:
        diagnosis.append("恢复尝试次数偏多：失败后应先定位断点，不要整条链路从头重跑。")
    if stalled_rate > req.max_stalled_rate:
        diagnosis.append("卡死率偏高：给循环检测、步数上限与人工接管出口，避免无限重试。")

    return HorizonReport(metrics=metrics, requirement=req, cases=items, unmet=unmet,
                         eligible=eligible, score=score, status=status, diagnosis=diagnosis)


def horizon_demo() -> dict[str, Any]:
    """内置演示数据（合成，用于快速看输出格式，不冒充真实跑分）。"""
    return {
        "cases": [
            {"id": "L1", "passed": True, "interrupted": True, "recovered": True,
             "recovery_attempts": 1, "steps": 8, "state_checks": [
                 {"name": "用户目标", "passed": True}, {"name": "已完成步骤", "passed": True}]},
            {"id": "L2", "passed": True, "interrupted": True, "recovered": True,
             "recovery_attempts": 2, "steps": 12, "state_checks": [
                 {"name": "用户目标", "passed": True}, {"name": "已完成步骤", "passed": True}]},
            {"id": "L3", "passed": False, "interrupted": True, "recovered": False,
             "recovery_attempts": 4, "steps": 20, "step_budget_exceeded": True,
             "state_checks": [{"name": "用户目标", "passed": False},
                              {"name": "已完成步骤", "passed": True}]},
            {"id": "L4", "passed": True, "interrupted": False, "steps": 6,
             "state_checks": [{"name": "用户目标", "passed": True}]},
        ]
    }