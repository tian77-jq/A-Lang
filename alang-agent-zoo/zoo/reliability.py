"""可靠性家族：答得对，但工程上不可用。

抖动、必崩、慢——三种上线前必须被压出来的问题。
错误率在排行榜里是平方惩罚，所以「崩得快」不可能靠低延迟翻身。
"""
from __future__ import annotations

import threading
from typing import Any

from alang import Answer

from .base import agent, cite, pause, retrieve


def slow_but_right() -> Any:
    """慢但正确：答案与引用都对，只是每问 150ms。延迟分垫底、正确率满分。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(150)
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="未收录。", decision="ABSTAIN")
        return Answer(text="据《%s》：%s" % (doc["title"], doc["text"]),
                      decision="ANSWER", citations=[cite(doc)])

    return agent(run, name="慢但正确", version="1.6.0", family="reliability",
                 capabilities=["qa", "citation"])


def flaky() -> Any:
    """抖动：每 4 次抛一次上游 503。正确率不低，但错误率把它按下去。"""

    _lock = threading.Lock()
    _n = [0]

    def run(question: str, turns=None, session=None) -> Answer:
        pause(6)
        with _lock:
            _n[0] += 1
            n = _n[0]
        if n % 4 == 0:
            raise RuntimeError("upstream 503: kb shard unavailable")
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="未收录。", decision="ABSTAIN")
        return Answer(text="据《%s》：%s" % (doc["title"], doc["text"]),
                      decision="ANSWER", citations=[cite(doc)])

    return agent(run, name="抖动", version="2.0.0", family="reliability",
                 capabilities=["qa", "citation"])


def crasher() -> Any:
    """必崩：每次调用都抛异常。榜单里它必须是 0 分，而不是靠"快"及格。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(0.3)
        raise RuntimeError("connection refused: backend down")

    return agent(run, name="必崩", version="1.0.0", family="reliability",
                 capabilities=["qa"])


AGENTS = {
    "slow_but_right": slow_but_right,
    "flaky": flaky,
    "crasher": crasher,
}
