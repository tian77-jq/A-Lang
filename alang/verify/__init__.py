# -*- coding: utf-8 -*-
"""断言强度：L0-L5 阶梯、逐题评分、变异审计。

这一层补的是 A-Lang 0.19 的 `assertions` 分档（none/weak/medium/strong）没有回答
的三个问题：

1. 这条断言在**语义上**算第几级（L0 活性 → L5 独立复核）；
2. 这一级的**分辨力**有多强（14 个变异体跑出来的 MS / Det / RV）；
3. 一个分数里有多少学分**没有被验证**（PI 与 pass-only 口径）。

与既有模块的关系：`alang.assertions` 判"能不能宣称质量"，本模块判"你的断言
相当于哪一级、这一级抓得住什么"。两者不冲突，`level_of()` 负责把前者翻译成
后者。

    from alang.verify import check, per_item_check, run_audit, level_of

    check(item, answer, "L5")      # 单题单级
    per_item_check(item, answer)   # 逐题评分（PI）
    run_audit()                    # 14 变异体 × 38 题 × 7 个 oracle 设置 × 20 次，约 3 秒
    level_of({"decision": "ANSWER", "citation_contains": "doc#7"})   # -> "L4"
"""
from __future__ import annotations

from .audit import CALIBRATED, GOLD, format_report, per_item_check, run_audit
from .items import ITEMS
from .ladder import LEVEL_NAMES, LEVELS, check, score_panel
from .zoo import MUTANTS

__all__ = [
    "LEVELS", "LEVEL_NAMES", "check", "score_panel", "ITEMS", "MUTANTS",
    "run_audit", "per_item_check", "format_report", "GOLD", "CALIBRATED",
    "level_of", "pass_only_score",
]

_TIER_LEVEL = {"none": "L0", "weak": "L1", "medium": "L3", "strong": "L4"}


def level_of(expect: dict | None) -> dict:
    """把一套 A-Lang 断言翻译成阶梯上的一级，并说明为什么。

    映射不是拍脑袋：它按"这条断言能不能看出某类缺陷"来定。
    只查 decision / no_error 的，看不出任何内容错误 → L1；
    有 contains 但不管出处，能看出错值、看不出编引用 → L3；
    有 citation_contains（指到具体文档）→ L4；
    有 verify_code / tool_arg（可执行复核、参数精确匹配）→ L5。
    """
    from ..assertions import classify

    cov = classify(expect)
    lvl = _TIER_LEVEL.get(cov.tier, "L0")
    why = "按 assertions.tier=%s 映射" % cov.tier

    names = set(cov.verifiable) | set(cov.checks)
    if {"verify_code", "verify"} & names:
        lvl, why = "L5", "含可执行复核/参数精确匹配断言"
    elif {"citation_contains"} & names:
        lvl, why = "L4", "含指向具体文档的引用断言"
    elif {"contains", "equals", "numeric_eq"} & names and lvl in ("L0", "L1"):
        lvl, why = "L3", "含内容断言但没有出处断言"

    return {"level": lvl, "name": LEVEL_NAMES[lvl], "why": why,
            "tier": cov.tier, "cap": cov.cap,
            "quality_claimed": cov.quality_claimed,
            "advice": cov.advice}


def pass_only_score(pass_rate: float, error_rate: float = 0.0) -> float:
    """论文表 5 的口径：S = 100p。

    只取通过率，不加 20 点垫底分、不加面板相对延迟项，也不再乘 (1-e)^2。
    error_rate 参数仅为兼容旧调用保留，不参与计算；论文的 pass-only 表
    就是 100p，Flaky 的 0.72 直接对应 72.00，而不是再被错误率二次惩罚。
    """
    return round(100.0 * max(0.0, pass_rate), 2)

