"""级联组合（Cascade）：把「选一个模型」推进到「排一支接力队」。

动机：Model Fit 已经能回答「单一配置谁够用且最便宜」；但真实业务里更省的做法常常是
**便宜模型先答，确定性校验发现失败再升级到更强的模型**。A-Lang 的 ``fit`` 已有单点
``routing_preview``（推荐配置失败才升级参考配置），本模块把它推广成组合优化器：

给定一次 fit 的逐题逐次证据，枚举长度 1..max_stages 的有序接力链（不重复用同一配置），
在每个题目上按「前一棒失败才触发后一棒」估算联合通过率与期望成本，按原 fit 门禁筛出
可行组合，再选**单次成功成本最低**的方案。

诚实边界（写进报告，不藏）：
- **理想校验器假设**：假设主模型每次失败都能被确定性校验/低置信规则识别并升级；
  校验器误放行会让真实通过率低于估算，落地前必须用回放集验证升级率与误放行率。
- **题目内独立假设**：用各配置在同一题上的边际通过率估计级联后的通过率，未建模同题
  失败相关性；单阶段直接采用实测值，多阶段为模型估算（`model_based=True`）。
- 不执行路由、不调用模型；只读取 fit 证据做离线编译，输出可审计的 JSON/Markdown。

用法：
    from alang import fit_models, compile_cascades
    fit = fit_models(models, suite=suite, repeat=3, ...)
    rep = compile_cascades(fit, max_stages=3)
    print(rep.to_markdown())

命令行：
    alang fit --config ... --suite ... --repeat 3 --json fit.json
    alang cascade --fit fit.json --gate --md cascade.md --json cascade.json
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Any

from .fit import FIT_SCHEMA, FitRequirement, _TIER_ORDER

CASCADE_SCHEMA = "alang-cascade/1.0"


def _rate(x: float | None) -> str:
    return "-" if x is None else "%.1f%%" % (x * 100)


def _money(x: float | None, *, monthly: bool = False) -> str:
    if x is None:
        return "-"
    if monthly:
        if abs(x) < 1:
            return "%.4f" % x
        return "%.2f" % x
    if abs(x) < 0.0001:
        return "%.7f" % x
    if abs(x) < 0.01:
        return "%.6f" % x
    return "%.4f" % x


def _finite_nonneg(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v < 0:
        return None
    return v


@dataclass
class CascadeReport:
    """级联组合编译结果：结论先行，同时披露估算假设。"""

    plans: list[dict[str, Any]] = field(default_factory=list)
    recommended: dict[str, Any] | None = None
    single_recommended: str | None = None
    reference: str | None = None
    n_models: int = 0
    max_stages: int = 3
    repeat: int = 1
    n_questions: int = 0
    volume: int | float | None = None
    requirement: dict[str, Any] = field(default_factory=dict)
    assertion_tier: str = "medium"
    quality_claimed: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": CASCADE_SCHEMA,
            "summary": {
                "recommended": (" → ".join(self.recommended["stage_names"])
                                if self.recommended else None),
                "n_stages": (self.recommended["n_stages"] if self.recommended else None),
                "single_recommended": self.single_recommended,
                "reference": self.reference,
                "cost_per_success": (self.recommended.get("cost_per_success")
                                     if self.recommended else None),
                "pass_rate": (self.recommended.get("pass_rate")
                              if self.recommended else None),
                "savings_vs_single_pct": (self.recommended.get("savings_vs_single_pct")
                                          if self.recommended else None),
                "savings_vs_reference_pct": (self.recommended.get("savings_vs_reference_pct")
                                             if self.recommended else None),
            },
            "evaluation": {
                "n_models": self.n_models,
                "max_stages": self.max_stages,
                "repeat": self.repeat,
                "n_questions": self.n_questions,
                "volume": self.volume,
                "assertion_tier": self.assertion_tier,
                "quality_claimed": self.quality_claimed,
                "requirement": dict(self.requirement),
            },
            "plans": self.plans,
            "warnings": list(self.warnings),
            "assumptions": [
                "理想校验器：每次主模型失败都能被确定性校验/低置信规则识别并升级，不计误放行。",
                "题目内独立：用各配置在同一题上的边际通过率估计多阶段联合通过率，未建模同题失败相关性。",
                "多阶段 pass^k 为模型估算（q_i^repeat 的题均值）；单阶段直接采用 fit 实测值。",
                "落地前必须用回放集/影子流量验证升级率、校验器误放行率与额外延迟。",
            ],
        }

    def _summary_line(self) -> str:
        p = self.recommended
        if p is None:
            return ("**结论：没有方案同时过线。** 不要直接上线；先看下方候选差在哪，"
                    "补题/加校验/放宽业务门禁（需明确签字）后再编译。")
        stages = " → ".join(p["stage_names"])
        if p["n_stages"] == 1:
            return ("**结论：推荐单模型「%s」** —— 通过率 %s，全次通过率 %s，"
                    "单次成功成本 ¥%s。没有更便宜的级联组合同时过线。"
                    % (stages, _rate(p["pass_rate"]), _rate(p["pass_all_rate"]),
                       _money(p["cost_per_success"])))
        base = ("**结论：推荐级联「%s」** —— 估算通过率 %s，全次通过率 %s，单次成功成本 ¥%s。"
                % (stages, _rate(p["pass_rate"]), _rate(p["pass_all_rate"]),
                   _money(p["cost_per_success"])))
        if p.get("savings_vs_single_pct") is not None:
            base += " 较单模型推荐「%s」成功成本省 %.1f%%" % (
                self.single_recommended, p["savings_vs_single_pct"] * 100)
            if p.get("monthly_savings_vs_single") is not None:
                base += "（按月 %g 次省 ¥%s）" % (
                    self.volume, _money(p["monthly_savings_vs_single"], monthly=True))
            base += "。"
        if p.get("savings_vs_reference_pct") is not None and self.reference:
            base += " 较参考「%s」省 %.1f%%。" % (
                self.reference, p["savings_vs_reference_pct"] * 100)
        return base

    def to_markdown(self) -> str:
        L = ["# 级联组合报告 · 从「选一个模型」到「排一支接力队」", ""]
        L.append(self._summary_line())
        L.append("")
        L.append("> ⚠️ 多阶段结果是在**理想校验器 + 题目内独立**假设下的模型估算，"
                 "不是已上线实测；单阶段数值直接来自 fit 实测。落地前必须验证失败可识别率与误放行率。")
        L.append("")
        L.append("**门禁：** " + FitRequirement(**self.requirement).describe())
        L.append("")
        L.append("**断言档位：** `%s`（质量宣称：%s）"
                 % (self.assertion_tier, "是" if self.quality_claimed else "否，按内容/证据口径解读"))
        L.append("")
        rec = self.recommended
        if rec is not None:
            L.append("## 推荐接力表")
            L.append("")
            L.append("| 棒次 | 模型 | 被调用概率 | 该配置实测通过率 | 边际成功增益 | 边际成本(¥/次) | 单次调用成本(¥) | P95(ms) |")
            L.append("|---|---|---:|---:|---:|---:|---:|---:|")
            for i, st in enumerate(rec["stages"], 1):
                L.append("| %d | %s | %s | %s | %+0.1fpp | %s | %s | %.1f |" % (
                    i, st["name"], _rate(st["reach_rate"]), _rate(st["pass_rate"]),
                    st["marginal_success_gain"] * 100,
                    _money(st["marginal_cost"]), _money(st["avg_cost_per_call"]),
                    st["p95_ms"]))
            L.append("")
            L.append("- 单次尝试期望成本：¥%s；单次成功成本：¥%s；估算月成本：¥%s。"
                     % (_money(rec.get("avg_cost_per_attempt")),
                        _money(rec.get("cost_per_success")),
                        _money(rec.get("monthly_cost"), monthly=True)))
            L.append("- 升级率（第二棒及以后被调用概率）：%s。"
                     % _rate(rec.get("escalation_rate")))
            L.append("")
        L.append("## 候选方案（按过线优先、单次成功成本从低到高）")
        L.append("")
        L.append("| 方案 | 通过率(估) | 全次通过率(估) | 单次成功成本(¥) | 月成本(¥) | 较单模型推荐省 | 过线 | 未满足 |")
        L.append("|---|---|---|---:|---:|---:|---|---|")
        for p in self.plans:
            name = " → ".join(p["stage_names"])
            save = "—" if p.get("savings_vs_single_pct") is None else "%.1f%%" % (
                p["savings_vs_single_pct"] * 100)
            L.append("| %s%s | %s | %s | %s | %s | %s | %s | %s |" % (
                name, "（估）" if p["n_stages"] > 1 else "",
                _rate(p["pass_rate"]), _rate(p["pass_all_rate"]),
                _money(p["cost_per_success"]),
                _money(p["monthly_cost"], monthly=True), save,
                "✅" if p["eligible"] else "❌",
                "；".join(p["unmet"]) if p["unmet"] else "—"))
        L.append("")
        L.append("> 单阶段 = fit 实测；多阶段（标“估”）= 模型估算，"
                 "不是直接跑过级联后的实测。")
        if self.warnings:
            L.append("")
            for w in self.warnings:
                L.append("> ⚠️ " + w)
        L.append("")
        L.append("## 前提与边界（必须读）")
        L.append("")
        for a in self.to_dict()["assumptions"]:
            L.append("- " + a)
        L.append("")
        L.append("---")
        L.append("本报告只读取同一套 fit 题集的逐题证据做离线编译，不是通用模型榜单；"
                 "不能替代真实回放与误放行率抽检。")
        return "\n".join(L)


def _parse_fit(fit: Any) -> dict[str, Any]:
    if isinstance(fit, dict):
        data = fit
    elif hasattr(fit, "to_dict"):
        data = fit.to_dict()
    else:
        raise TypeError("compile_cascades 需要 FitReport 或 fit JSON dict")
    if not isinstance(data, dict) or data.get("schema") != FIT_SCHEMA:
        raise ValueError("输入不是 a-lang fit 报告（缺少 schema=%s）" % FIT_SCHEMA)
    return data


def _validated_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    ev = data.get("evaluation") or {}
    nq = int(ev.get("n_questions") or 0)
    repeat = int(ev.get("repeat") or 0)
    if nq < 1 or repeat < 1:
        raise ValueError("fit 报告缺少有效的 n_questions/repeat")
    rows = data.get("rows") or []
    good: list[dict[str, Any]] = []
    missing_evidence: list[str] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        qo = r.get("question_outcomes")
        qc = r.get("question_costs")
        if not (isinstance(qo, list) and isinstance(qc, list)
                and len(qo) == nq and len(qc) == nq):
            missing_evidence.append(str(r.get("name", "?")))
            continue
        if any((not isinstance(xs, list) or len(xs) != repeat) for xs in qo):
            missing_evidence.append(str(r.get("name", "?")))
            continue
        if any((not isinstance(xs, list) or len(xs) != repeat) for xs in qc):
            missing_evidence.append(str(r.get("name", "?")))
            continue
        costs: list[list[float]] = []
        outcomes: list[list[bool]] = []
        ok = True
        for xs_ok, xs_cost in zip(qo, qc):
            prow: list[bool] = []
            crow: list[float] = []
            for v in xs_ok:
                if not isinstance(v, bool):
                    ok = False
                    break
                prow.append(v)
            for v in xs_cost:
                c = _finite_nonneg(v)
                if c is None:
                    ok = False
                    break
                crow.append(c)
            if not ok:
                break
            outcomes.append(prow)
            costs.append(crow)
        if not ok:
            continue
        # 该行必须成本完整（cost_complete=True 且所有尝试都有成本）
        if not r.get("cost_complete"):
            continue
        good.append({
            "name": str(r.get("name", "?")),
            "pass_rate": float(r.get("pass_rate") or 0.0),
            "pass_all_rate": float(r.get("pass_all_rate") or 0.0),
            "error_rate": float(r.get("error_rate") or 0.0),
            "p95_ms": float(r.get("p95_ms") or 0.0),
            "avg_cost_per_call": float(r.get("avg_cost_per_call") or 0.0),
            "cost_per_success": r.get("cost_per_success"),
            "eligible": bool(r.get("eligible")),
            "outcomes": outcomes,
            "costs": costs,
        })
    if missing_evidence and not good:
        raise ValueError(
            "fit 报告里的配置没有逐题证据（question_outcomes/question_costs）：%s。"
            "请用当前版本重新运行 `alang fit ... --json fit.json` 生成带证据的报告。"
            % "、".join(missing_evidence))
    return good


def _check_requirements(pass_rate: float, pass_all_rate: float, error_rate: float,
                        p95_ms: float, cps: float | None, monthly: float | None,
                        req: FitRequirement) -> list[str]:
    unmet: list[str] = []
    if pass_rate < req.min_pass_rate:
        unmet.append("通过率 %.1f%% < %.1f%%" % (pass_rate * 100, req.min_pass_rate * 100))
    if req.min_pass_all_rate is not None and pass_all_rate < req.min_pass_all_rate:
        unmet.append("全次通过率 %.1f%% < %.1f%%"
                     % (pass_all_rate * 100, req.min_pass_all_rate * 100))
    if error_rate > req.max_error_rate:
        unmet.append("错误率 %.1f%% > %.1f%%" % (error_rate * 100, req.max_error_rate * 100))
    if req.max_p95_ms is not None and p95_ms > req.max_p95_ms:
        unmet.append("P95 %.1f ms > %.1f ms" % (p95_ms, req.max_p95_ms))
    if req.max_cost_per_success is not None:
        if cps is None or cps > req.max_cost_per_success:
            unmet.append("单次成功成本 %s > %s"
                         % (_money(cps), _money(req.max_cost_per_success)))
    if req.max_monthly_cost is not None:
        if monthly is None or monthly > req.max_monthly_cost:
            unmet.append("月成本 %s > %s"
                         % (_money(monthly, monthly=True),
                            _money(req.max_monthly_cost, monthly=True)))
    return unmet


def compile_cascades(fit: Any, *, max_stages: int = 3, top: int = 8) -> CascadeReport:
    """把一次 fit 的逐题证据编译成级联组合候选。

    - ``fit``：``FitReport`` 或 ``fit.to_dict()`` 的 JSON dict；
    - ``max_stages``：最多几棒（1 = 只看单模型，2 = 单模型 + 两两接力，3 = 三棒接力）；
    - ``top``：候选表最多保留多少个方案（推荐方案一定包含在内）。
    返回 ``CascadeReport``；没有可行方案时 ``recommended=None``。
    """
    data = _parse_fit(fit)
    if max_stages < 1:
        raise ValueError("max_stages 必须 >= 1")
    if top < 1:
        raise ValueError("top 必须 >= 1")
    ev = data.get("evaluation") or {}
    nq = int(ev.get("n_questions") or 0)
    repeat = int(ev.get("repeat") or 0)
    volume = ev.get("volume")
    req = FitRequirement(**(ev.get("requirement") or {}))
    tier = str(ev.get("assertion_tier") or "medium")
    if _TIER_ORDER.get(tier, 0) < _TIER_ORDER.get(req.min_assertion_tier, 2):
        raise ValueError("fit 报告的断言档位 %s 低于门禁要求的 %s；弱断言不能编译级联推荐"
                         % (tier, req.min_assertion_tier))
    rows = _validated_rows(data)
    if not rows:
        raise ValueError("fit 报告里没有成本完整且带逐题证据的配置，无法编译级联组合")

    # n 个配置按题目对齐：outcomes[qi] 为每次尝试；p[i] 为边际通过率，c[i] 为平均成本
    stats: dict[str, dict[str, Any]] = {}
    for r in rows:
        p = [sum(1 for x in xs if x) / repeat for xs in r["outcomes"]]
        c = [sum(xs) / repeat for xs in r["costs"]]
        stats[r["name"]] = {"row": r, "p": p, "c": c}

    plans: list[dict[str, Any]] = []
    max_len = min(max_stages, len(rows))
    names = [r["name"] for r in rows]
    for length in range(1, max_len + 1):
        for chain_names in itertools.permutations(names, length):
            chain = [stats[n] for n in chain_names]
            if length == 1:
                r = chain[0]["row"]
                pr = r["pass_rate"]
                par = r["pass_all_rate"]
                er = r["error_rate"]
                p95 = r["p95_ms"]
                avg_cost = r["avg_cost_per_call"]
                cps = r["cost_per_success"]
                if cps is None:
                    continue
                monthly = (avg_cost * float(volume)) if volume is not None else None
                stage_rows = [{
                    "name": r["name"],
                    "reach_rate": 1.0,
                    "pass_rate": pr,
                    "marginal_success_gain": pr,
                    "marginal_cost": avg_cost,
                    "avg_cost_per_call": avg_cost,
                    "p95_ms": p95,
                }]
                escalation = 0.0
                model_based = False
            else:
                reach_sum = [0.0] * length
                gain_sum = [0.0] * length
                cost_sum = [0.0] * length
                q_list: list[float] = []
                c_list: list[float] = []
                for i in range(nq):
                    surv = 1.0
                    qi = 0.0
                    ci = 0.0
                    for s, item in enumerate(chain):
                        p_si = item["p"][i]
                        c_si = item["c"][i]
                        reach_sum[s] += surv
                        gain_sum[s] += surv * p_si
                        cost_sum[s] += surv * c_si
                        qi += surv * p_si
                        ci += surv * c_si
                        surv *= (1.0 - p_si)
                    q_list.append(qi)
                    c_list.append(ci)
                pr = sum(q_list) / nq
                par = sum(q ** repeat for q in q_list) / nq
                er = 1.0
                for item in chain:
                    er *= item["row"]["error_rate"]
                p95 = sum((reach_sum[s] / nq) * chain[s]["row"]["p95_ms"]
                          for s in range(length))
                avg_cost = sum(c_list) / nq
                cps = (avg_cost / pr) if pr > 0 else None
                monthly = (avg_cost * float(volume)) if volume is not None else None
                stage_rows = []
                for s, item in enumerate(chain):
                    r = item["row"]
                    stage_rows.append({
                        "name": r["name"],
                        "reach_rate": round(reach_sum[s] / nq, 4),
                        "pass_rate": r["pass_rate"],
                        "marginal_success_gain": round(gain_sum[s] / nq, 4),
                        "marginal_cost": round(cost_sum[s] / nq, 7),
                        "avg_cost_per_call": r["avg_cost_per_call"],
                        "p95_ms": r["p95_ms"],
                    })
                escalation = round(stage_rows[1]["reach_rate"], 4)
                model_based = True

            unmet = _check_requirements(pr, par, er, p95, cps, monthly, req)
            # 后面的棒如果没有任何边际成功增益（例如前一棒已 100% 通过），
            # 等价于更短的前缀方案，跳过以免候选表充斥无意义长链。
            if model_based and any(st["marginal_success_gain"] <= 1e-9
                                   for st in stage_rows[1:]):
                continue
            plans.append({
                "stage_names": list(chain_names),
                "n_stages": length,
                "stages": stage_rows,
                "model_based": model_based,
                "pass_rate": round(pr, 4),
                "pass_all_rate": round(par, 4),
                "pass_all_rate_is_estimate": model_based,
                "error_rate": round(er, 4),
                "p95_ms": round(p95, 2),
                "avg_cost_per_attempt": round(avg_cost, 7),
                "cost_per_success": round(cps, 7) if cps is not None else None,
                "monthly_cost": round(monthly, 4) if monthly is not None else None,
                "escalation_rate": escalation,
                "eligible": not unmet,
                "unmet": unmet,
            })

    # 保存单模型推荐/参考行用于算节省；单模型计划用其精确 CPS
    summary = data.get("summary") or {}
    single_rec_name = summary.get("recommended")
    ref_name = summary.get("reference")
    single_rec = next((r for r in rows if r["name"] == single_rec_name), None)
    ref_row = next((r for r in rows if r["name"] == ref_name), None)
    rec_cps = single_rec.get("cost_per_success") if single_rec else None
    ref_cps = ref_row.get("cost_per_success") if ref_row else None
    rec_avg = single_rec.get("avg_cost_per_call") if single_rec else None
    for p in plans:
        cps = p.get("cost_per_success")
        if rec_cps and cps is not None:
            p["savings_vs_single_pct"] = round((rec_cps - cps) / rec_cps, 4)
            if volume is not None and rec_avg is not None:
                p["monthly_savings_vs_single"] = round(
                    (rec_avg - p["avg_cost_per_attempt"]) * float(volume), 4)
        if ref_cps and cps is not None:
            p["savings_vs_reference_pct"] = round((ref_cps - cps) / ref_cps, 4)

    eligible_plans = [p for p in plans if p["eligible"] and p.get("cost_per_success") is not None]
    recommended = min(
        eligible_plans,
        key=lambda p: (p["cost_per_success"], p["n_stages"], -p["pass_rate"]),
    ) if eligible_plans else None

    # 候选表：可行方案在前、成本从低到高，再补几个失败但接近的方案供诊断
    def _sort_key(p: dict[str, Any]) -> tuple[Any, ...]:
        return (0 if p["eligible"] else 1,
                p["cost_per_success"] if p.get("cost_per_success") is not None else 1e18,
                p["n_stages"], -p["pass_rate"], " → ".join(p["stage_names"]))

    ordered = sorted(plans, key=_sort_key)
    keep: list[dict[str, Any]] = []
    if recommended is not None:
        keep.append(recommended)
    for p in ordered:
        if len(keep) >= max(top, 1):
            break
        if p is recommended:
            continue
        keep.append(p)

    warnings: list[str] = []
    if repeat < 3:
        warnings.append("repeat=%d：抖动/失败率估计不稳，级联升级率可能偏差；建议 repeat>=3。" % repeat)
    if recommended is not None and recommended["n_stages"] > 1:
        warnings.append(
            "推荐的多阶段方案依赖校验器识别主模型失败；若校验器漏检，真实通过率会低于估算。"
            "上线前请用回放集测升级率与误放行率。")
    if len(rows) < len(data.get("rows") or []):
        skipped = len(data.get("rows") or []) - len(rows)
        warnings.append("有 %d 个配置缺少完整成本或逐题证据，未参与级联枚举。" % skipped)
    if req.max_p95_ms is not None and recommended is not None and recommended["n_stages"] > 1:
        warnings.append("多阶段 P95 为加权估算（未计校验器开销/重试排队），需在真实部署环境复测。")

    cases = data.get("cases") if isinstance(data.get("cases"), list) else []
    if len(cases) != nq:
        cases = [{"id": "Q%d" % (i + 1), "tags": []} for i in range(nq)]

    return CascadeReport(
        plans=keep,
        recommended=recommended,
        single_recommended=single_rec_name,
        reference=ref_name,
        n_models=len(rows),
        max_stages=max_len,
        repeat=repeat,
        n_questions=nq,
        volume=volume,
        requirement=req.to_dict(),
        assertion_tier=str(ev.get("assertion_tier") or "medium"),
        quality_claimed=bool(ev.get("quality_claimed", False)),
        warnings=warnings,
    )


def cascade_demo() -> CascadeReport:
    """合成演示：便宜模型在部分题失败，级联到中模型后过线且更省（非真实跑分）。"""
    from .fit import FitRequirement, fit_models
    from .agent import Answer, mock_agent

    questions = [("样例问题 #%02d" % (i + 1), {"contains": "OK"}) for i in range(6)]

    def cheap_handler(q, turns=None, session=None):
        i = int(q.split("#")[-1]) - 1
        # Q4/Q5 永久失败，Q6 三次过一次：单模型 4/6 题全过、18 次里 14 次通过
        ok = i < 3 or (i == 5 and getattr(cheap_handler, "_n", 0) % 3 == 0)
        if i == 5:
            cheap_handler._n = getattr(cheap_handler, "_n", 0) + 1
        return Answer(text="OK" if ok else "BAD", decision="ANSWER",
                      latency_ms=100, usage={"cost": 0.002})

    cheap = mock_agent(cheap_handler, name="便宜模型")
    mid = mock_agent(lambda q, turns=None, session=None: Answer(
        text="OK", decision="ANSWER", latency_ms=300,
        usage={"cost": 0.01}), name="中模型")
    req = FitRequirement(min_pass_rate=0.90, min_pass_all_rate=0.80,
                         max_error_rate=0.05, max_cost_per_success=0.02)
    fit = fit_models({"便宜模型": cheap, "中模型": mid}, questions=questions,
                     repeat=3, requirement=req, volume=10000, baseline="中模型")
    return compile_cascades(fit, max_stages=2, top=8)