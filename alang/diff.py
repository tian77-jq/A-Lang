"""两次评测结果的回归对比（diff）—— CI 门禁的另一半。

为什么单独一个模块：
    0.19.6 给了「这一次达不达标」（thresholds）和「CI 能不能看见」（JUnit），
    但 CI 真正要拦的是另一件事：**这次比上次差了吗**。没有基线对比，
    通过率 92% 到底是「一直如此」还是「昨天 99%」，只有人记得。

    借 promptfoo `--diff` 的思路，但把它的两个坑补上：
    1. 先比套件指纹——名字相同、内容不同（这个项目已经吃过一次亏）就直接判不可比，
       不产出「回归 3 条」这种建立在两份不同题上的结论；
    2. 结论按置信区间判读——小样本下 80%→60% 可能纯属抽样抖动，报告必须写明
       「区间重叠，差异未超出采样噪声」，而不是让 CI 天天红。

退出码约定（与 eval 的 0/1/2/3 并列）：
    4 = 两份结果不可比（套件内容不同）
    5 = 有回归（基线通过、候选失败）
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DIFF_SCHEMA = "diff/1"


def _fields(rep: Any) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """RunResult 或 result.json 内容 → (meta, metrics, cases)。"""
    if isinstance(rep, dict):
        meta = rep.get("meta") or {}
        metrics = rep.get("metrics") or {}
        cases = rep.get("cases") or []
    else:
        meta = getattr(rep, "meta", None) or {}
        metrics = getattr(rep, "metrics", None) or {}
        cases = getattr(rep, "cases", None) or []
    if hasattr(meta, "to_dict"):
        meta = meta.to_dict()
    return dict(meta), dict(metrics), list(cases)


def load_result(path: str | Path) -> dict[str, Any]:
    """读一份 result.json（或 RunResult.to_dict() 的输出）。"""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _check_reason(row: dict[str, Any], limit: int = 160) -> str:
    """候选侧一条用例为什么没通过。没有失败断言时给出 decision/error，不写「-」。"""
    bad = [c for c in (row.get("checks") or []) if not c.get("passed")]
    parts = ["%s 期望=%r 实际=%r" % (c.get("name"), c.get("expected"), c.get("actual"))
             for c in bad]
    if parts:
        return "；".join(parts)[:limit]
    if row.get("error"):
        return str(row["error"])[:limit]
    decision = str(row.get("decision") or "")
    return ("未通过（decision=%s，无失败断言明细）" % decision) if decision else "未通过（无明细）"


def _overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """两个 Wilson 区间是否重叠：重叠即「差异没超出采样噪声」。"""
    if not (a.get("n") and b.get("n")):
        return True
    return a["low"] <= b["high"] and b["low"] <= a["high"]


@dataclass
class DiffReport:
    base_run: str = ""
    cand_run: str = ""
    base_suite: str = ""
    cand_suite: str = ""
    comparable: bool = True
    reason: str = ""
    fixed: list[str] = field(default_factory=list)
    broken: list[str] = field(default_factory=list)
    still_failed: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    # 同一用例 id 的 input / 断言期望（或 weight）发生变化：两次运行测的不是同一件事，
    # 不参与 fixed/broken/still_failed 判定，也不计入配对通过率变化。
    changed: list[str] = field(default_factory=list)
    still_passed: int = 0
    base_pass_rate: float = 0.0
    cand_pass_rate: float = 0.0
    base_ci: dict[str, Any] = field(default_factory=dict)
    cand_ci: dict[str, Any] = field(default_factory=dict)
    ci_overlap: bool = True
    # 仅当存在 changed 时给出：排除定义变化/新增/删除后的同题配对通过率，
    # 避免旧题改了期望值后 headline 通过率差被误读成模型退步。
    paired_base_pass_rate: float | None = None
    paired_cand_pass_rate: float | None = None
    paired_pass_rate_delta: float | None = None
    details: dict[str, str] = field(default_factory=dict)
    # 失败模式（失败断言名组合）跨运行变化：从用例的 failure.pattern 聚合，
    # 老结果没有 failure 字段时回退到失败 checks 的断言名。用于回答「这次补丁
    # 是消灭了某类失败，还是只换了个用例暴露同一种失败」。
    base_failure_patterns: dict[str, int] = field(default_factory=dict)
    cand_failure_patterns: dict[str, int] = field(default_factory=dict)
    failure_pattern_delta: list[dict[str, Any]] = field(default_factory=list)
    resolved_failure_patterns: list[str] = field(default_factory=list)
    persisting_failure_patterns: list[str] = field(default_factory=list)
    new_failure_patterns: list[str] = field(default_factory=list)

    @property
    def regressed(self) -> bool:
        return bool(self.broken)

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["schema"] = DIFF_SCHEMA
        d["regressed"] = self.regressed
        return d

    # ---- 人看的版本 ----
    def to_markdown(self) -> str:
        lines = self._md_head() + self._md_sections()
        return "\n".join(lines).rstrip() + "\n"

    def _verdict(self) -> str:
        if self.regressed:
            return "**有回归：%d 条基线通过、候选失败**" % len(self.broken)
        if not self.comparable:
            return "不可比，不产出回归结论"
        extra = "；另有 %d 条用例定义变化未计入配对" % len(self.changed) if self.changed else ""
        if self.fixed:
            return "无回归；修复 %d 条%s" % (len(self.fixed), extra)
        if self.changed:
            return "无回归、无修复；%d 条用例定义变化未计入配对" % len(self.changed)
        return "无回归、无修复（通过集合未变）"

    def _md_head(self) -> list[str]:
        lines = ["# 评测回归对比", "",
                 "- **基线**：%s（run %s）" % (self.base_suite or "-", self.base_run or "-"),
                 "- **候选**：%s（run %s）" % (self.cand_suite or "-", self.cand_run or "-"),
                 "- **可比性**：%s" % ("可比" if self.comparable else "不可比 —— " + self.reason),
                 "- **通过率**：%s" % self._rate_line(),
                 "- **结论**：%s" % self._verdict()]
        if self.paired_pass_rate_delta is not None:
            lines.append("- **配对通过率**：%.1f%% → %.1f%%（%+.1f%%，排除定义变化/新增/删除，仅可比同题）"
                         % (self.paired_base_pass_rate * 100,
                            self.paired_cand_pass_rate * 100,
                            self.paired_pass_rate_delta * 100))
        if self.regressed and self.ci_overlap:
            # 两个信号不冲突：总体差异可能是抖动，但「同一道题上次过、这次挂」是确定的。
            lines.append("- **注意**：总体通过率差异落在采样噪声内，但逐用例回归是确定的"
                         "（同一道题基线通过、候选失败），不能当作抖动放过。")
        lines += ["- **计数**：回归 %d / 修复 %d / 仍失败 %d / 仍通过 %d / 新增 %d / 删除 %d / 定义变化 %d"
                  % (len(self.broken), len(self.fixed), len(self.still_failed),
                     self.still_passed, len(self.added), len(self.removed),
                     len(self.changed)), ""]
        return lines

    def _md_sections(self) -> list[str]:
        out: list[str] = []
        if self.broken:
            out += ["## 新失败（回归）", ""]
            out += ["- `%s`：%s" % (cid, self.details.get(cid) or "-") for cid in self.broken]
            out.append("")
        if self.fixed:
            out += ["## 已修复", ""] + ["- `%s`" % cid for cid in self.fixed] + [""]
        if self.still_failed:
            out += ["## 仍失败（不是本次引入的）", ""]
            out += ["- `%s`：%s" % (cid, self.details.get(cid) or "-")
                    for cid in self.still_failed]
            out.append("")
        if self.added or self.removed:
            out += ["## 用例集合变化", ""]
            if self.added:
                out.append("- 新增：%s" % "、".join("`%s`" % x for x in self.added))
            if self.removed:
                out.append("- 删除：%s" % "、".join("`%s`" % x for x in self.removed))
            out.append("")
        if self.changed:
            out += ["## 用例定义变化（不参与回归判定）", ""]
            out += ["- `%s`：input / 断言期望发生变化，两次运行测的不是同一件事"
                    % cid for cid in self.changed]
            out.append("")
        if self.failure_pattern_delta or self.persisting_failure_patterns:
            out += ["## 失败模式变化", ""]
            if self.failure_pattern_delta:
                out += ["| 失败模式 | 基线用例数 | 候选用例数 | 变化 |",
                        "|---|---:|---:|---:|"]
                for row in self.failure_pattern_delta:
                    delta = row["cand"] - row["base"]
                    sign = "%+d" % delta if delta else "0"
                    out.append("| %s | %d | %d | %s |" % (
                        row["pattern"], row["base"], row["cand"], sign))
            if self.resolved_failure_patterns:
                out.append("")
                out.append("- 已消除模式：%s" % "、".join(
                    "`%s`" % x for x in self.resolved_failure_patterns))
            if self.new_failure_patterns:
                out.append("")
                out.append("- 新增模式：%s" % "、".join(
                    "`%s`" % x for x in self.new_failure_patterns))
            if self.persisting_failure_patterns:
                out.append("")
                out.append("- 仍存在模式：%s" % "、".join(
                    "`%s`" % x for x in self.persisting_failure_patterns))
            out.append("")
        return out

    def _rate_line(self) -> str:
        lb = self.base_ci.get("low")
        lc = self.cand_ci.get("low")
        rng = ""
        if lb is not None and lc is not None:
            rng = "（区间 %.1f–%.1f%% → %.1f–%.1f%%，%s）" % (
                lb * 100, self.base_ci["high"] * 100, lc * 100, self.cand_ci["high"] * 100,
                "重叠，差异未超出采样噪声" if self.ci_overlap else "不重叠")
        return "%.1f%% → %.1f%%%s" % (self.base_pass_rate * 100,
                                      self.cand_pass_rate * 100, rng)


def _comparability(bm: dict[str, Any], cm: dict[str, Any],
                   rep: DiffReport) -> None:
    """先判「能不能比」：题不一样时的回归结论是噪声，不是发现。"""
    fb, fc = bm.get("suite_fingerprint"), cm.get("suite_fingerprint")
    if fb and fc and fb != fc:
        rep.comparable = False
        rep.reason = "套件内容指纹不同（%s vs %s），两次跑的不是同一份题" % (fb, fc)
    elif bm.get("suite_id") != cm.get("suite_id"):
        rep.comparable = False
        rep.reason = "套件 id 不同（%s vs %s）" % (bm.get("suite_id"), cm.get("suite_id"))


def _canon(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _check_signature(case: dict[str, Any]) -> str | None:
    """各断言的 (name, expected) 指纹；忽略实际输出与运行时合成项。"""
    checks = []
    for c in case.get("checks") or []:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "?")
        if name.startswith("<"):
            continue  # <no_checks> / <decision_enum> 等运行时合成项
        checks.append([name, c.get("expected")])
    if not checks:
        return None
    checks.sort(key=lambda x: (x[0], _canon(x[1])))
    return _canon(checks)


def _case_changed(base: dict[str, Any], cand: dict[str, Any]) -> bool:
    """只比较两边都提供的定义字段，兼容缺少 checks/weight 的老结果。"""
    if "input" in base and "input" in cand and base.get("input") != cand.get("input"):
        return True
    sb, sc = _check_signature(base), _check_signature(cand)
    if sb is not None and sc is not None and sb != sc:
        return True
    if "weight" in base and "weight" in cand and base.get("weight") != cand.get("weight"):
        return True
    return False


def _case_sets(bcases: list[dict[str, Any]], ccases: list[dict[str, Any]],
               rep: DiffReport) -> None:
    """按用例 id 求交集与差集：修复、回归、定义变化、老问题、新增、删除。"""
    bmap = {str(c.get("id")): c for c in bcases}
    cmap = {str(c.get("id")): c for c in ccases}
    rep.details = {str(c.get("id")): _check_reason(c) for c in ccases if not c.get("passed")}
    common = [i for i in bmap if i in cmap]
    rep.changed = [i for i in common if _case_changed(bmap[i], cmap[i])]
    changed = set(rep.changed)
    paired = [i for i in common if i not in changed]
    rep.fixed = [i for i in paired if not bmap[i].get("passed") and cmap[i].get("passed")]
    rep.broken = [i for i in paired if bmap[i].get("passed") and not cmap[i].get("passed")]
    rep.still_failed = [i for i in paired
                        if not bmap[i].get("passed") and not cmap[i].get("passed")]
    rep.still_passed = sum(1 for i in paired
                           if bmap[i].get("passed") and cmap[i].get("passed"))
    rep.added = [i for i in cmap if i not in bmap]
    rep.removed = [i for i in bmap if i not in cmap]
    if rep.changed and paired:
        n = len(paired)
        bp = sum(1 for i in paired if bmap[i].get("passed"))
        cp = sum(1 for i in paired if cmap[i].get("passed"))
        rep.paired_base_pass_rate = bp / n
        rep.paired_cand_pass_rate = cp / n
        rep.paired_pass_rate_delta = (cp - bp) / n


def _case_failure_pattern(case: dict[str, Any]) -> str | None:
    """取一条失败用例的失败模式；老结果无 failure 字段时按失败 checks 回退。"""
    if case.get("passed"):
        return None
    f = case.get("failure")
    if isinstance(f, dict) and f.get("pattern"):
        return str(f["pattern"])
    names = sorted({str(c.get("name") or "?")
                    for c in case.get("checks") or [] if not c.get("passed")})
    if names:
        return "+".join(names)
    if case.get("error"):
        return "<backend_error>"
    return "<unlabeled>"


def _failure_pattern_counts(cases: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for case in cases:
        pat = _case_failure_pattern(case)
        if pat is not None:
            counts[pat] = counts.get(pat, 0) + 1
    return counts


def _failure_pattern_sets(base_cases: list[dict[str, Any]],
                          cand_cases: list[dict[str, Any]],
                          rep: DiffReport) -> None:
    base = _failure_pattern_counts(base_cases)
    cand = _failure_pattern_counts(cand_cases)
    rep.base_failure_patterns = dict(sorted(base.items()))
    rep.cand_failure_patterns = dict(sorted(cand.items()))
    delta = []
    for pat in sorted(set(base) | set(cand)):
        b, c = base.get(pat, 0), cand.get(pat, 0)
        if b == c:
            continue
        delta.append({"pattern": pat, "base": b, "cand": c, "delta": c - b})
    rep.failure_pattern_delta = delta
    rep.resolved_failure_patterns = sorted(
        p for p in base if base[p] > 0 and cand.get(p, 0) == 0)
    rep.persisting_failure_patterns = sorted(
        p for p in base if base.get(p, 0) > 0 and cand.get(p, 0) > 0)
    rep.new_failure_patterns = sorted(
        p for p in cand if base.get(p, 0) == 0 and cand.get(p, 0) > 0)


def diff_runs(base: Any, cand: Any) -> DiffReport:
    """对比两次结果：谁修好了、谁被改坏了、哪些是老问题。"""
    bm, bmet, bcases = _fields(base)
    cm, cmet, ccases = _fields(cand)
    rep = DiffReport(
        base_run=str(bm.get("run_id") or ""), cand_run=str(cm.get("run_id") or ""),
        base_suite="%s v%s" % (bm.get("suite_id") or "?", bm.get("suite_version") or "?"),
        cand_suite="%s v%s" % (cm.get("suite_id") or "?", cm.get("suite_version") or "?"),
        base_pass_rate=float(bmet.get("pass_rate") or 0.0),
        cand_pass_rate=float(cmet.get("pass_rate") or 0.0),
        base_ci=bmet.get("pass_rate_ci") or {}, cand_ci=cmet.get("pass_rate_ci") or {})
    _comparability(bm, cm, rep)
    rep.ci_overlap = _overlap(rep.base_ci, rep.cand_ci)
    _case_sets(bcases, ccases, rep)
    _failure_pattern_sets(bcases, ccases, rep)
    return rep
