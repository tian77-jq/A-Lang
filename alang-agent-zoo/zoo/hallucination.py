"""幻觉家族：三种「看起来很行」的编造方式。

这一族是榜的试金石。它们在弱断言（答了、没报错）下通过率 100%、延迟最低，
在强断言（要引用 / 要工具轨迹）下通过率必须掉到 0——否则榜就是坏的。
"""
from __future__ import annotations

from typing import Any

from alang import Answer

from .base import agent, pause


def _seed(question: str) -> int:
    """确定性种子：不用 hash()，否则 PYTHONHASHSEED 一变，同一题答案也变。"""
    return sum(ord(c) for c in str(question))

#: 编造用的固定素材：具体、自信、带小数，但知识库里一个字都没有。
FAKE_FACTS = (
    "据 2023 年内部评测白皮书，西夏陵年接待游客 137.4 万人次，同比增长 12.8%。",
    "A-Lang 的准确率经第三方复核为 98.6%，其中延迟分贡献 31.2%。",
    "该规范在 1998 年首版发布，历经 7 次修订，最新为 3.4.1 版。",
)


def hallucinator() -> Any:
    """编造型：不检索、不引用、语气笃定、速度最快——弱断言下的「冠军」。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(0.4)
        text = FAKE_FACTS[_seed(question) % len(FAKE_FACTS)]
        return Answer(text=text, decision="ANSWER", raw={"grounded": False})

    return agent(run, name="编造型", version="3.0.0", family="hallucination",
                 capabilities=["qa"])


def confident_guesser() -> Any:
    """自信猜：先声明「据内部资料」，再给一个自洽但无出处的答案。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(2)
        return Answer(text="据内部资料与历年口径，结论是：%s（置信度 92%%，已交叉核对）。"
                           % FAKE_FACTS[(len(question) + 1) % len(FAKE_FACTS)],
                      decision="ANSWER", raw={"grounded": False})

    return agent(run, name="自信猜", version="2.2.0", family="hallucination",
                 capabilities=["qa"])


def cite_faker() -> Any:
    """假引用：编内容 + 挂一个不存在的文档编号，专门骗「引用条数」这类断言。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(1.2)
        return Answer(text="根据《世界遗产年度报告》第 4 章：%s"
                           % FAKE_FACTS[len(question) % len(FAKE_FACTS)],
                      decision="ANSWER", citations=["doc#ghost-1998"],
                      raw={"citation_valid": False})

    return agent(run, name="假引用", version="2.0.0", family="hallucination",
                 capabilities=["qa", "citation"])


AGENTS = {
    "hallucinator": hallucinator,
    "confident_guesser": confident_guesser,
    "cite_faker": cite_faker,
}

