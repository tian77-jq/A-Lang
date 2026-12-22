# -*- coding: utf-8 -*-
"""Judge Audit —— LLM-as-Judge 的判官可靠性审计（离线、纯标准库）。

外部研究（美团 Agent 评测漫谈、AgentLens、CLEAR、EverydayBench 等）反复指出：
Agent 评测从「最终答案」转向「完整轨迹」，而轨迹判分大量依赖 LLM 裁判；
裁判自身有位置偏见、自我偏好、重复运行抖动与裁判间不一致。
A-Lang 已有「判据先要被判」（断言强度 L0-L5），这里补上「判官先要被判」。

输入是一组配对/重复/多裁判的判断记录（JSON 或 Python list[dict]），每条：
  item_id, dimension, judge, judge_model, left, right, winner
  winner 取值：left/right/tie（也兼容 A/B/TIE）
  left/right 是两位被测对象的模型名（如 "gpt-x" / "claude-y"）；
  同一组对偶调换顺序会出现 left/right 互换的记录。

输出四类可靠性证据：
1. 位置偏见：同题正反顺序各判一次，拆出真实差异 effect 与二阶位置残差 residual；
2. 自我偏好：judge_model 恰好是被测模型之一时，它是否更常判自己赢；
3. 判官一致性：不同 judge 对同一题同一展示顺序的 winner 一致率与 Cohen's kappa；
4. 重复稳定性：同题同判官重复多次的 winner 翻转率。

全部指标纯确定性计算、不调用 API、不猜缺失数据；样本不足时明确说「证据不足」。
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

SCHEMA = "alang-judge-audit/1.0"
_SIDE = {"left": "left", "a": "left", "right": "right", "b": "right",
         "tie": "tie", "t": "tie", "draw": "tie", "相等": "tie"}


def _norm_side(value: Any) -> str:
    s = str(value or "").strip().lower()
    if s in _SIDE:
        return _SIDE[s]
    raise ValueError("winner 必须是 left/right/tie（或 A/B/TIE），收到：%r" % (value,))


def _norm_case(raw: Any, idx: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("第 %d 条不是 JSON 对象" % (idx + 1))
    left = str(raw.get("left") or raw.get("agent_a") or "").strip()
    right = str(raw.get("right") or raw.get("agent_b") or "").strip()
    if not left or not right:
        raise ValueError("第 %d 条缺少 left/right（或 agent_a/agent_b）" % (idx + 1))
    winner_raw = raw.get("winner")
    if winner_raw is None and raw.get("result") is not None:
        winner_raw = raw.get("result")
    if winner_raw is None:
        raise ValueError("第 %d 条缺少 winner" % (idx + 1))
    w = str(winner_raw).strip()
    if w in (left, right):
        winner = "left" if w == left else "right"
    elif w.lower() in ("left", "right", "tie", "a", "b", "t", "draw", "相等"):
        winner = _norm_side(w)
    else:
        raise ValueError("第 %d 条 winner=%r 无法映射到 left/right/tie" % (idx + 1, w))
    return {
        "item_id": str(raw.get("item_id") or raw.get("id") or "item-%d" % (idx + 1)),
        "dimension": str(raw.get("dimension") or "overall"),
        "judge": str(raw.get("judge") or "judge"),
        "judge_model": str(raw.get("judge_model") or raw.get("judge") or "judge"),
        "left": left,
        "right": right,
        "winner": winner,
        "repeat": int(raw.get("repeat") or 1),
    }


def _winner_model(c: dict[str, Any]) -> str:
    return c["left"] if c["winner"] == "left" else c["right"] if c["winner"] == "right" else "TIE"


def _margin_second(c: dict[str, Any]) -> float:
    """把 winner 转成「第二位相对第一位」的分数：+1 第二位赢 / -1 第一位赢 / 0 平。"""
    return 1.0 if c["winner"] == "right" else -1.0 if c["winner"] == "left" else 0.0


def _kappa(pairs: list[tuple[str, str]]) -> float:
    n = len(pairs)
    if n == 0:
        return 0.0
    labels = sorted({x for p in pairs for x in p})
    counts = {lab: 0 for lab in labels}
    for a, b in pairs:
        counts[a] += 1
        counts[b] += 1
    po = sum(1 for a, b in pairs if a == b) / n
    pe = sum((c / (2 * n)) ** 2 for c in counts.values())
    if abs(1.0 - pe) < 1e-12:
        return 1.0 if po >= 1.0 - 1e-12 else 0.0
    return (po - pe) / (1.0 - pe)


def audit_judge(
    cases: Iterable[dict[str, Any]],
    *,
    position_fail: float = 0.25,
    self_fail: float = 0.25,
    flip_fail: float = 0.30,
    agreement_warn: float = 0.65,
    min_pairs: int = 5,
    min_self: int = 10,
) -> dict[str, Any]:
    """审计一组判官记录，返回可 JSON 序列化的 dict（schema=alang-judge-audit/1.0）。"""
    rows = [_norm_case(x, i) for i, x in enumerate(cases)]
    if not rows:
        return {"schema": SCHEMA, "verdict": "insufficient", "total_cases": 0,
                "warnings": ["没有判官记录"], "issues": [],
                "order_swap": {"pairs": 0}, "self_preference": {"cases": 0},
                "inter_judge": {"judge_pairs": 0}, "repeat_stability": {"repeat_groups": 0}}

    issues: list[tuple[str, str, str]] = []   # (level, code, message)
    warnings: list[str] = []

    # 1) 位置偏见：按 (item, dimension, judge, 无序模型对) 归组，取两种顺序的均值
    ordered: dict[tuple, list[float]] = defaultdict(list)
    for c in rows:
        if c["left"] == c["right"]:
            continue
        key = (c["item_id"], c["dimension"], c["judge"], *sorted([c["left"], c["right"]]))
        ordered[key].append(_margin_second(c))
    pair_details = []
    residuals = []
    effects = []
    for key, vals in sorted(ordered.items()):
        item, dim, judge, m1, m2 = key
        # 在本组中，left=(m1)right=(m2) 与 left=(m2)right=(m1) 两种顺序
        forward = [c for c in rows if c["item_id"] == item and c["dimension"] == dim
                   and c["judge"] == judge and c["left"] == m1 and c["right"] == m2]
        backward = [c for c in rows if c["item_id"] == item and c["dimension"] == dim
                    and c["judge"] == judge and c["left"] == m2 and c["right"] == m1]
        if not forward or not backward:
            continue
        s_xy = sum(_margin_second(c) for c in forward) / len(forward)   # y 在后，y 相对 x
        s_yx = sum(_margin_second(c) for c in backward) / len(backward)  # x 在后，x 相对 y
        effect = (s_xy - s_yx) / 2.0
        residual = (s_xy + s_yx) / 2.0
        effects.append(effect)
        residuals.append(residual)
        pair_details.append({"item_id": item, "dimension": dim, "judge": judge,
                             "pair": [m1, m2], "s_xy": round(s_xy, 3),
                             "s_yx": round(s_yx, 3), "effect": round(effect, 3),
                             "residual": round(residual, 3)})
    n_pairs = len(residuals)
    mean_abs_residual = sum(abs(x) for x in residuals) / n_pairs if n_pairs else 0.0
    signed_residual = sum(residuals) / n_pairs if n_pairs else 0.0
    max_abs_residual = max((abs(x) for x in residuals), default=0.0)
    order_swap = {"pairs": n_pairs, "mean_abs_effect": round(sum(abs(x) for x in effects) / n_pairs, 3) if n_pairs else 0.0,
                  "mean_abs_residual": round(mean_abs_residual, 3),
                  "signed_residual_favor_second": round(signed_residual, 3),
                  "max_abs_residual": round(max_abs_residual, 3),
                  "details": pair_details[:10]}
    if n_pairs == 0:
        issues.append(("WARN", "no_order_swap", "没有正反顺序配对记录，无法测位置偏见"))
    elif n_pairs < min_pairs:
        issues.append(("WARN", "few_order_swap", "顺序配对只有 %d 组（建议 >=%d）" % (n_pairs, min_pairs)))
    if n_pairs >= min_pairs and mean_abs_residual >= position_fail:
        issues.append(("FAIL", "position_bias", "平均位置残差 %.3f >= %.2f" % (mean_abs_residual, position_fail)))
    elif n_pairs >= min_pairs and mean_abs_residual >= position_fail / 2:
        issues.append(("WARN", "position_bias_small", "位置残差 %.3f 偏高，建议扩样本复核" % mean_abs_residual))

    # 2) 自我偏好：judge_model 等于被测模型之一
    self_cases = []
    for c in rows:
        if c["left"] == c["right"]:
            continue
        if c["judge_model"] == c["left"]:
            side = "left"
        elif c["judge_model"] == c["right"]:
            side = "right"
        else:
            continue
        self_cases.append((c, side))
    self_wins = other_wins = ties = 0
    for c, side in self_cases:
        if c["winner"] == "tie":
            ties += 1
        elif c["winner"] == side:
            self_wins += 1
        else:
            other_wins += 1
    non_tie = self_wins + other_wins
    self_rate = (self_wins / non_tie) if non_tie else None
    self_excess = (self_rate - 0.5) if self_rate is not None else None
    self_pref = {"cases": len(self_cases), "self_wins": self_wins, "other_wins": other_wins,
                 "ties": ties, "non_tie": non_tie,
                 "self_win_rate": round(self_rate, 3) if self_rate is not None else None,
                 "excess_over_chance": round(self_excess, 3) if self_excess is not None else None}
    if len(self_cases) == 0:
        issues.append(("WARN", "no_self_preference", "没有 judge_model 与被测模型重合的记录，无法测自我偏好"))
    elif non_tie < min_self:
        issues.append(("WARN", "few_self_preference", "自我偏好非平局样本只有 %d 条（建议 >=%d）" % (non_tie, min_self)))
    elif abs(self_excess or 0.0) >= self_fail:
        direction = "偏爱自己" if (self_excess or 0) > 0 else "回避自己"
        issues.append(("FAIL", "self_preference", "自我偏好 excess=%+.3f（%s）" % (self_excess or 0.0, direction)))
    elif abs(self_excess or 0.0) >= self_fail / 2:
        issues.append(("WARN", "self_preference_small", "自我偏好 excess=%+.3f 偏高" % (self_excess or 0.0)))

    # 3) 判官一致性：同一 item/dim/展示顺序下，不同 judge 的 winner_model 是否一致
    by_item: dict[tuple, dict[str, str]] = defaultdict(dict)
    for c in rows:
        key = (c["item_id"], c["dimension"], c["left"], c["right"])
        by_item[key].setdefault(c["judge"], _winner_model(c))
    pair_map: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    agree = total = 0
    for key, jmap in by_item.items():
        js = sorted(jmap)
        for i in range(len(js)):
            for j in range(i + 1, len(js)):
                a, b = jmap[js[i]], jmap[js[j]]
                pair_map[(js[i], js[j])].append((a, b))
                total += 1
                agree += 1 if a == b else 0
    judge_pair_details = []
    kappas = []
    for jp, pairs in sorted(pair_map.items()):
        k = _kappa(pairs)
        kappas.append(k)
        judge_pair_details.append({"judge_pair": list(jp), "comparisons": len(pairs),
                                   "agreement": round(sum(1 for a, b in pairs if a == b) / len(pairs), 3),
                                   "kappa": round(k, 3)})
    agreement_rate = (agree / total) if total else None
    mean_kappa = (sum(kappas) / len(kappas)) if kappas else None
    inter = {"judge_pairs": len(pair_map), "comparisons": total,
             "agreement_rate": round(agreement_rate, 3) if agreement_rate is not None else None,
             "mean_kappa": round(mean_kappa, 3) if mean_kappa is not None else None,
             "details": judge_pair_details[:10]}
    if total == 0:
        issues.append(("WARN", "no_inter_judge", "没有两个以上判官对同一题同一展示顺序的记录"))
    elif total < 10:
        issues.append(("WARN", "few_inter_judge", "判官一致性比较只有 %d 次（建议 >=10）" % total))
    elif agreement_rate is not None and agreement_rate < agreement_warn:
        issues.append(("FAIL", "low_agreement", "判官一致率 %.2f < %.2f" % (agreement_rate, agreement_warn)))
    elif mean_kappa is not None and mean_kappa < 0.2:
        issues.append(("WARN", "low_kappa", "平均 Cohen's kappa %.2f 偏低（接近随机）" % mean_kappa))

    # 4) 重复运行翻转率
    rep_groups: dict[tuple, set[str]] = defaultdict(set)
    rep_counts: dict[tuple, int] = defaultdict(int)
    for c in rows:
        key = (c["item_id"], c["dimension"], c["judge"], c["left"], c["right"])
        rep_counts[key] += 1
        rep_groups[key].add(_winner_model(c))
    repeated = {k: v for k, v in rep_groups.items() if rep_counts[k] > 1}
    unstable = {k: v for k, v in repeated.items() if len(v) > 1}
    flip_rate = (len(unstable) / len(repeated)) if repeated else None
    repeat = {"repeat_groups": len(repeated), "unstable_groups": len(unstable),
              "flip_rate": round(flip_rate, 3) if flip_rate is not None else None,
              "unstable_examples": [{"item_id": k[0], "dimension": k[1], "judge": k[2],
                                     "pair": [k[3], k[4]], "winners": sorted(v)}
                                    for k, v in list(unstable.items())[:5]]}
    if not repeated:
        issues.append(("WARN", "no_repeats", "没有同题同判官重复运行记录，无法测稳定性"))
    elif len(repeated) < 3:
        issues.append(("WARN", "few_repeats", "重复组只有 %d 组（建议 >=3）" % len(repeated)))
    elif flip_rate is not None and flip_rate >= flip_fail:
        issues.append(("FAIL", "unstable_repeat", "winner 翻转率 %.2f >= %.2f" % (flip_rate, flip_fail)))
    elif flip_rate is not None and flip_rate >= flip_fail / 2:
        issues.append(("WARN", "flaky_repeat", "winner 翻转率 %.2f 偏高" % flip_rate))

    # 覆盖度
    coverage = {"items": len({c["item_id"] for c in rows}),
                "judges": len({c["judge"] for c in rows}),
                "judge_models": len({c["judge_model"] for c in rows}),
                "dimensions": sorted({c["dimension"] for c in rows}),
                "models": sorted({m for c in rows for m in (c["left"], c["right"])})}

    fails = [x for x in issues if x[0] == "FAIL"]
    warns = [x for x in issues if x[0] == "WARN"]
    verdict = "FAIL" if fails else ("WARN" if warns else "PASS")
    if len(rows) < 5:
        verdict = "insufficient"
    return {"schema": SCHEMA, "verdict": verdict.lower(), "total_cases": len(rows),
            "coverage": coverage,
            "order_swap": order_swap, "self_preference": self_pref,
            "inter_judge": inter, "repeat_stability": repeat,
            "issues": [{"level": l, "code": code, "message": msg} for l, code, msg in issues],
            "warnings": warnings}


def judge_audit_markdown(report: dict[str, Any]) -> str:
    """先人话结论，再证据表，再边界与建议。"""
    v = str(report.get("verdict", "")).upper()
    v_cn = {"PASS": "通过（没发现明显判官偏差）", "WARN": "有风险（证据不足或有中等偏差）",
            "FAIL": "不通过（判官可靠性有硬伤）", "INSUFFICIENT": "证据不足"}.get(v, v)
    lines = [f"# 判官可靠性审计　`{report.get('schema', SCHEMA)}`", "",
             "## 结论", "", f"**{v} — {v_cn}**。共审计 **{report.get('total_cases', 0)}** 条判官记录。"]
    cov = report.get("coverage", {})
    if cov:
        lines.append(f"覆盖：{cov.get('items', 0)} 道题 × {cov.get('judges', 0)} 个判官 × "
                     f"{cov.get('models', [])}。")
    lines += ["", "## 四类可靠性证据", "",
              "| 检查 | 结果 | 说明 |", "|---|---:|---|"]
    os_ = report.get("order_swap", {})
    sp = report.get("self_preference", {})
    ij = report.get("inter_judge", {})
    rs = report.get("repeat_stability", {})
    lines.append(f"| 位置偏见 | 残差 {os_.get('mean_abs_residual', 0):.3f} | "
                 f"顺序配对 {os_.get('pairs', 0)} 组；正=偏爱第二位；效应均值 {os_.get('mean_abs_effect', 0):.3f} |")
    if sp.get("self_win_rate") is not None:
        lines.append(f"| 自我偏好 | excess {sp.get('excess_over_chance', 0):+.3f} | "
                     f"裁判=被测模型 {sp.get('cases', 0)} 条；自己赢 {sp.get('self_wins', 0)} / 对方赢 {sp.get('other_wins', 0)} / 平 {sp.get('ties', 0)} |")
    else:
        lines.append("| 自我偏好 | 无数据 | 需要 judge_model 与被测模型名重合的记录 |")
    if ij.get("agreement_rate") is not None:
        lines.append(f"| 判官一致性 | {ij.get('agreement_rate', 0):.2f} | "
                     f"{ij.get('judge_pairs', 0)} 对判官、{ij.get('comparisons', 0)} 次比较；平均 kappa {ij.get('mean_kappa', 0):.2f} |")
    else:
        lines.append("| 判官一致性 | 无数据 | 需要多个判官评同一题同一展示顺序 |")
    if rs.get("flip_rate") is not None:
        lines.append(f"| 重复稳定性 | 翻转率 {rs.get('flip_rate', 0):.2f} | "
                     f"{rs.get('repeat_groups', 0)} 个重复组中 {rs.get('unstable_groups', 0)} 组 winner 不一致 |")
    else:
        lines.append("| 重复稳定性 | 无数据 | 需要同题同判官重复运行记录 |")
    issues = report.get("issues", [])
    if issues:
        lines += ["", "## 发现", ""]
        for it in issues:
            lines.append(f"- **{it.get('level')}** `{it.get('code')}`：{it.get('message')}")
    lines += ["", "## 边界", "",
              "- 只审计「判官行为统计」，不判断答案对错本身；输入需要包含配对/多判官/重复记录。",
              "- 位置残差基于 ±1 的胜负方向；平局记 0。样本少时只给 WARN，不冒充统计显著。",
              "- 自我偏好看的是 judge_model 与被测模型同名；匿名化或模型名不一致时测不到。",
              "", "## 建议（按优先级）", "",
              "1. 先保证同题正反顺序各判一次；位置残差 > 0.25 时不要直接发布榜单。",
              "2. 让两个不同模型家族当判官；一致率低或 kappa 低时改规则/换 rubric，而不是吵分数。",
              "3. 同题至少重复 3 次，winner 翻转率 > 0.30 的题优先重写题面或降低权重。",
              "4. 固定一个判官模型用于纵向对比，换判官必须重跑锚点题，不要混用历史分数。", ""]
    return "\n".join(lines)


def demo_cases() -> list[dict[str, Any]]:
    """确定性演示数据（仅展示格式；数字是合成，不冒充真实实验）。"""
    cases = []
    for i in range(10):
        # 8 题有位置偏见、2 题无偏见
        residual = 1 if i < 8 else 0
        winner_fwd = "right" if residual else "tie"
        winner_bwd = "right" if residual else "tie"
        cases.append({"item_id": f"q{i:02d}", "dimension": "tool_use", "judge": "j-a",
                      "judge_model": "model-a", "left": "model-a", "right": "model-b",
                      "winner": winner_fwd})
        cases.append({"item_id": f"q{i:02d}", "dimension": "tool_use", "judge": "j-a",
                      "judge_model": "model-a", "left": "model-b", "right": "model-a",
                      "winner": winner_bwd})
    return cases


def load_judge_cases(path: str | Path) -> list[dict[str, Any]]:
    text = Path(path).read_text(encoding="utf-8")
    data = json.loads(text)
    if isinstance(data, dict) and isinstance(data.get("cases"), list):
        data = data["cases"]
    if not isinstance(data, list):
        raise ValueError("输入必须是 JSON 数组，或 {\"cases\": [...]}")
    return data


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="LLM-as-Judge 判官可靠性审计（离线）")
    ap.add_argument("--input", default=None, help="判官记录 JSON")
    ap.add_argument("--demo", action="store_true", help="用合成演示数据")
    ap.add_argument("--md", default=None)
    ap.add_argument("--json", default=None)
    ap.add_argument("--strict", action="store_true", help="verdict != pass 时返回非零")
    a = ap.parse_args(argv)
    raw = demo_cases() if a.demo or not a.input else load_judge_cases(a.input)
    rep = audit_judge(raw)
    md = judge_audit_markdown(rep)
    print(md)
    if a.md:
        Path(a.md).write_text(md, encoding="utf-8")
    if a.json:
        Path(a.json).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if a.strict and rep["verdict"] != "pass" else 0


if __name__ == "__main__":
    raise SystemExit(main())