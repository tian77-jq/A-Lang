"""断言强度分级 —— 让榜单不敢把「自信胡说」送上冠军。

问题不是公式算错了，而是**断言太弱时公式依然给出满分**：

    expect = {"decision": "ANSWER", "no_error": True}

这条断言只检查「它答了」和「它没报错」。一个从不检索、满口编造、但语气笃定、
响应飞快的智能体，在这套断言下通过率 100%、错误率 0%、P95 最低——于是拿到
100.00 分排第一。真正按规则回答的客服只能排第四。这不是分数的 bug，是**证据不足
却给了满分**的 bug。

所以分数必须带上「证据强度」这个维度：

    tier=strong  证据可核验到具体内容（引用指向指定文档 / 工具参数精确匹配）  封顶 100
    tier=medium  有内容断言，或只有「计数型证据」（带了引用 / 调了工具）        封顶 88
    tier=weak    只有结构断言（答了 / 没报错 / 够快）                          封顶 72
    tier=none    没有断言，只剩性能                                            封顶 55

**为什么计数型证据不算 strong（v0.18.3 起）**

`citations_gte=1` 只数引用条数，`tool_count=1` 只数调用次数。它们证明的是
「带了出处」「调了工具」，不是「出处对」「参数对」。动物园实测给出反例：

- 假引用型智能体编造内容、挂一个不存在的 `doc#ghost-1998`，`citations_gte=1` 照样
  通过，还能拿榜首；
- 只数次数的 `tool_flow` 口径下，**工具参数错**的智能体通过率 100%。

把这两类归进 strong，等于允许「有出处记录」冒充「出处可核验」。v0.18.3 把它们
降到 medium（封顶 88、`quality_claimed=False`），并把升级路径写进 `advice`：
`citations_gte → citation_contains`、`tool_count → tool_arg`。

封顶不是惩罚被测者，而是**限制结论的强度**：弱断言下你只能得到「性能榜」，
不能对外宣称「质量榜」。榜面会明确写出这一点，JSON 里也有 `quality_claimed`。

同时内置断言预设，让用户一条参数就能把弱断言换成能挡住幻觉的口径：

    from alang import Leaderboard, ASSERTION_PRESETS
    Leaderboard(qs, expect=ASSERTION_PRESETS["qa_grounded"])

注意：`qa_grounded` 要求答案带引用（citations）。纯闲聊型智能体本身不产引用，
不该用这套预设——那属于选错口径，不是被测者的问题。预设只是模板，选哪套要看
业务是否真的要求出处；要能宣称质量，还得把引用核验到具体文档。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .agent import ASSERT_NAMES


def unknown_names(expect: dict[str, Any] | None) -> list[str]:
    """返回 expect 里引擎不认识的断言名（拼错/未实现）。

    v0.19.1 起引擎遇到这些名字会直接报错，但分类器仍需要一个显式入口，
    让「元评测」（alang assertions --suite）能在跑之前就把它们列出来。
    """
    return [str(k) for k in (expect or {}) if str(k) not in ASSERT_NAMES]

# --------------------------------------------------------------------------
# 断言分类
# --------------------------------------------------------------------------
#: 只证明「有响应、没报错、够快」，完全不看内容对错。幻觉型在这类断言下满分。
STRUCTURAL_CHECKS: frozenset[str] = frozenset({
    "decision", "intent", "blocked", "no_error", "latency_lt", "latency_ms",
    "error", "status", "ok",
})

#: 证明「答案里有指定的内容」。能挡住答非所问与张冠李戴，但挡不住「编得格式正确」。
CONTENT_CHECKS: frozenset[str] = frozenset({
    "text", "contains", "not_contains", "regex", "equals",
    "json_field", "length_gte", "length_lte",
})

#: **计数型证据**：只证明「带了出处」「调了工具」，不证明出处对、参数对。
#: 伪造引用能过 `citations_gte`，参数错的调用能过 `tool_count`——因此不足以称质量。
COUNTED_EVIDENCE_CHECKS: frozenset[str] = frozenset({
    "has_citation", "citations_gte",
    "tool_called", "tool_not_called", "tool_count",
})

#: **可核验证据**：断言能落到具体内容上——引用必须指向指定文档、工具参数必须
#: 精确匹配、调用链路顺序可查。这是唯一撑得起「质量榜」的口径。
VERIFIABLE_EVIDENCE_CHECKS: frozenset[str] = frozenset({
    "citation_contains", "citation_exists", "citation_supports",
    "tool_arg", "tool_chain", "tool_error",
})

#: 两者的并集（兼容旧代码里的引用）。
GROUNDED_CHECKS: frozenset[str] = COUNTED_EVIDENCE_CHECKS | VERIFIABLE_EVIDENCE_CHECKS

#: 各档位的分数上限与一句话结论
TIER_CAP: dict[str, float] = {"none": 55.0, "weak": 72.0, "medium": 88.0, "strong": 100.0}
TIER_LABEL: dict[str, str] = {
    "none": "无断言",
    "weak": "弱断言（结构）",
    "medium": "中断言（内容或计数证据）",
    "strong": "强断言（可核验证据）",
}
TIER_VERDICT: dict[str, str] = {
    "none": "性能榜：只测吞吐与稳定性，不构成任何质量结论",
    "weak": "性能榜：断言只看「答了没、错没错」，幻觉型同样满分，不能当质量榜",
    "medium": ("正确性/出处检索榜：有内容匹配或出处记录，但出处内容未核验——"
               "伪造引用、参数写错的调用同样能通过，不能当质量榜"),
    "strong": "质量榜：引用指向具体文档或工具参数精确匹配，可反查，能压低幻觉得分",
}


@dataclass
class Coverage:
    """一次断言配置的强度评估结果。"""

    tier: str = "none"
    cap: float = TIER_CAP["none"]
    checks: list[str] = field(default_factory=list)
    structural: list[str] = field(default_factory=list)
    content: list[str] = field(default_factory=list)
    counted: list[str] = field(default_factory=list)
    verifiable: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    @property
    def grounded(self) -> list[str]:
        """所有与出处/工具相关的断言（计数型 + 可核验型）。"""
        return self.counted + self.verifiable

    @property
    def label(self) -> str:
        return TIER_LABEL.get(self.tier, self.tier)

    @property
    def verdict(self) -> str:
        return TIER_VERDICT.get(self.tier, "")

    @property
    def quality_claimed(self) -> bool:
        """只有可核验证据才允许对外宣称「质量」。"""
        return self.tier == "strong"

    @property
    def advice(self) -> str:
        """给用户的可执行建议（不是空话）。"""
        if self.unknown:
            return ("这些断言名引擎不认识、不会判分：%s。先对齐拼写，否则等同于没写断言。"
                    % "、".join(self.unknown))
        if self.tier == "strong":
            return "断言含可核验证据，可用于质量结论。"
        if self.tier == "medium":
            if self.counted and not self.verifiable:
                return ("当前只有计数型证据（带了引用/调了工具），挡不住伪造引用与错参数。"
                        "把 citations_gte 换成 citation_contains（指出具体文档编号），"
                        "或给 tool_count 补 tool_arg（参数精确匹配），才能宣称质量。")
            return ("补一条可核验证据：citation_contains（引用指到具体文档）"
                    "或 tool_arg（工具参数精确匹配），把「内容对/有出处」升级成「出处可核验」。")
        if self.tier == "weak":
            return ("当前断言挡不住幻觉。加内容断言（contains=原文）或可核验证据"
                    "（citation_contains=\"doc#<id>\" / tool_arg），不要停在只数条数的口径上。")
        return ("没有断言时分数只反映速度与稳定性。至少加 {\"decision\": \"ANSWER\", "
                "\"no_error\": true, \"citation_contains\": \"doc#<id>\"}。")

    def to_dict(self) -> dict[str, Any]:
        return {"tier": self.tier, "label": self.label, "cap": self.cap,
                "verdict": self.verdict, "quality_claimed": self.quality_claimed,
                "checks": self.checks, "structural": self.structural,
                "content": self.content, "counted": self.counted,
                "verifiable": self.verifiable, "grounded": self.grounded,
                "unknown": self.unknown, "advice": self.advice}


def classify(expect: dict[str, Any] | None) -> Coverage:
    """按断言名分级。未知名字归 weak（判不了，就不能支撑结论），并记入 unknown。

    分档顺序（取能支撑的最高档）：
    可核验证据 → strong；内容断言或计数型证据 → medium；仅结构断言或未知断言 → weak。

    注意：v0.19.1 起套件引擎遇到未知断言名会直接报错，不会「照跑给满分」；
    分类器把未知归 weak 是同一立场的另一半——两边都不替未知断言背书。
    """
    cov = Coverage()
    if not expect:
        return cov

    for name in expect:
        key = str(name)
        cov.checks.append(key)
        if key in VERIFIABLE_EVIDENCE_CHECKS:
            cov.verifiable.append(key)
        elif key in COUNTED_EVIDENCE_CHECKS:
            cov.counted.append(key)
        elif key in CONTENT_CHECKS:
            cov.content.append(key)
        elif key in STRUCTURAL_CHECKS:
            cov.structural.append(key)
        else:
            cov.unknown.append(key)

    if cov.verifiable:
        cov.tier = "strong"
    elif cov.counted or cov.content:
        cov.tier = "medium"
    elif cov.structural or cov.unknown:
        cov.tier = "weak"
    cov.cap = TIER_CAP[cov.tier]
    return cov


def cap_for(expect: dict[str, Any] | None) -> float:
    """便捷函数：只取封顶值（leaderboard 内部用）。"""
    return classify(expect).cap


# --------------------------------------------------------------------------
# 内置断言预设
# --------------------------------------------------------------------------
#: 可直接传给 `Leaderboard(..., expect=...)` 或 `press(..., expect=...)`。
#: 这些是**模板**：选哪套取决于业务是否真的要求引用/工具轨迹。
ASSERTION_PRESETS: dict[str, dict[str, Any]] = {
    # 知识库问答：必须带至少 1 条引用，否则视为无出处。
    # 注意：只数条数 → medium（封顶 88）。要宣称质量，补 citation_contains。
    "qa_grounded": {"decision": "ANSWER", "no_error": True, "citations_gte": 1},
    # 同上的语义化别名，明确「只数条数」的边界
    "qa_counted": {"decision": "ANSWER", "no_error": True, "citations_gte": 1},
    # 有引用即可（只要非空，不强制条数）→ 仍是计数型，medium
    "qa_cited": {"decision": "ANSWER", "no_error": True, "has_citation": True},
    # 工具型智能体：必须真的调过工具，不能只在嘴上说。
    # 只数次数 → medium；要看参数就 preset("tool_flow", tool_arg={"mode": "exact", ...})
    "tool_flow": {"no_error": True, "tool_count": 1},
    # 明确标注为弱断言：只想要性能数字时用它，榜面会打上「性能榜」
    "structure_only": {"decision": "ANSWER", "no_error": True},
}


def preset(name: str, **overrides: Any) -> dict[str, Any]:
    """取预设并覆盖个别字段（例如给 tool_flow 补上具体工具名）。"""
    if name not in ASSERTION_PRESETS:
        raise KeyError("未知断言预设 %r，可用：%s"
                       % (name, ", ".join(sorted(ASSERTION_PRESETS))))
    out = dict(ASSERTION_PRESETS[name])
    out.update(overrides)
    return out
