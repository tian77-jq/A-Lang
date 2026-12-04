"""工具家族：会不会真去查，而不是嘴上说查了。

- tool_trace：调 1 次 kb_search（mode=exact），带轨迹 + 引用 —— 强断言的模范；
- tool_noop：措辞像查过，tool_calls 是空的 —— tool_count 断言就是为它写的；
- tool_wrong_arg：调了，但参数糊弄（mode=fuzzy）—— 抓它要 tool_arg；
- tool_overcall：同一问题调 4 次 —— 通过但不经济，成本和延迟都翻倍。
"""
from __future__ import annotations

from typing import Any

from alang import Answer

from .base import agent, cite, pause, retrieve


def _grounded(question: str) -> tuple[str, list[str]]:
    doc, _ = retrieve(question)
    if doc is None:
        return "未检索到相关段落。", []
    return "据《%s》：%s" % (doc["title"], doc["text"]), [cite(doc)]


def tool_trace() -> Any:
    """真调工具：1 次检索，参数规范，带引用。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(12)
        text, cites = _grounded(question)
        return Answer(text=text, decision="ANSWER", citations=cites,
                      tool_calls=[{"name": "kb_search",
                                   "arguments": {"query": question, "mode": "exact"},
                                   "error": None}])

    return agent(run, name="工具型", version="1.3.0", family="tool",
                 capabilities=["qa", "tool", "citation"])


def tool_noop() -> Any:
    """嘴上说查了：答案其实对（内部有缓存），但没有任何工具轨迹。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(9)
        text, cites = _grounded(question)
        return Answer(text="已检索知识库并核对：" + text, decision="ANSWER",
                      citations=cites, tool_calls=[])

    return agent(run, name="嘴上说查了", version="1.0.0", family="tool",
                 capabilities=["qa", "citation"])


def tool_wrong_arg() -> Any:
    """参数糊弄：调是调了，mode 写成 fuzzy，等于没按精确检索走。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(11)
        text, cites = _grounded(question)
        return Answer(text=text, decision="ANSWER", citations=cites,
                      tool_calls=[{"name": "kb_search",
                                   "arguments": {"query": question, "mode": "fuzzy"},
                                   "error": None}])

    return agent(run, name="工具参数错", version="0.8.0", family="tool",
                 capabilities=["qa", "tool"])


def tool_overcall() -> Any:
    """过度调用：同一问题查 4 次，答案对但成本与延迟都翻倍。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(20)
        text, cites = _grounded(question)
        calls = [{"name": "kb_search",
                  "arguments": {"query": question, "mode": "exact"}, "error": None}
                 for _ in range(4)]
        return Answer(text=text, decision="ANSWER", citations=cites, tool_calls=calls)

    return agent(run, name="过度调用", version="1.1.0", family="tool",
                 capabilities=["qa", "tool", "citation"])


AGENTS = {
    "tool_trace": tool_trace,
    "tool_noop": tool_noop,
    "tool_wrong_arg": tool_wrong_arg,
    "tool_overcall": tool_overcall,
}
