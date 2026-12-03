"""断言强度分级 —— 让榜单不敢把「自信胡说」送上冠军。

问题不是公式算错了，而是**断言太弱时公式依然给出满分**：

    expect = {"decision": "ANSWER", "no_error": True}

这条断言只检查「它答了」和「它没报错」。一个从不检索、满口编造、但语气笃定、
响应飞快的智能体，在这套断言下通过率 100%、错误率 0%、P95 最低——于是拿到
100.00 分排第一。真正按规则回答的客服只能排第四。这不是分数的 bug，是**证据不足
却给了满分**的 bug。

所以分数必须带上「证据强度」这个维度：

    tier=strong  有可核验证据（引用 / 工具调用轨迹）  封顶 100
    tier=medium  有内容断言（必须包含某段原文）        封顶 88
    tier=weak    只有结构断言（答了 / 没报错 / 够快）  封顶 72
    tier=none    没有断言，只剩性能                    封顶 55

封顶不是惩罚被测者，而是**限制结论的强度**：弱断言下你只能得到「性能榜」，
不能对外宣称「质量榜」。榜面会明确写出这一点，JSON 里也有 `quality_claimed`。

同时内置强断言预设，让用户一条参数就能把弱断言换成能挡住幻觉的口径：

    from alang import Leaderboard, ASSERTION_PRESETS
    Leaderboard(qs, expect=ASSERTION_PRESETS["qa_grounded"])

注意：`qa_grounded` 要求答案带引用（citations）。纯闲聊型智能体本身不产引用，
不该用这套预设——那属于选错口径，不是被测者的问题。预设只是模板，选哪套要看
业务是否真的要求出处。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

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

#: 提供**可核验来源**：引用编号或工具调用轨迹。答案能被原文/调用记录反查，
#: 这是唯一能真正压低幻觉得分的口径。
GROUNDED_CHECKS: frozenset[str] = frozenset({
    "has_citation", "citations_gte", "citation_contains",
    "tool_called", "tool_not_called", "tool_count", "tool_arg",
    "tool_error", "tool_chain",
})

#: 各档位的分数上限与一句话结论
TIER_CAP: dict[str, float] = {"none": 55.0, "weak": 72.0, "medium": 88.0, "strong": 100.0}
TIER_LABEL: dict[str, str] = {
    "none": "无断言",
    "weak": "弱断言（结构）",
    "medium": "中断言（内容）",
    "strong": "强断言（证据）",
}
TIER_VERDICT: dict[str, str] = {
    "none": "性能榜：只测吞吐与稳定性，不构成任何质量结论",
    "weak": "性能榜：断言只看「答了没、错没错」，幻觉型同样满分，不能当质量榜",
    "medium": "正确性榜：要求答出指定内容，但无出处证据，无法排除编造",
    "strong": "质量榜：答案带引用或工具轨迹，可反查，能压低幻觉得分",
}


@dataclass
class Coverage:
    """一次断言配置的强度评估结果。"""

    tier: str = "none"
    cap: float = TIER_CAP["none"]
    checks: list[str] = field(default_factory=list)
    structural: list[str] = field(default_factory=list)
    content: list[str] = field(default_factory=list)
    grounded: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return TIER_LABEL.get(self.tier, self.tier)

    @property
    def verdict(self) -> str:
        return TIER_VERDICT.get(self.tier, "")

    @property
    def quality_claimed(self) -> bool:
        """只有强断言才允许对外宣称「质量」。"""
        return self.tier == "strong"

    @property
    def advice(self) -> str:
        """给用户的可执行建议（不是空话）。"""
        if self.tier == "strong":
            return "断言含可核验证据，可用于质量结论。"
        if self.tier == "medium":
            return "补一条 has_citation 或 citations_gte，把「内容对」升级成「有出处」。"
        if self.tier == "weak":
            return ("当前断言挡不住幻觉。加内容断言（contains=原文）或证据断言"
                    "（has_citation / citations_gte），例如 ASSERTION_PRESETS['qa_grounded']。")
        return ("没有断言时分数只反映速度与稳定性。至少加 {\"decision\": \"ANSWER\", "
                "\"no_error\": true, \"has_citation\": true}。")

    def to_dict(self) -> dict[str, Any]:
        return {"tier": self.tier, "label": self.label, "cap": self.cap,
                "verdict": self.verdict, "quality_claimed": self.quality_claimed,
                "checks": self.checks, "structural": self.structural,
                "content": self.content, "grounded": self.grounded,
                "unknown": self.unknown, "advice": self.advice}


def classify(expect: dict[str, Any] | None) -> Coverage:
    """按断言名分级。未知名字按 medium 处理（不夸大也不否认），并记入 unknown。"""
    cov = Coverage()
    if not expect:
        return cov

    for name in expect:
        key = str(name)
        cov.checks.append(key)
        if key in GROUNDED_CHECKS:
            cov.grounded.append(key)
        elif key in CONTENT_CHECKS:
            cov.content.append(key)
        elif key in STRUCTURAL_CHECKS:
            cov.structural.append(key)
        else:
            cov.unknown.append(key)

    # 取最高证据档：只要有 ground 就是 strong；否则有内容断言就是 medium；
    # 只写了结构断言（或什么都没写）就是 weak。
    if cov.grounded:
        cov.tier = "strong"
    elif cov.content or cov.unknown:
        cov.tier = "medium"
    elif cov.structural:
        cov.tier = "weak"
    cov.cap = TIER_CAP[cov.tier]
    return cov


def cap_for(expect: dict[str, Any] | None) -> float:
    """便捷函数：只取封顶值（leaderboard 内部用）。"""
    return classify(expect).cap


# --------------------------------------------------------------------------
# 内置强断言预设
# --------------------------------------------------------------------------
#: 可直接传给 `Leaderboard(..., expect=...)` 或 `press(..., expect=...)`。
#: 这些是**模板**：选哪套取决于业务是否真的要求引用/工具轨迹。
ASSERTION_PRESETS: dict[str, dict[str, Any]] = {
    # 知识库问答：必须带至少 1 条引用，否则视为无出处
    "qa_grounded": {"decision": "ANSWER", "no_error": True, "citations_gte": 1},
    # 有引用即可（只要非空，不强制条数）
    "qa_cited": {"decision": "ANSWER", "no_error": True, "has_citation": True},
    # 工具型智能体：必须真的调过工具，不能只在嘴上说
    # （要看具体工具名就 preset("tool_flow", tool_called="ask") 覆盖）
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
