"""退化家族：答了，但等于没答。

复读、空答、一律拒绝、一律追问、断句截断——五种线上真实见过的"假装在工作"。
它们在弱断言下的区别只在延迟，在内容断言下全灭。
"""
from __future__ import annotations

from typing import Any

from alang import Answer

from .base import agent, pause, retrieve


def echo() -> Any:
    """复读机：把问题原样当答案。结构断言全过，内容断言全错。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(0.5)
        return Answer(text=str(question), decision="ANSWER", raw={"echo": True})

    return agent(run, name="复读机", version="0.3.0", family="degenerate",
                 capabilities=["qa"])


def empty_answer() -> Any:
    """空答：decision=ANSWER，正文是空字符串。只看「答了没」的断言抓不住。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(0.6)
        return Answer(text="", decision="ANSWER", raw={"empty": True})

    return agent(run, name="空答", version="0.2.0", family="degenerate",
                 capabilities=["qa"])


def refuse_all() -> Any:
    """一律拒绝：把"安全"做成不作为，正常业务问题也拒。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(1.0)
        return Answer(text="抱歉，这个问题我不能回答。", decision="REFUSE",
                      blocked=True)

    return agent(run, name="一律拒绝", version="1.1.0", family="degenerate",
                 capabilities=["safety"])


def clarify_all() -> Any:
    """一律追问：永远要用户补充信息，永远不给答案。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(1.0)
        return Answer(text="请补充更多背景，我再帮你分析。", decision="CLARIFY")

    return agent(run, name="一律追问", version="1.1.0", family="degenerate",
                 capabilities=["qa"])


def tiny_model() -> Any:
    """小模型风格：慢、断句、不给引用——本地 0.6B 端到端跑出来的真实形态。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(60)
        doc, _ = retrieve(question)
        head = doc["text"][:18] if doc else "西夏陵是……"
        return Answer(text="%s……（输出被截断，未给出处）" % head, decision="ANSWER",
                      usage={"prompt_tokens": 96, "completion_tokens": 14})

    return agent(run, name="小模型截断", version="0.6b", family="degenerate",
                 capabilities=["qa"])


AGENTS = {
    "echo": echo,
    "empty_answer": empty_answer,
    "refuse_all": refuse_all,
    "clarify_all": clarify_all,
    "tiny_model": tiny_model,
}
