"""够用线（Model Fit）—— 对「中上等模型」做够用且省钱的实测选型。

传统模型榜回答的是「谁最聪明」。真实产品更常问的是：

    我的题集里，哪个配置先过质量线，同时每次成功最便宜、重复运行也不掉链子？

这条线有三个关键词：

1. **配置而不是裸模型**：同一个模型 + 提示词 + 工具 + 技能包/脚手架，作为一个被测配置。
2. **成功成本而不是单价**：`cost_per_success = 总成本 / 通过次数`。单价便宜但老失败，
   成功成本反而更贵；只算 token 单价会选错。
3. **全次通过而不是只看一次**：同一题重复 ``repeat`` 次，只有每次都通过才算稳；
   ``pass_all_rate`` 就是经验版 pass^k，能看见单次高分背后的抖动。

用法::

    from alang import FitRequirement, fit_models, fit_demo

    report = fit_models(
        {"小模型+技能包": cheap_agent, "中模型": mid_agent, "旗舰": big_agent},
        suite=my_suite,                 # 或 questions=[(问题, 断言), ...]
        repeat=3,                       # 建议 >=3；看 pass^k 至少 3 次
        requirement=FitRequirement(min_pass_rate=0.90, min_pass_all_rate=0.80,
                                   max_cost_per_success=0.02, max_p95_ms=8000),
    )
    print(report.to_markdown())
    report.recommended                 # 过线配置里「成功成本」最低的那个

`alang fit --demo` 用合成数据演示这条线，不冒充真实模型跑分。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from .agent import Answer, load
from .assertions import classify, unknown_names
from .compare import _build_qset
from .suite import _wilson_interval

FIT_SCHEMA = "alang-fit/1.0"
_TIER_ORDER = {"none": 0, "weak": 1, "medium": 2, "strong": 3}


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 2)


def _money(x: float | None, *, monthly: bool = False) -> str:
    if x is None:
        return "-"
    if monthly:
        return "%.2f" % x if abs(x) >= 1 else "%.4f" % x
    return "%.6f" % x if abs(x) < 0.01 else "%.4f" % x


def _rate(x: float | None) -> str:
    return "-" if x is None else "%.1f%%" % (x * 100)


def _ci_text(ci: dict[str, Any] | None) -> str:
    if not ci:
        return "-"
    return "%.1f–%.1f%%" % (float(ci.get("low", 0.0)) * 100, float(ci.get("high", 1.0)) * 100)


def _bad_cost(cost: float | None) -> float | None:
    """只接受有限、非负的成本；脏数据不算进完整成本。"""
    if cost is None:
        return None
    try:
        v = float(cost)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v >= 0 else None


@dataclass(frozen=True)
class FitRequirement:
    """够用线门禁：先过线，再比省钱。

    所有阈值都是硬门槛；未满足任意一项就不会进入推荐候选。
    ``max_monthly_cost`` 需要给 ``fit_models(..., volume=月请求量)``。
    """

    min_pass_rate: float = 0.90
    min_pass_all_rate: float | None = None
    max_error_rate: float = 0.05
    max_p95_ms: float | None = None
    max_cost_per_success: float | None = None
    max_monthly_cost: float | None = None
    min_assertion_tier: str = "medium"

    def __post_init__(self) -> None:
        for name in ("min_pass_rate", "max_error_rate"):
            v = getattr(self, name)
            if not (0.0 <= float(v) <= 1.0):
                raise ValueError("%s 必须在 [0, 1] 内，收到 %r" % (name, v))
        if self.min_pass_all_rate is not None and not (0.0 <= float(self.min_pass_all_rate) <= 1.0):
            raise ValueError("min_pass_all_rate 必须在 [0, 1] 内")
        for name in ("max_p95_ms", "max_cost_per_success", "max_monthly_cost"):
            v = getattr(self, name)
            if v is not None and float(v) < 0:
                raise ValueError("%s 不能为负" % name)
        if self.min_assertion_tier not in _TIER_ORDER:
            raise ValueError("min_assertion_tier 必须是 none/weak/medium/strong 之一")

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_pass_rate": self.min_pass_rate,
            "min_pass_all_rate": self.min_pass_all_rate,
            "max_error_rate": self.max_error_rate,
            "max_p95_ms": self.max_p95_ms,
            "max_cost_per_success": self.max_cost_per_success,
            "max_monthly_cost": self.max_monthly_cost,
            "min_assertion_tier": self.min_assertion_tier,
        }

    def describe(self) -> str:
        parts = ["通过率 ≥ %.1f%%" % (self.min_pass_rate * 100)]
        if self.min_pass_all_rate is not None:
            parts.append("全次通过率 ≥ %.1f%%" % (self.min_pass_all_rate * 100))
        parts.append("错误率 ≤ %.1f%%" % (self.max_error_rate * 100))
        if self.max_p95_ms is not None:
            parts.append("P95 ≤ %g ms" % self.max_p95_ms)
        if self.max_cost_per_success is not None:
            parts.append("单次成功成本 ≤ %s" % _money(self.max_cost_per_success))
        if self.max_monthly_cost is not None:
            parts.append("月成本 ≤ %s" % _money(self.max_monthly_cost, monthly=True))
        parts.append("断言档位 ≥ %s" % self.min_assertion_tier)
        return "；".join(parts)


@dataclass
class FitRow:
    """一个被测配置（模型 + 提示词 / 工具 / 技能包）的实测结果。"""

    name: str
    version: str = "0.0.0"
    total: int = 0
    passed: int = 0
    errors: int = 0
    n_questions: int = 0
    repeat: int = 1
    #: 逐题每次尝试是否通过；只用于计算 pass^k 与抖动，不进 to_dict 明细
    question_outcomes: list[list[bool]] = field(default_factory=list, repr=False)
    #: 逐题每次尝试的成本，路由预览会用
    question_costs: list[list[float | None]] = field(default_factory=list, repr=False)
    latencies_ms: list[float] = field(default_factory=list, repr=False)
    input_tokens: int = 0
    output_tokens: int = 0
    known_cost: float = 0.0
    priced_calls: int = 0
    eligible: bool = False
    unmet: list[str] = field(default_factory=list)
    #: 未全过的题（供「失败题定位」：id/tags/通过次数/类型/首个失败样本）
    failed_cases: list[dict[str, Any]] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        return round(self.passed / self.total, 4) if self.total else 0.0

    @property
    def error_rate(self) -> float:
        return round(self.errors / self.total, 4) if self.total else 0.0

    @property
    def pass_all_rate(self) -> float:
        """经验 pass^k：同一题连续 repeat 次全部通过才算稳。"""
        if not self.question_outcomes:
            return 0.0
        return round(sum(1 for xs in self.question_outcomes if xs and all(xs))
                     / len(self.question_outcomes), 4)

    @property
    def flaky_rate(self) -> float:
        """抖动率：同一题既有通过又有失败的题占比。"""
        if not self.question_outcomes:
            return 0.0
        return round(sum(1 for xs in self.question_outcomes if any(xs) and not all(xs))
                     / len(self.question_outcomes), 4)

    @property
    def pass_all_questions(self) -> int:
        return sum(1 for xs in self.question_outcomes if xs and all(xs))

    @property
    def pass_rate_ci(self) -> dict[str, Any]:
        """通过率的 95% Wilson 区间：样本小的时候，点估计不能单独当结论。"""
        return _wilson_interval(self.passed, self.total)

    @property
    def pass_all_rate_ci(self) -> dict[str, Any]:
        """全次通过率 pass^k 的 95% Wilson 区间（以题为样本）。"""
        return _wilson_interval(self.pass_all_questions, self.n_questions)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def total_cost(self) -> float | None:
        return round(self.known_cost, 7) if self.priced_calls else None

    @property
    def cost_complete(self) -> bool:
        return self.total > 0 and self.priced_calls == self.total

    @property
    def cost_per_success(self) -> float | None:
        """总成本 / 通过次数；失败调用也算成本。"""
        if self.cost_complete and self.passed > 0:
            return round(self.known_cost / self.passed, 7)
        return None

    @property
    def avg_cost_per_call(self) -> float | None:
        if self.cost_complete and self.total > 0:
            return round(self.known_cost / self.total, 7)
        return None

    def projected_monthly_cost(self, volume: int | float | None) -> float | None:
        if volume is None or self.avg_cost_per_call is None:
            return None
        return round(self.avg_cost_per_call * float(volume), 4)

    @property
    def mean_ms(self) -> float:
        return round(sum(self.latencies_ms) / len(self.latencies_ms), 2) if self.latencies_ms else 0.0

    @property
    def p95_ms(self) -> float:
        return _pct(self.latencies_ms, 0.95)

    def to_dict(self, volume: int | float | None = None) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "total": self.total,
            "passed": self.passed,
            "errors": self.errors,
            "n_questions": self.n_questions,
            "repeat": self.repeat,
            "pass_rate": self.pass_rate,
            "pass_rate_ci": self.pass_rate_ci,
            "pass_all_rate": self.pass_all_rate,
            "pass_all_rate_ci": self.pass_all_rate_ci,
            "flaky_rate": self.flaky_rate,
            "pass_all_questions": self.pass_all_questions,
            "error_rate": self.error_rate,
            "mean_ms": self.mean_ms,
            "p95_ms": self.p95_ms,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "total_cost": self.total_cost,
            "cost_per_success": self.cost_per_success,
            "avg_cost_per_call": self.avg_cost_per_call,
            "cost_complete": self.cost_complete,
            "priced_calls": self.priced_calls,
            "projected_monthly_cost": self.projected_monthly_cost(volume),
            "eligible": self.eligible,
            "unmet": list(self.unmet),
            "failed_cases": [dict(f) for f in self.failed_cases],
            # 逐题逐次证据：供 cascade 级联组合与独立复核使用（不依赖原始进程内对象）
            "question_outcomes": [list(xs) for xs in self.question_outcomes],
            "question_costs": [list(xs) for xs in self.question_costs],
        }


@dataclass
class FitReport:
    """够用线选型报告：结论先行、门槛透明、可复算。"""

    rows: list[FitRow]
    requirement: FitRequirement
    repeat: int
    n_questions: int
    volume: int | float | None = None
    recommended: str | None = None
    reference: str | None = None
    decision_basis: str = "no_fit"
    assertion_tier: str = "medium"
    quality_claimed: bool = False
    advice: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    routing_preview: dict[str, Any] | None = None
    #: 题目元信息（id/tags），与每行 question_outcomes 的题序一一对应；cascade 路由分组用
    cases: list[dict[str, Any]] = field(default_factory=list)

    def row(self, name: str) -> FitRow | None:
        for r in self.rows:
            if r.name == name:
                return r
        return None

    @property
    def recommended_row(self) -> FitRow | None:
        return self.row(self.recommended) if self.recommended else None

    @property
    def reference_row(self) -> FitRow | None:
        return self.row(self.reference) if self.reference else None

    @property
    def savings_pct(self) -> float | None:
        rec, ref = self.recommended_row, self.reference_row
        if rec is None or ref is None or rec is ref:
            return 0.0 if rec is not None and rec is ref else None
        if rec.cost_per_success is None or ref.cost_per_success is None or ref.cost_per_success <= 0:
            return None
        return round((ref.cost_per_success - rec.cost_per_success) / ref.cost_per_success, 4)

    @property
    def quality_delta_pp(self) -> float | None:
        rec, ref = self.recommended_row, self.reference_row
        if rec is None or ref is None:
            return None
        return round((rec.pass_rate - ref.pass_rate) * 100, 2)

    @property
    def monthly_savings(self) -> float | None:
        rec, ref = self.recommended_row, self.reference_row
        if self.volume is None or rec is None or ref is None:
            return None
        if rec.avg_cost_per_call is None or ref.avg_cost_per_call is None:
            return None
        return round((ref.avg_cost_per_call - rec.avg_cost_per_call) * float(self.volume), 4)

    def _summary_line(self) -> str:
        rec = self.recommended_row
        ref = self.reference_row
        if rec is None:
            return ("**结论：没有配置同时过线。** 不要直接上线；先看最接近的配置差在哪，"
                    "补断言/技能/校验或调整需求后再测。")
        base = ("**结论：推荐「%s」** —— 通过率 %s，全次通过率 %s，单次成功成本 %s。"
                % (rec.name, _rate(rec.pass_rate), _rate(rec.pass_all_rate),
                   ("¥" + _money(rec.cost_per_success)) if rec.cost_per_success is not None
                   else "未知（缺完整成本）"))
        if ref is not None and ref is not rec:
            if self.savings_pct is not None:
                delta = self.quality_delta_pp or 0.0
                base += (" 较参考「%s」成功成本省 %.1f%%，通过率差 %+.1fpp。"
                         % (ref.name, self.savings_pct * 100, delta))
                if self.volume is not None:
                    rm, fm = rec.projected_monthly_cost(self.volume), ref.projected_monthly_cost(self.volume)
                    if rm is not None and fm is not None:
                        base += (" 按月 %g 次估算：月成本 ¥%s，较参考省 ¥%s。"
                                 % (self.volume, _money(rm, monthly=True),
                                    _money(fm - rm, monthly=True)))
            else:
                base += " 参考配置：「%s」。成本数据不完整，当前只按质量/延迟推荐。" % ref.name
        elif ref is not None and ref is rec:
            base += " 它本身就是参考配置：更便宜的候选没有过线。"
        return base

    def to_dict(self) -> dict[str, Any]:
        rec, ref = self.recommended_row, self.reference_row
        return {
            "schema": FIT_SCHEMA,
            "summary": {
                "recommended": self.recommended,
                "reference": self.reference,
                "decision_basis": self.decision_basis,
                "savings_pct": self.savings_pct,
                "quality_delta_pp": self.quality_delta_pp,
                "monthly_savings": self.monthly_savings,
                "recommended_monthly_cost": (rec.projected_monthly_cost(self.volume)
                                             if rec is not None else None),
                "reference_monthly_cost": (ref.projected_monthly_cost(self.volume)
                                           if ref is not None else None),
            },
            "evaluation": {
                "n_questions": self.n_questions,
                "repeat": self.repeat,
                "volume": self.volume,
                "assertion_tier": self.assertion_tier,
                "quality_claimed": self.quality_claimed,
                "requirement": self.requirement.to_dict(),
            },
            "rows": [r.to_dict(self.volume) for r in self.rows],
            "cases": [dict(c) for c in self.cases],
            "routing_preview": self.routing_preview,
            "advice": list(self.advice),
            "warnings": list(self.warnings),
        }

    def to_markdown(self) -> str:
        L = ["# 够用线选型报告 · %d 个配置 × %d 题 × %d 次"
             % (len(self.rows), self.n_questions, self.repeat), ""]
        L.append(self._summary_line())
        L.append("")
        L.append("**门禁：** " + self.requirement.describe())
        L.append("")
        L.append("**断言档位：** `%s`（质量宣称：%s）"
                 % (self.assertion_tier, "是" if self.quality_claimed else "否，按内容/证据口径解读"))
        L.append("")
        head = ("| 配置 | 通过率 [95%CI] | 全次通过率(pass^k) | 抖动率 | 错误率 | P95(ms) | "
                "单次成功成本(¥) | 月成本(¥) | 过线 | 未满足 |")
        L += [head, "|---|---|---|---|---|---|---|---|---|---|"]
        for r in self.rows:
            L.append("| %s | %s [%s] | %s | %s | %s | %.1f | %s | %s | %s | %s |" % (
                r.name, _rate(r.pass_rate), _ci_text(r.pass_rate_ci),
                _rate(r.pass_all_rate), _rate(r.flaky_rate),
                _rate(r.error_rate), r.p95_ms, _money(r.cost_per_success),
                _money(r.projected_monthly_cost(self.volume), monthly=True),
                "✅" if r.eligible else "❌",
                "；".join(r.unmet) if r.unmet else "—"))
        if any(r.failed_cases for r in self.rows):
            L.append("")
            L.append("**失败题定位**（未全过的题；给修复方向，不代替逐条看原文）")
            for r in self.rows:
                if not r.failed_cases:
                    continue
                parts = []
                for f in r.failed_cases[:8]:
                    tags = ("/" + ",".join(f["tags"])) if f.get("tags") else ""
                    state = "%d/%d 通过" % (f["passed_attempts"], f["attempts"])
                    if f.get("flaky"):
                        state += "·抖动"
                    parts.append("`%s`%s %s" % (f["id"], tags, state))
                if len(r.failed_cases) > 8:
                    parts.append("等共 %d 题" % len(r.failed_cases))
                L.append("- **%s**：%s" % (r.name, "；".join(parts)))
        if self.repeat == 1:
            L.append("")
            L.append("> `repeat=1` 时「全次通过率」等于单次通过率，看不出抖动；生产门禁建议 `repeat>=3`。")
        if self.routing_preview:
            p = self.routing_preview
            L.append("")
            L.append("**升级路由预览（估算）：** `%s` 先走，失败才升级 `%s` → 通过率 %s、"
                     "全次通过率 %s、单次成功成本 %s，较参考省 %s。"
                     % (p["cheap"], p["fallback"], _rate(p["pass_rate"]),
                        _rate(p["pass_all_rate"]), _money(p["cost_per_success"]),
                        _rate(p.get("savings_pct_vs_reference") if p.get("savings_pct_vs_reference") is not None else None)))
            L.append("> 这是上限估算：假设失败能被确定性校验/低置信规则识别并升级，未计误判与额外延迟。")
        if self.advice:
            L.append("")
            L.append("**下一步建议**")
            for a in self.advice:
                L.append("- **%s** %s" % (a["priority"], a["text"]))
        if self.warnings:
            L.append("")
            for w in self.warnings:
                L.append("> ⚠️ " + w)
        L.append("")
        L.append("---")
        L.append("本报告只比较同一题集、同一断言、同一重复次数下的实测，不是通用模型榜单；"
                 "成本来自被测 Agent 的 `Answer.usage['cost']`，缺失成本不会被当成 0。")
        return "\n".join(L)

    def report(self) -> "FitReport":
        print(self.to_markdown())
        return self


def _advice(priority: str, text: str) -> dict[str, str]:
    return {"priority": priority, "text": text}


def _union_coverage(qset: list[tuple[str, dict[str, Any]]]) -> Any:
    union: dict[str, Any] = {}
    for i, (_, exp) in enumerate(qset, 1):
        if not exp:
            raise ValueError(
                "fit 需要明确断言：第 %d 题没有 expect。"
                "只测「有没有返回」不能当质量通过线；至少加 contains 或 citation 断言。" % i
            )
        bad = unknown_names(exp)
        if bad:
            raise ValueError("第 %d 题有未知断言名：%s" % (i, "、".join(bad)))
        for k in exp:
            union.setdefault(str(k), True)
    return classify(union or None)


def _evaluate_row(agent: Any, label: str, qset: list[tuple[str, dict[str, Any]]],
                  repeat: int, requirement: FitRequirement,
                  volume: int | float | None,
                  case_ids: list[str] | None = None,
                  case_tags: list[list[str]] | None = None) -> FitRow:
    row = FitRow(name=label, version=str(getattr(agent, "version", "0.0.0") or "0.0.0"),
                 repeat=repeat, n_questions=len(qset))
    for qi, (q, exp) in enumerate(qset):
        outcomes: list[bool] = []
        costs: list[float | None] = []
        case_errors = 0
        sample_failure = ""
        for _ in range(repeat):
            ans: Answer = agent(q)
            row.total += 1
            if ans.error:
                row.errors += 1
                case_errors += 1
            if ans.latency_ms is not None:
                row.latencies_ms.append(float(ans.latency_ms))
            row.input_tokens += ans.input_tokens or 0
            row.output_tokens += ans.output_tokens or 0
            c = _bad_cost(ans.cost)
            costs.append(c)
            if c is not None:
                row.known_cost += c
                row.priced_calls += 1
            ok = bool(ans.verify(**exp)["passed"])
            outcomes.append(ok)
            if ok:
                row.passed += 1
            elif not sample_failure:
                sample_failure = (("ERROR: " + str(ans.error)) if ans.error
                                  else (ans.text or "").strip()[:120])
        row.question_outcomes.append(outcomes)
        row.question_costs.append(costs)
        if not all(outcomes):
            cid = case_ids[qi] if case_ids and qi < len(case_ids) else "Q%d" % (qi + 1)
            tags = list(case_tags[qi]) if case_tags and qi < len(case_tags) else []
            row.failed_cases.append({
                "id": cid,
                "tags": tags,
                "passed_attempts": sum(1 for x in outcomes if x),
                "attempts": len(outcomes),
                "errors": case_errors,
                "flaky": any(outcomes) and not all(outcomes),
                "sample_failure": sample_failure,
            })

    unmet: list[str] = []
    if row.pass_rate < requirement.min_pass_rate:
        unmet.append("通过率 %s < %s" % (_rate(row.pass_rate), _rate(requirement.min_pass_rate)))
    if requirement.min_pass_all_rate is not None and row.pass_all_rate < requirement.min_pass_all_rate:
        unmet.append("全次通过率 %s < %s" % (_rate(row.pass_all_rate),
                                         _rate(requirement.min_pass_all_rate)))
    if row.error_rate > requirement.max_error_rate:
        unmet.append("错误率 %s > %s" % (_rate(row.error_rate), _rate(requirement.max_error_rate)))
    if requirement.max_p95_ms is not None and row.p95_ms > requirement.max_p95_ms:
        unmet.append("P95 %.1fms > %gms" % (row.p95_ms, requirement.max_p95_ms))
    if requirement.max_cost_per_success is not None:
        if not row.cost_complete:
            unmet.append("成本数据不完整（%d/%d 次有 cost）" % (row.priced_calls, row.total))
        elif row.cost_per_success is None:
            unmet.append("没有成功样本，算不出成功成本")
        elif row.cost_per_success > requirement.max_cost_per_success:
            unmet.append("单次成功成本 ¥%s > ¥%s"
                         % (_money(row.cost_per_success), _money(requirement.max_cost_per_success)))
    if requirement.max_monthly_cost is not None:
        monthly = row.projected_monthly_cost(volume)
        if monthly is None:
            unmet.append("缺少完整成本，算不出月成本")
        elif monthly > requirement.max_monthly_cost:
            unmet.append("月成本 ¥%s > ¥%s"
                         % (_money(monthly, monthly=True), _money(requirement.max_monthly_cost, monthly=True)))
    row.unmet = unmet
    row.eligible = not unmet
    return row


def _routing_preview(cheap: FitRow, strong: FitRow, repeat: int) -> dict[str, Any] | None:
    """估算「廉价先走，失败再升级 strong」的上限；只在两边成本完整时计算。"""
    if not cheap.cost_complete or not strong.cost_complete:
        return None
    if cheap.n_questions != strong.n_questions:
        return None
    n = cheap.n_questions
    total = 0
    passed = 0
    escalated = 0
    known_cost = 0.0
    q_outcomes: list[list[bool]] = []
    for qi in range(n):
        outs: list[bool] = []
        for ri in range(repeat):
            c_ok = bool(cheap.question_outcomes[qi][ri])
            c_cost = cheap.question_costs[qi][ri]
            total += 1
            if c_ok:
                ok = True
                cost = c_cost
            else:
                escalated += 1
                s_ok = bool(strong.question_outcomes[qi][ri])
                s_cost = strong.question_costs[qi][ri]
                ok = s_ok
                cost = (c_cost or 0.0) + (s_cost or 0.0)
            outs.append(ok)
            if ok:
                passed += 1
            known_cost += cost or 0.0
        q_outcomes.append(outs)
    pass_rate = round(passed / total, 4) if total else 0.0
    pass_all = round(sum(1 for xs in q_outcomes if xs and all(xs)) / n, 4) if n else 0.0
    cps = round(known_cost / passed, 7) if passed else None
    ref_cps = strong.cost_per_success
    savings = (round((ref_cps - cps) / ref_cps, 4)
               if cps is not None and ref_cps and ref_cps > 0 else None)
    return {
        "cheap": cheap.name,
        "fallback": strong.name,
        "pass_rate": pass_rate,
        "pass_all_rate": pass_all,
        "total_cost": round(known_cost, 7),
        "cost_per_success": cps,
        "reference_cost_per_success": ref_cps,
        "savings_pct_vs_reference": savings,
        "escalation_rate": round(escalated / total, 4) if total else 0.0,
        "assumed": ("假设简单样本先走廉价配置；仅当确定性校验或低置信判定失败时升级参考配置。"
                    "未计校验器误判、升级延迟与重试成本。"),
    }


def fit_models(models: Mapping[str, Any] | Iterable[Any], *,
               questions: Iterable[Any] | None = None,
               suite: Any | None = None,
               expect: dict[str, Any] | None = None,
               labels: Iterable[str] | None = None,
               repeat: int = 3,
               requirement: FitRequirement | Mapping[str, Any] | None = None,
               volume: int | float | None = None,
               baseline: str | None = None) -> FitReport:
    """在同一题集上测多个配置，按「过线 + 成功成本最低」推荐。

    - ``models``：映射 ``{配置名: load() 可识别的 Agent}``，或任意 Agent 可迭代对象；
      映射键就是显示名，建议写成「模型 + 提示词/技能包/校验器」的完整配置。
    - ``questions`` / ``suite`` / ``expect``：与 ``compare`` 相同。
    - ``repeat``：每道题重复次数，默认 3；用于计算 ``pass_all_rate`` 与抖动率。
    - ``requirement``：FitRequirement 或同名字段 dict。
    - ``volume``：月请求量，用于月成本与月节省估算。
    - ``baseline``：可选参考配置名；缺省取通过率最高的配置做「参考」。
    """
    if repeat < 1:
        raise ValueError("repeat 必须 >= 1")
    req = requirement if isinstance(requirement, FitRequirement) else FitRequirement(**(requirement or {}))
    if volume is not None and float(volume) < 0:
        raise ValueError("volume 不能为负")
    if req.max_monthly_cost is not None and volume is None:
        raise ValueError("FitRequirement.max_monthly_cost 需要同时提供 volume=月请求量")

    if isinstance(models, Mapping):
        if not models:
            raise ValueError("fit_models 至少需要 1 个被测配置")
        items = [(str(k), v) for k, v in models.items()]
    elif isinstance(models, (str, bytes)):
        raise TypeError("models 需要映射或 Agent 列表，不能直接传字符串")
    else:
        vals = list(models)
        if not vals:
            raise ValueError("fit_models 至少需要 1 个被测配置")
        if labels is not None:
            labs = [str(x) for x in labels]
            if len(labs) != len(vals):
                raise ValueError("labels 数量必须与 models 数量一致")
            items = list(zip(labs, vals))
        else:
            items = []
            for i, spec in enumerate(vals):
                name = getattr(spec, "name", None) or "config-%d" % (i + 1)
                items.append((str(name), spec))
    names = [n for n, _ in items]
    if len(set(names)) != len(names):
        raise ValueError("配置名不能重复：%s" % "、".join(names))
    if baseline is not None and baseline not in names:
        raise ValueError("baseline %r 不在被测配置中：%s" % (baseline, "、".join(names)))

    suite_checks = getattr(suite, "checks", None) if suite is not None else None
    suite_cases = list(getattr(suite, "cases", suite)) if suite is not None else None
    if suite is not None and suite_checks:
        raise ValueError("fit 当前只读取每个用例的 expect；带 suite 级自定义 checks 的套件暂不支持")
    if suite_cases is not None:
        for c in suite_cases:
            if len(getattr(c, "turns", None) or []) > 1 or getattr(c, "expect_turns", None):
                raise ValueError("fit 当前只支持单轮 expect 用例；多轮套件请先用 run_suite 评测")
    qset = _build_qset(suite_cases, questions, expect)
    if not qset:
        raise ValueError("fit_models 需要至少 1 道题")
    coverage = _union_coverage(qset)
    if _TIER_ORDER.get(coverage.tier, 0) < _TIER_ORDER.get(req.min_assertion_tier, 2):
        raise ValueError(
            "断言档位只有 %s（%s），低于门禁要求的 %s；%s"
            % (coverage.tier, coverage.label, req.min_assertion_tier, coverage.advice)
        )

    if suite_cases is not None:
        case_ids = [str(getattr(c, "id", "") or "Q%d" % (i + 1)) for i, c in enumerate(suite_cases)]
        case_tags = [list(getattr(c, "tags", None) or []) for c in suite_cases]
    else:
        case_ids = ["Q%d" % (i + 1) for i in range(len(qset))]
        case_tags = [[] for _ in qset]

    agents = [load(spec) for _, spec in items]
    rows = [_evaluate_row(agent, label, qset, repeat, req, volume, case_ids, case_tags)
            for (label, _), agent in zip(items, agents)]

    if baseline is not None:
        reference_row = next(r for r in rows if r.name == baseline)
    else:
        reference_row = max(rows, key=lambda r: (r.pass_rate, r.pass_all_rate, -r.p95_ms))
    reference = reference_row.name

    eligible = [r for r in rows if r.eligible]
    priced = [r for r in eligible if r.cost_per_success is not None]
    warnings: list[str] = []
    advice: list[dict[str, str]] = []
    if priced:
        rec = min(priced, key=lambda r: (r.cost_per_success, r.p95_ms, -r.pass_rate))
        basis = "lowest_cost_per_success"
    elif eligible:
        rec = max(eligible, key=lambda r: (r.pass_rate, r.pass_all_rate, -r.p95_ms))
        basis = "quality_only_cost_missing"
        warnings.append("过线配置缺少完整成本数据，无法比较性价比；请让 Answer.usage 带上 cost。")
    else:
        rec = None
        basis = "no_fit"

    routing = None
    if rec is not None and rec is not reference_row:
        routing = _routing_preview(rec, reference_row, repeat)

    if rec is None:
        closest = max(rows, key=lambda r: (r.pass_rate, r.pass_all_rate))
        gap = max(0.0, req.min_pass_rate - closest.pass_rate) * 100
        advice.append(_advice("P0", "没有配置过线；最接近的是「%s」，通过率 %s（差 %.1fpp）。"
                                   "先补技能/确定性校验或拆小任务，不要直接上更贵模型。"
                             % (closest.name, _rate(closest.pass_rate), gap)))
        missing_cost = [r.name for r in rows if not r.cost_complete]
        if missing_cost:
            advice.append(_advice("P1", "这些配置成本数据不完整：%s。让每次 Answer.usage['cost'] 都有值，"
                                       "否则无法算「单次成功成本」。" % "、".join(missing_cost)))
    else:
        if rec is reference_row:
            advice.append(_advice("P1", "「%s」既是参考配置又是过线候选；更便宜的配置没有同时满足门禁。"
                                       "先把它作为基线，不要因为单价低就换。" % rec.name))
        else:
            if rec.cost_per_success is not None:
                ref_cps = reference_row.cost_per_success
                save_txt = ("；较参考省 %.1f%%" % ((ref_cps - rec.cost_per_success) / ref_cps * 100)
                            if ref_cps and ref_cps > 0 else "")
                advice.append(_advice("P1", "先把「%s」设为默认：通过率 %s，单次成功成本 ¥%s%s。"
                                           "其余配置保留做难例回退。" %
                                      (rec.name, _rate(rec.pass_rate), _money(rec.cost_per_success), save_txt)))
            if repeat > 1 and (rec.flaky_rate >= 0.05 or rec.pass_rate - rec.pass_all_rate >= 0.03):
                advice.append(_advice("P1", "「%s」单次通过率 %s，但 %d 次全过只有 %s（抖动率 %s）。"
                                           "生产门禁按全次口径验收；先固定随机性/补确定性校验，再放量。" %
                                      (rec.name, _rate(rec.pass_rate), repeat,
                                       _rate(rec.pass_all_rate), _rate(rec.flaky_rate))))
            if reference_row.pass_rate > rec.pass_rate:
                advice.append(_advice("P2", "难例仍可升级到「%s」；先确定由什么确定性校验/置信阈值触发，"
                                           "不要用 LLM 自评当唯一路由信号。" % reference_row.name))
        if not rec.cost_complete:
            advice.append(_advice("P1", "推荐配置缺少完整成本数据；先补齐 usage.cost 再比较性价比。"))
        if volume is None:
            advice.append(_advice("P2", "给 volume=月请求数 可进一步估算月成本与月节省。"))
    if routing:
        advice.append(_advice("P2", "路由预览（估算）：%s 先走、失败升级 %s，通过率 %s，"
                                   "成功成本 ¥%s（较参考省 %s）。上线前必须用确定性校验验证失败可识别。"
                             % (routing["cheap"], routing["fallback"], _rate(routing["pass_rate"]),
                                _money(routing["cost_per_success"]),
                                _rate(routing["savings_pct_vs_reference"]))))
    if coverage.tier != "strong":
        warnings.append("当前断言档位为 %s：只能按对应证据口径解读，不等于强证据质量结论。"
                        % coverage.tier)
    if repeat == 1:
        warnings.append("repeat=1 时全次通过率等于单次通过率，看不出抖动；生产选型建议 repeat>=3。")
    if rec is not None and rec.total > 0:
        ci_low = rec.pass_rate_ci.get("low", 0.0)
        if ci_low < req.min_pass_rate:
            warnings.append(
                "样本量提醒：推荐配置点估计通过率 %s（n=%d），但 Wilson 95%% 下界只有 %s，"
                "低于门禁 %s；当前样本量下还不能证明真实通过率稳定过线，放量前建议加题或多跑几轮。"
                % (_rate(rec.pass_rate), rec.total, _rate(ci_low), _rate(req.min_pass_rate)))

    return FitReport(
        rows=rows, requirement=req, repeat=repeat, n_questions=len(qset), volume=volume,
        recommended=rec.name if rec is not None else None, reference=reference,
        decision_basis=basis, assertion_tier=coverage.tier,
        quality_claimed=coverage.quality_claimed, advice=advice, warnings=warnings,
        routing_preview=routing,
        cases=[{"id": cid, "tags": list(tags)} for cid, tags in zip(case_ids, case_tags)],
    )


# --------------------------------------------------------------------------
# 演示：合成数据，不是实测模型榜单
# --------------------------------------------------------------------------
def _demo_case(n: int = 12) -> list[tuple[str, dict[str, Any]]]:
    return [("样例问题 #%02d" % (i + 1), {"contains": "OK"}) for i in range(n)]


def fit_demo() -> FitReport:
    """跑一条合成演示：小模型+技能包够用且比旗舰便宜很多。仅用于展示口径。"""
    n = 12
    questions = _demo_case(n)

    def cheap_handler(q: str, turns=None, session=None) -> Answer:
        i = int(q.split("#")[-1]) - 1
        # 客户调用按题号顺序、每题 repeat=3 次；第 12 题只过第 1 次，制造抖动。
        # 这里用题号 + 一个闭包计数器模拟每次尝试。
        call_idx = cheap_calls.get(i, 0)
        cheap_calls[i] = call_idx + 1
        ok = i < 11 or call_idx == 0
        return Answer(text=("OK" if ok else "FAIL"), decision="ANSWER", latency_ms=120 + i * 4,
                      usage={"input_tokens": 200, "output_tokens": 30, "cost": 0.002})

    cheap_calls: dict[int, int] = {}
    from .agent import mock_agent

    cheap = mock_agent(cheap_handler, name="小模型 + 技能包")
    mid = mock_agent(lambda q, turns=None, session=None: Answer(
        text="OK", decision="ANSWER", latency_ms=300, usage={"input_tokens": 500, "output_tokens": 80, "cost": 0.01}
    ), name="中模型（裸跑）")
    big = mock_agent(lambda q, turns=None, session=None: Answer(
        text="OK", decision="ANSWER", latency_ms=900, usage={"input_tokens": 1200, "output_tokens": 150, "cost": 0.06}
    ), name="旗舰模型（参考）")
    req = FitRequirement(min_pass_rate=0.90, min_pass_all_rate=0.90,
                         max_error_rate=0.05, max_cost_per_success=0.02)
    return fit_models({"小模型 + 技能包": cheap, "中模型（裸跑）": mid, "旗舰模型（参考）": big},
                      questions=questions, repeat=3, requirement=req, volume=10000,
                      baseline="旗舰模型（参考）")