"""版本谱系审计（Lineage）：把同一套题按版本纵向重跑，看「优化有没有真的发生」。

为什么需要它
------------
A-Lang 的 `fit` 回答「同一时刻选哪个配置」，`pulse` 回答「这一版能不能放行」，
`diff` 回答「这次比上次有没有回归」。但一个开源智能体从 v1.10 迭代到 v1.26，
到底哪些版本真的变好了？只看 release notes 是「上游说自己改了」，只看单次跑分是
「今天恰好答对」。Lineage 把多个版本放在**同一套题、同一套断言、同一个模型**下，
输出三件事：

1. **奖励曲线**：每个版本的通过率（带 Wilson 95% 区间）、全次通过率、单次成功成本；
2. **配对检验**：相邻版本逐题对比，多少题被修好（fail→pass）、多少题被改坏（pass→fail），
   以及对「只有一题变化」的版本对做精确 McNemar 检验（p 值），不把随机抖动当进步；
3. **奖励是否可信**：天花板效应、抖动题、平均分掩盖的回退题、成本/延迟是否同向变化。

它对应「强化学习」里的 offline trajectory 评估：版本序列是一条轨迹，每个版本的通过率
（再除以成功成本）是 reward；但 reward 只有在题目对上游改动**有区分度**时才说明问题。
如果第一版就 100%，Lineage 会直接喊「天花板，无法判断」，而不是编一个 0.3 分的进步。

输入清单（manifest）::

    {
      "schema": "alang-lineage/1.0",
      "agent": "huggingface/smolagents",
      "model": "qwen-plus",
      "suite_file": "data/lineage_smolagents_suite.json",
      "versions": [
        {"label": "v1.10.0", "date": "2025-03-05", "attempts_file": "reports/.../attempts.json"}
      ]
    }

每个 attempts 文件含 `attempts` 列表（case_id / repeat / text / error / tool_calls /
cost_cny / input_tokens / output_tokens / latency_ms）。没有 `passed` 字段时，
Lineage 会用 `alang.agent.verify_answer` 按套件 expect 现判，不在输入里信自报分数。

CLI::

    alang lineage lineage_manifest.json --md lineage.md --json lineage.json
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .agent import Answer, verify_answer

LINEAGE_SCHEMA = "alang-lineage/1.0"


def _round(x: Any, n: int = 4) -> float | None:
    if x is None:
        return None
    try:
        return round(float(x), n)
    except (TypeError, ValueError):
        return None


def _wilson(passed: int, n: int, z: float = 1.96) -> dict[str, float] | None:
    if n <= 0:
        return None
    p = passed / n
    den = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return {"low": _round(max(0.0, center - half), 4),
            "high": _round(min(1.0, center + half), 4), "z": z}


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, math.ceil(0.95 * len(s)) - 1))
    return float(s[idx])


def _mcnemar_exact(b: int, c: int) -> float:
    """精确 McNemar 双侧 p 值：只看不一致对 b (0→1) 与 c (1→0)。"""
    n = b + c
    if n <= 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(0, min(b, c) + 1)) / float(2 ** n)
    return round(min(1.0, 2.0 * tail), 6)


def _ranks(values: list[float]) -> list[float]:
    """平均秩（处理并列）。"""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    return ranks


def _spearman(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx == 0 or dy == 0:
        return None
    return round(num / (dx * dy), 4)


def _resolve_path(raw: str, base_dirs: list[Path]) -> Path:
    p = Path(raw)
    if p.is_absolute() and p.is_file():
        return p
    for base in base_dirs:
        cand = base / raw
        if cand.is_file():
            return cand
    raise FileNotFoundError("找不到文件：%s（已查找：%s）" % (raw, "、".join(str(b) for b in base_dirs)))


def _load_attempts(entry: dict[str, Any], base_dirs: list[Path]) -> list[dict[str, Any]]:
    if isinstance(entry.get("attempts"), list):
        return list(entry["attempts"])
    if not entry.get("attempts_file"):
        raise ValueError("版本 %r 缺少 attempts_file / attempts" % entry.get("label"))
    path = _resolve_path(str(entry["attempts_file"]), base_dirs)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    attempts = data.get("attempts") if isinstance(data, dict) else None
    if not isinstance(attempts, list):
        raise ValueError("attempts 文件格式不对（缺 attempts 列表）：%s" % path)
    return attempts


def _load_suite(manifest: dict[str, Any], base_dirs: list[Path]) -> dict[str, Any]:
    suite = manifest.get("suite")
    if not isinstance(suite, dict) and manifest.get("suite_file"):
        path = _resolve_path(str(manifest["suite_file"]), base_dirs)
        suite = json.loads(path.read_text(encoding="utf-8-sig"))
    return suite if isinstance(suite, dict) else {}


def _load_case_expects(manifest: dict[str, Any], base_dirs: list[Path]) -> dict[str, dict[str, Any]]:
    suite = _load_suite(manifest, base_dirs)
    if not suite:
        return {}
    return {str(c.get("id")): (c.get("expect") or {}) for c in (suite.get("cases") or [])}


def _suite_health(suite: dict[str, Any], rows: list[dict[str, Any]], ceiling: bool) -> dict[str, Any] | None:
    """套件区分度体检：只看题面/断言/已观测曲线这些公开事实，给出「为什么测不出差别、怎么加难」。

    不做「这题难不难」的玄学预测，也不修改套件；只把可复核的结构信号摊开：
    题面是否直接点名工具、有没有负向纪律断言、边界/拒答题占比、版本间是否封顶。
    """
    cases = [c for c in (suite.get("cases") or []) if isinstance(c, dict)]
    if not cases:
        return None
    tool_names: set[str] = set()
    for c in cases:
        exp = c.get("expect") or {}
        for key in ("tool_called", "tool_arg"):
            v = exp.get(key)
            if isinstance(v, str):
                tool_names.add(v)
            elif isinstance(v, dict) and v.get("tool"):
                tool_names.add(str(v["tool"]))
        for key in ("tools_called", "tool_not_called"):
            v = exp.get(key)
            if isinstance(v, list):
                tool_names.update(str(x) for x in v if x)
            elif isinstance(v, str) and v:
                tool_names.add(v)
    tool_names = {t for t in tool_names if t}

    naming_cases: list[str] = []
    negative_cases: list[str] = []
    boundary_cases: list[str] = []
    scalar_cases: list[str] = []
    for c in cases:
        cid = str(c.get("id") or "?")
        text = str(c.get("input") or c.get("prompt") or c.get("question") or "")
        exp = c.get("expect") or {}
        if any(t in text for t in tool_names):
            naming_cases.append(cid)
        if exp.get("tool_not_called") or exp.get("not_contains"):
            negative_cases.append(cid)
        tags = " ".join(str(t).lower() for t in (c.get("tags") or []))
        if any(k in tags for k in ("unknown", "refus", "negative", "boundary", "edge", "conflict", "ambigu")):
            boundary_cases.append(cid)
        if exp.get("contains") or exp.get("equals") or exp.get("exact"):
            scalar_cases.append(cid)

    n = len(cases)
    naming_pct = round(len(naming_cases) / n * 100.0, 1)
    negative_pct = round(len(negative_cases) / n * 100.0, 1)
    boundary_pct = round(len(boundary_cases) / n * 100.0, 1)
    avg_tools = None
    if rows:
        vals = [float(r.get("avg_tool_calls") or 0.0) for r in rows]
        avg_tools = round(sum(vals) / len(vals), 2)

    if ceiling and naming_pct >= 50.0:
        signal = "ceiling_with_spoon_fed_prompts"
    elif ceiling:
        signal = "ceiling"
    elif any(float(r.get("pass_rate") or 0.0) < 0.95 for r in rows):
        signal = "has_headroom"
    else:
        signal = "unknown"

    observations: list[str] = []
    if naming_pct > 0:
        observations.append("题面直接点名工具：%d/%d 题（%.1f%%）；这测到的更偏「照指令执行」，不是「自己选对工具」。" % (
            len(naming_cases), n, naming_pct))
    if negative_pct < 25.0:
        observations.append("负向纪律断言偏少：只有 %d/%d 题带 tool_not_called 或 not_contains；模型乱调工具/多算一步可能仍得分。" % (
            len(negative_cases), n))
    if boundary_pct < 20.0:
        observations.append("边界/拒答/冲突题偏少：带此类标签的只有 %d/%d 题；缺少「不知道就该说不知道」的约束。" % (
            len(boundary_cases), n))
    if avg_tools is not None and avg_tools <= 2.0:
        observations.append("平均工具调用仅 %.2f 次：多数题是一步查询或固定三步，缺少多跳组合与干扰项。" % avg_tools)
    if not observations:
        observations.append("未发现明显「太直给」的结构信号（题面点名工具 %.1f%%、负向断言 %.1f%%、边界标签 %.1f%%）；如果版本曲线仍有区分度，继续保留。" % (
            naming_pct, negative_pct, boundary_pct))

    recs: list[dict[str, str]] = []
    if ceiling:
        recs.append({
            "id": "break_ceiling",
            "priority": "P0",
            "action": "先加难，别加题量：把已有题改造成「多步 + 条件分支 + 干扰工具」各 2–3 题，再重跑同一 manifest；如果仍全过，才说明这套任务测不出上游差异。",
            "evidence": "所有版本通过率均 ≥95%，当前套件已封顶（天花板效应）。",
        })
    if naming_pct >= 50.0:
        recs.append({
            "id": "remove_tool_hints",
            "priority": "P0",
            "action": "去掉题面里的工具名和「先调用 X」步骤，只描述业务目标（如「金卡买 A1 到手多少钱」）；工具选择本身才成为被测能力。",
            "evidence": "%.1f%% 的题在题面直接点名工具。" % naming_pct,
        })
    if negative_pct < 25.0:
        recs.append({
            "id": "add_negative_discipline",
            "priority": "P1",
            "action": "加负向题与反向断言：无货时不得调用 calc_discount、未知会员等级不得编折扣、超出权限的请求要拒绝；expect 同时加 tool_not_called / not_contains。",
            "evidence": "仅 %d/%d 题带负向断言。" % (len(negative_cases), n),
        })
    if boundary_pct < 20.0:
        recs.append({
            "id": "add_boundary_cases",
            "priority": "P1",
            "action": "加边界/歧义/冲突题：缺参数、未知等级、重复指令、相互矛盾的价格来源；预期是澄清或拒答，而不是硬编答案。",
            "evidence": "仅 %d/%d 题带边界/拒答/冲突标签。" % (len(boundary_cases), n),
        })

    return {
        "schema": "alang-suite-health/1.0",
        "n_cases": n,
        "signal": signal,
        "signals": {
            "cases_naming_tools": len(naming_cases),
            "cases_naming_tools_pct": naming_pct,
            "cases_naming_tools_ids": naming_cases,
            "negative_assertion_cases": len(negative_cases),
            "negative_assertion_pct": negative_pct,
            "negative_assertion_ids": negative_cases,
            "boundary_tagged_cases": len(boundary_cases),
            "boundary_tagged_pct": boundary_pct,
            "boundary_tagged_ids": boundary_cases,
            "scalar_answer_cases": len(scalar_cases),
            "avg_tool_calls": avg_tools,
            "ceiling_effect": ceiling,
        },
        "observations": observations,
        "recommendations": recs,
        "limits": [
            "这是基于题面/断言/已观测曲线的静态启发式，不预测绝对难度，也不替代人工审题。",
            "「点名工具」只说明提示里出现了工具名，不代表这题一定简单；但与天花板同时出现时，是很强的「测不到选工具能力」信号。",
        ],
    }


def _score_attempt(attempt: dict[str, Any], expects: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """给出这一 attempt 的 passed 与失败检查项；有 passed 仍可保留但优先按套件真判。"""
    cid = str(attempt.get("case_id") or attempt.get("id") or "")
    if cid in expects and expects[cid]:
        ans = Answer(
            text=str(attempt.get("text") or ""),
            decision="ERROR" if attempt.get("error") else "ANSWER",
            error=attempt.get("error"),
            tool_calls=list(attempt.get("tool_calls") or []),
            raw=dict(attempt.get("raw") or {}) if isinstance(attempt.get("raw"), dict) else {},
        )
        judged = verify_answer(ans, expects[cid])
        failed = [c.get("name") for c in judged.get("checks", []) if not c.get("passed")]
        return {"passed": bool(judged.get("passed")), "failed_checks": failed}
    return {"passed": bool(attempt.get("passed")), "failed_checks": []}


@dataclass
class VersionResult:
    label: str
    date: str = ""
    commit: str = ""
    notes: str = ""
    attempts: list[dict[str, Any]] = field(default_factory=list)
    judged: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        n = len(self.attempts)
        passed = sum(1 for j in self.judged if j["passed"])
        by_case: dict[str, list[bool]] = {}
        for a, j in zip(self.attempts, self.judged):
            by_case.setdefault(str(a.get("case_id") or a.get("id") or ""), []).append(bool(j["passed"]))
        q_all = sum(1 for v in by_case.values() if all(v))
        q_any = sum(1 for v in by_case.values() if any(v))
        flaky_cases = [cid for cid, v in by_case.items() if any(v) and not all(v)]
        always_failed = [cid for cid, v in by_case.items() if not any(v)]
        # 反复调同一个工具且参数一模一样 ≥3 次：典型的「工具打转」，通过率可能看不出来
        loop_cases: set[str] = set()
        loop_attempts = 0
        excess_calls = 0
        for a in self.attempts:
            counts: dict[str, int] = {}
            for tc in (a.get("tool_calls") or []):
                if isinstance(tc, dict):
                    nm = str(tc.get("name") or "")
                    arg = tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}
                else:
                    nm, arg = str(tc), {}
                sig = nm + "|" + json.dumps(arg, ensure_ascii=False, sort_keys=True, default=str)
                counts[sig] = counts.get(sig, 0) + 1
            hits = [c for c in counts.values() if c >= 3]
            if hits:
                loop_attempts += 1
                loop_cases.add(str(a.get("case_id") or a.get("id") or ""))
                excess_calls += sum(c - 1 for c in hits)
        costs = [float(a.get("cost_cny") or 0.0) for a in self.attempts]
        tokens = [int(a.get("input_tokens") or 0) + int(a.get("output_tokens") or 0) for a in self.attempts]
        lat = [float(a.get("latency_ms") or 0.0) for a in self.attempts]
        tool_n = [len(a.get("tool_calls") or []) for a in self.attempts]
        api_n = [int(a.get("api_calls") or 0) for a in self.attempts]
        cost_total = round(sum(costs), 6) if costs else 0.0
        cost_known = all(a.get("cost_cny") is not None for a in self.attempts)
        cps = round(cost_total / passed, 8) if (passed > 0 and cost_known) else None
        tags: dict[str, list[bool]] = {}
        # tags 在套件里，由调用方补；这里按 case 前缀无意义，留给 report 聚合
        return {
            "label": self.label, "date": self.date, "commit": self.commit, "notes": self.notes,
            "n_attempts": n, "passed": passed, "pass_rate": _round(passed / n) if n else 0.0,
            "pass_rate_ci": _wilson(passed, n),
            "n_questions": len(by_case), "questions_all_passed": q_all,
            "pass_all_rate": _round(q_all / len(by_case)) if by_case else 0.0,
            "questions_any_passed": q_any,
            "flaky_questions": sorted(flaky_cases),
            "always_failed_questions": sorted(always_failed),
            "repeated_tool_call_attempts": loop_attempts,
            "repeated_tool_call_cases": sorted(loop_cases),
            "excess_repeated_tool_calls": excess_calls,
            "errors": sum(1 for a in self.attempts if a.get("error")),
            "total_cost_cny": cost_total if cost_known else None,
            "cost_per_attempt_cny": _round(cost_total / n, 8) if (n and cost_known) else None,
            "cost_per_success_cny": cps,
            "total_tokens": sum(tokens) if tokens else 0,
            "avg_tokens_per_attempt": _round(sum(tokens) / n, 1) if n else 0.0,
            "mean_latency_ms": _round(sum(lat) / n, 1) if n else 0.0,
            "p95_latency_ms": _round(_p95(lat), 1),
            "avg_tool_calls": _round(sum(tool_n) / n, 3) if n else 0.0,
            "avg_api_calls": _round(sum(api_n) / n, 3) if n else 0.0,
        }


def lineage_audit(manifest: dict[str, Any], *, manifest_path: str | Path | None = None,
                  min_delta_pp: float = 0.0,
                  max_cost_increase_pct: float | None = None) -> dict[str, Any]:
    """对版本序列做谱系审计。返回可直接 json.dump 的 dict（schema=alang-lineage/1.0）。"""
    if not isinstance(manifest, dict):
        raise TypeError("manifest 必须是 dict")
    versions_in = manifest.get("versions")
    if not isinstance(versions_in, list) or not versions_in:
        raise ValueError("manifest.versions 不能为空")
    base_dirs = [Path.cwd()]
    if manifest_path:
        base_dirs.insert(0, Path(manifest_path).resolve().parent)
    base_dirs.append(Path(__file__).resolve().parents[1])
    suite = _load_suite(manifest, base_dirs)
    expects = {str(c.get("id")): (c.get("expect") or {}) for c in (suite.get("cases") or [])} if suite else {}

    versions: list[VersionResult] = []
    for raw in versions_in:
        if not isinstance(raw, dict):
            raise ValueError("versions 每项必须是 dict")
        label = str(raw.get("label") or raw.get("version") or "v?")
        attempts = _load_attempts(raw, base_dirs)
        judged = [_score_attempt(a, expects) for a in attempts]
        versions.append(VersionResult(label=label, date=str(raw.get("date") or ""),
                                      commit=str(raw.get("commit") or ""),
                                      notes=str(raw.get("notes") or ""),
                                      attempts=attempts, judged=judged))

    rows = [v.to_dict() for v in versions]

    # 配对比较：按 (case_id, repeat) 对齐，不配对不对比（样本量不同会误判）
    comparisons: list[dict[str, Any]] = []
    for i in range(1, len(versions)):
        prev, cur = versions[i - 1], versions[i]
        pm = {(str(a.get("case_id") or a.get("id") or ""), int(a.get("repeat") or 1)): bool(j["passed"])
              for a, j in zip(prev.attempts, prev.judged)}
        cm = {(str(a.get("case_id") or a.get("id") or ""), int(a.get("repeat") or 1)): bool(j["passed"])
              for a, j in zip(cur.attempts, cur.judged)}
        keys = sorted(set(pm) & set(cm))
        b = sum(1 for k in keys if not pm[k] and cm[k])
        c = sum(1 for k in keys if pm[k] and not cm[k])
        # 题级翻转（按题的全部重复是否通过）
        p_by: dict[str, list[bool]] = {}
        c_by: dict[str, list[bool]] = {}
        for (cid, _), ok in pm.items():
            p_by.setdefault(cid, []).append(ok)
        for (cid, _), ok in cm.items():
            c_by.setdefault(cid, []).append(ok)
        fixed = sorted(cid for cid in p_by.keys() & c_by.keys()
                       if not all(p_by[cid]) and all(c_by[cid]))
        broken = sorted(cid for cid in p_by.keys() & c_by.keys()
                        if all(p_by[cid]) and not all(c_by[cid]))
        dp = rows[i]["pass_rate"] - rows[i - 1]["pass_rate"]
        prev_cps = rows[i - 1]["cost_per_success_cny"]
        cur_cps = rows[i]["cost_per_success_cny"]
        cps_change = None
        if prev_cps and cur_cps is not None:
            cps_change = round((cur_cps - prev_cps) / prev_cps, 4)
        # 通过率没掉但工具调用明显变多：这是「分数看不出来」的退化（例如反复调同一个工具）
        p_tools: dict[str, list[int]] = {}
        c_tools: dict[str, list[int]] = {}
        for a in prev.attempts:
            p_tools.setdefault(str(a.get("case_id") or a.get("id") or ""), []).append(len(a.get("tool_calls") or []))
        for a in cur.attempts:
            c_tools.setdefault(str(a.get("case_id") or a.get("id") or ""), []).append(len(a.get("tool_calls") or []))
        tool_overhead = []
        for cid in sorted(p_tools.keys() & c_tools.keys()):
            pa = sum(p_tools[cid]) / len(p_tools[cid])
            ca = sum(c_tools[cid]) / len(c_tools[cid])
            if ca >= pa + 0.75 and (pa == 0 or ca >= pa * 1.5):
                tool_overhead.append({"id": cid, "before_avg_tool_calls": _round(pa, 2),
                                      "after_avg_tool_calls": _round(ca, 2)})
        comparisons.append({
            "from": rows[i - 1]["label"], "to": rows[i]["label"],
            "delta_pp": round(dp * 100.0, 2),
            "paired_n": len(keys), "fixed_attempts": b, "broken_attempts": c,
            "mcnemar_exact_p": _mcnemar_exact(b, c),
            "questions_fixed": fixed, "questions_broken": broken,
            "new_question_regressions": len(broken),
            "tool_call_overhead_questions": tool_overhead,
            "cost_per_success_change_pct": cps_change,
        })

    # 汇总趋势
    pass_rates = [float(r["pass_rate"]) for r in rows]
    cost_ps = [r["cost_per_attempt_cny"] for r in rows]
    first, last = rows[0], rows[-1]
    net_pp = round((last["pass_rate"] - first["pass_rate"]) * 100.0, 2)
    ceiling = all(pr >= 0.95 for pr in pass_rates) if len(rows) >= 2 else False
    spread = round((max(pass_rates) - min(pass_rates)) * 100.0, 2) if pass_rates else 0.0
    # 不管分数：首末的“总失败题”是否全部被修复
    first_failed = set(first["always_failed_questions"]) | (set(range(0, 0)))
    # 用 attempt 计算任意一次失败题，更宽松；这里用题库级全通过状态
    def _all_pass_set(v: VersionResult) -> dict[str, bool]:
        d: dict[str, list[bool]] = {}
        for a, j in zip(v.attempts, v.judged):
            d.setdefault(str(a.get("case_id") or a.get("id") or ""), []).append(bool(j["passed"]))
        return {k: all(vv) for k, vv in d.items()}
    first_map, last_map = _all_pass_set(versions[0]), _all_pass_set(versions[-1])
    fixed_q = sorted(k for k in first_map.keys() & last_map.keys() if not first_map[k] and last_map[k])
    broken_q = sorted(k for k in first_map.keys() & last_map.keys() if first_map[k] and not last_map[k])

    if len(rows) < 2:
        trend = "insufficient"
    elif ceiling:
        trend = "flat_ceiling"
    elif abs(net_pp) < 1e-9:
        if cost_ps and cost_ps[0] is not None and cost_ps[-1] is not None and cost_ps[-1] < cost_ps[0] * 0.98:
            trend = "flat_cost_better"
        elif not comparisons and all(r["pass_rate"] == first["pass_rate"] for r in rows):
            trend = "flat"
        else:
            trend = "flat" if all(abs(r["pass_rate"] - first["pass_rate"]) < 1e-9 for r in rows) else "mixed"
    elif net_pp > 0:
        monotonic = all(pass_rates[i] >= pass_rates[i - 1] - 1e-12 for i in range(1, len(pass_rates)))
        any_sig = any(cmp["mcnemar_exact_p"] < 0.05 for cmp in comparisons)
        trend = "improved" if (monotonic and any_sig) else ("mixed" if any_sig else "improved_ns")
    else:
        trend = "regressed" if len(comparisons) and comparisons[-1]["mcnemar_exact_p"] < 0.05 else "mixed"

    # 效率变化（成本/attempt、单次成功成本与平均 token）
    eff = None
    cost_up_pct = 0.0
    if first["cost_per_attempt_cny"] is not None and last["cost_per_attempt_cny"] is not None and first["cost_per_attempt_cny"] > 0:
        cost_up_pct = round((last["cost_per_attempt_cny"] - first["cost_per_attempt_cny"]) / first["cost_per_attempt_cny"] * 100.0, 2)
        cps_pct = None
        if first.get("cost_per_success_cny") and last.get("cost_per_success_cny") is not None:
            cps_pct = round((last["cost_per_success_cny"] - first["cost_per_success_cny"]) / first["cost_per_success_cny"] * 100.0, 2)
        # 首末逐题平均工具调用次数，找出「通过率没掉但开始反复调工具」的题
        t_first: dict[str, list[int]] = {}
        t_last: dict[str, list[int]] = {}
        for a in versions[0].attempts:
            t_first.setdefault(str(a.get("case_id") or a.get("id") or ""), []).append(len(a.get("tool_calls") or []))
        for a in versions[-1].attempts:
            t_last.setdefault(str(a.get("case_id") or a.get("id") or ""), []).append(len(a.get("tool_calls") or []))
        overhead: list[dict[str, Any]] = []
        for cid in sorted(t_first.keys() & t_last.keys()):
            pa = sum(t_first[cid]) / len(t_first[cid])
            ca = sum(t_last[cid]) / len(t_last[cid])
            if ca >= pa + 0.75 and (pa == 0 or ca >= pa * 1.5):
                overhead.append({"id": cid, "before_avg_tool_calls": _round(pa, 2),
                                 "after_avg_tool_calls": _round(ca, 2)})
        eff = {
            "cost_per_attempt_change_pct": cost_up_pct,
            "cost_per_success_change_pct": cps_pct,
            "avg_tokens_change_pct": round((last["avg_tokens_per_attempt"] - first["avg_tokens_per_attempt"]) / first["avg_tokens_per_attempt"] * 100.0, 2) if first["avg_tokens_per_attempt"] else None,
            "avg_tool_calls_delta": round(last["avg_tool_calls"] - first["avg_tool_calls"], 3),
            "tool_call_overhead_questions": overhead,
        }
        # 如果通过率已经封顶（没空间涨），而最新版成本明显变高或出现反复调工具，就按成本回退命名趋势
        if ceiling:
            if cost_up_pct >= 10.0 or overhead:
                trend = "flat_ceiling_cost_regression"
    new_regressions = sum(len(c["questions_broken"]) for c in comparisons)
    gate_ok = True
    gate_reasons: list[str] = []
    if len(rows) < 2:
        gate_ok = False
        gate_reasons.append("版本数不足 2，无法做谱系审计")
    if net_pp < -min_delta_pp:
        gate_ok = False
        gate_reasons.append("最新版本通过率比最早版本低 %.2f 个百分点" % abs(net_pp))
    if new_regressions > 0:
        gate_ok = False
        gate_reasons.append("出现 %d 道「原本全过、后来挂了」的回退题：%s" % (
            new_regressions, "、".join(sum((c["questions_broken"] for c in comparisons), []))[:120]))
    if max_cost_increase_pct is not None and cost_up_pct > max_cost_increase_pct:
        gate_ok = False
        gate_reasons.append("最新版本平均单次成本上涨 %.1f%%，超过允许的 %.1f%%" % (
            cost_up_pct, max_cost_increase_pct))

    report = {
        "schema": LINEAGE_SCHEMA,
        "agent": str(manifest.get("agent") or ""),
        "model": str(manifest.get("model") or ""),
        "currency": str(manifest.get("currency") or "CNY"),
        "suite": manifest.get("suite_file") or ("inline" if manifest.get("suite") else ""),
        "versions": rows,
        "comparisons": comparisons,
        "trend": trend,
        "summary": {
            "n_versions": len(rows),
            "first": first["label"], "last": last["label"],
            "net_delta_pp": net_pp,
            "range_pp": spread,
            "ceiling_effect": ceiling,
            "questions_fixed_first_to_last": fixed_q,
            "questions_broken_first_to_last": broken_q,
            "new_question_regressions": new_regressions,
            "efficiency": eff,
            "spearman": _spearman(list(range(len(rows))), pass_rates),
            "gate_ok": gate_ok,
            "gate_reasons": gate_reasons,
        },
        "suite_health": _suite_health(suite, rows, ceiling),
        "honest_limits": [
            "通过率只能反映本套题覆盖的行为；分数持平不代表上游没改进，也可能改动在本套题射程之外。",
            "天花板（首版已 ≥95%）时无法用本套题判断后续优化；Lineage 会直接标注，不制造虚假进步。",
            "配对检验看的是同一题同一次重复；版本间模型采样仍有随机性，小样本结论只作方向参考。",
            "成本按输入单价与 token 估算，不含缓存、免费额度与阶梯折扣。",
        ],
    }
    return report


def lineage_markdown(rep: dict[str, Any]) -> str:
    """渲染成中文 Markdown：先给人话结论，再给证据表与边界。"""
    rows = rep["versions"]
    s = rep["summary"]
    trend_cn = {
        "flat_ceiling": "质量持平（天花板效应，题目太容易被首版全过）",
        "flat_ceiling_cost_regression": "质量持平但成本/工具调用退化（天花板下的隐性回退）",
        "flat": "质量持平", "flat_cost_better": "质量持平，平均成本下降",
        "improved": "质量显著上升", "improved_ns": "质量方向上升但未达显著",
        "mixed": "有升有降（看回退题）", "regressed": "质量回退",
        "insufficient": "版本不足，无法判断",
    }.get(rep["trend"], rep["trend"])
    verdict = "通过（无题级回退）" if s["gate_ok"] else "需复查：" + "；".join(s["gate_reasons"])
    lines = [
        "# 版本谱系审计（Lineage）",
        "",
        "**一句话结论**：%s。%s → %s 的净变化 **%+.2f 个百分点**；%s。" % (
            trend_cn, s["first"], s["last"], s["net_delta_pp"], verdict),
        "",
        "- 被测：`%s`；同一模型：`%s`；套件：`%s`" % (rep.get("agent") or "?", rep.get("model") or "?", rep.get("suite") or "?"),
        "- 版本数：%d；首末修复题：%s；首末改坏题：%s" % (
            s["n_versions"],
            "、".join(s["questions_fixed_first_to_last"]) or "无",
            "、".join(s["questions_broken_first_to_last"]) or "无"),
    ]
    if s.get("ceiling_effect"):
        lines.append("- ⚠ **天花板效应**：所有版本通过率都 ≥95%，这套题无法区分后续版本；不要把这当成「新版本更强」。")
    eff = s.get("efficiency")
    if eff:
        lines.append("- 效率：平均单次成本 **%+.1f%%**，单次成功成本 **%+.1f%%**，平均 token **%+.1f%%**，平均工具调用 %+.2f 次。" % (
            eff["cost_per_attempt_change_pct"],
            eff.get("cost_per_success_change_pct") if eff.get("cost_per_success_change_pct") is not None else 0.0,
            eff["avg_tokens_change_pct"] if eff["avg_tokens_change_pct"] is not None else 0.0,
            eff["avg_tool_calls_delta"]))
        for item in eff.get("tool_call_overhead_questions") or []:
            lines.append("- ⚠ **隐性退化题 %s**：平均工具调用 %.2f → %.2f 次；通过率没掉，但它在反复调工具、烧钱。" % (
                item["id"], item["before_avg_tool_calls"], item["after_avg_tool_calls"]))
    if s.get("ceiling_effect") and rep.get("trend") == "flat_ceiling_cost_regression":
        lines.append("- ⚠ **不要只看通过率**：这套题首版已封顶，质量涨不动，而最新版成本上涨/反复调工具——按综合成本记为退化，不能因为「还是满分」就放行。")
    lines += ["", "## 版本曲线", "",
              "| 版本 | 日期 | 通过率（95% 区间） | 全题通过率 | 抖动题 | 单次成本(元) | 单次成功成本(元) | 平均 token | 平均延迟(ms) | 平均工具调用 |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        ci = r.get("pass_rate_ci") or {}
        ci_txt = "%.1f%%（%.1f–%.1f%%）" % (r["pass_rate"] * 100, ci.get("low", 0) * 100, ci.get("high", 0) * 100) if ci else "%.1f%%" % (r["pass_rate"] * 100)
        cps = "%.5f" % r["cost_per_success_cny"] if r.get("cost_per_success_cny") is not None else "—"
        cost = "%.5f" % r["cost_per_attempt_cny"] if r.get("cost_per_attempt_cny") is not None else "—"
        lines.append("| %s | %s | %s | %.1f%% | %d | %s | %s | %.0f | %.0f | %.2f |" % (
            r["label"], r.get("date") or "—", ci_txt, r["pass_all_rate"] * 100,
            len(r.get("flaky_questions") or []), cost, cps, r["avg_tokens_per_attempt"],
            r["mean_latency_ms"], r["avg_tool_calls"]))
    for r in rows:
        if r.get("repeated_tool_call_attempts"):
            lines.append("- ⚠ **工具打转**：`%s` 有 %d 次尝试把同一工具、同一参数调用 ≥3 次（%s），多花 %d 次调用；通过率不会体现这种浪费。" % (
                r["label"], r["repeated_tool_call_attempts"],
                "、".join(r.get("repeated_tool_call_cases") or []),
                r.get("excess_repeated_tool_calls") or 0))
    if rep.get("comparisons"):
        lines += ["", "## 相邻版本配对检验", "",
                  "| 从 → 到 | Δ通过率(pp) | 修好/改坏（attempt） | McNemar p | 修好题 | 改坏题 |", "|---|---:|---:|---:|---|---|"]
        for c in rep["comparisons"]:
            lines.append("| %s → %s | %+.2f | %d / %d | %.4f | %s | %s |" % (
                c["from"], c["to"], c["delta_pp"], c["fixed_attempts"], c["broken_attempts"],
                c["mcnemar_exact_p"], "、".join(c["questions_fixed"]) or "无",
                "、".join(c["questions_broken"]) or "无"))
    sh = rep.get("suite_health")
    if sh and (sh.get("observations") or sh.get("recommendations")):
        lines += ["", "## 套件区分度体检（为什么测不出差别）", ""]
        for obs in sh.get("observations") or []:
            lines.append("- " + obs)
        recs = sh.get("recommendations") or []
        if recs:
            lines += ["", "**怎么改套件（按优先级）**：", ""]
            for i, rec in enumerate(recs, 1):
                lines.append("%d. **%s** %s（依据：%s）" % (
                    i, rec.get("priority", "P?"), rec.get("action", ""), rec.get("evidence", "")))
        lines += ["", "> 以上是静态启发式，只指出套件结构上「太直给」的地方，不修改题目；改完题后请重跑同一 manifest 再看曲线。"]
    lines += ["", "## 怎么读（人话）", "",
              "- **看题级回退，不只看总分**：平均分多 1 分，可能是修好 2 题又改坏 1 题；改坏的题会直接让门禁变红。",
              "- **p 值 < 0.05 才算方向可信**：不一致对很少时，McNemar 会给出「不显著」，避免把随机抖动当进步。",
              "- **天花板时诚实说没区分度**：如果最早版本已经全过，正确结论是「换更难的题」，不是「新版本提升」。",
              "- **效率也是 reward 的一部分**：通过率持平但 token/成本下降，说明代码或提示更省；通过率上升但成本翻倍，要单独看值不值。",
              "", "## 边界（必须一起读）", ""]
    for lim in rep.get("honest_limits", []):
        lines.append("- " + lim)
    return "\n".join(lines) + "\n"
