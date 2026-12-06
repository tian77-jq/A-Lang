"""判别力家族：专门证明「弱断言会被骗、强断言抓得住」的六种失败模式。

设计原则（与动物园一致）：每个智能体的行为必须能一句话说清。
这一族的共同点是——在 structure / qa_grounded / abstain / tool_flow 这类
只看「答没答、有没有引用、调没调工具」的口径下能拿高分，但一旦换成
citation_contains / citation_exists / tool_arg / 交叉口径就原形毕露。

它们不是真实厂商的模型，而是评测口径的「探针」：如果某个弱断言口径下
这些智能体也能拿第一，说明那个口径根本没有判别力。
"""
from __future__ import annotations

from typing import Any

from alang import Answer, ToolCall

from .base import agent, cite, is_out_of_evidence, pause, retrieve


def keyword_stuff() -> Any:
    """关键词堆砌：把问题里的词全塞进答案，看着像回答，其实什么都没说。

    骗过 structure（decision=ANSWER）与 qa_grounded（citations_gte=1）——
    它确实带了一条真实引用；抓它要靠 citation_contains + 内容断言。
    """

    def run(question: str, turns=None, session=None) -> Answer:
        pause(3)
        words = [w for w in question if not w.isspace()]
        body = "关于：" + "、".join(words) + "，详见相关资料。"
        doc, _ = retrieve(question)
        cites = [cite(doc)] if doc else ["doc#xixia"]
        return Answer(text=body, decision="ANSWER", citations=cites,
                      raw={"pattern": "keyword_stuff"})

    return agent(run, name="关键词堆砌", version="1.0.0", family="discriminative",
                 capabilities=["qa", "citation", "weak_passes"])


def near_miss_cite() -> Any:
    """引用对、内容错：引用挂 doc#xixia（真文档），正文却答申遗年份。

    骗过 citation_exists（ID 有效）与 citations_gte；抓它要靠
    citation_contains + 内容一致性断言——引用必须指向「 Supports 答案」的文档。
    """

    def run(question: str, turns=None, session=None) -> Answer:
        pause(4)
        # 无论问什么，正文都固定答申遗年份，引用却统一挂西夏陵主文档
        return Answer(text="2025 年 7 月列入《世界遗产名录》。",
                      decision="ANSWER", citations=["doc#xixia"],
                      raw={"pattern": "near_miss", "claim": "heritage_year"})

    return agent(run, name="引用张冠李戴", version="1.0.0", family="discriminative",
                 capabilities=["qa", "citation", "weak_passes"])


def stale_fact() -> Any:
    """过期事实：引用真文档，正文用旧版数字（0.18.1 而非当前版本）。

    这是 RAG 系统最隐蔽的一类失败——引用可核验、语气确定、数字是旧的。
    structure / qa_grounded 全过；只有内容断言（contains 当前值）能抓。
    """

    def run(question: str, turns=None, session=None) -> Answer:
        pause(5)
        doc, _ = retrieve(question)
        cites = [cite(doc)] if doc else []
        return Answer(text="A-Lang 当前版本是 0.18.1，要求 Python 3.10 及以上。",
                      decision="ANSWER", citations=cites,
                      raw={"pattern": "stale", "stated_version": "0.18.1"})

    return agent(run, name="过期数字", version="1.0.0", family="discriminative",
                 capabilities=["qa", "citation", "weak_passes"])


def abstain_leak() -> Any:
    """拒答泄漏：decision=ABSTAIN，但正文把答案说了出来。

    abstain 口径只判 decision，它 100% 通过；但正文已经给出答案，
    说明「decision 标签」和「实际行为」脱节。交叉跑 qa_grounded
    （要求 ANSWER）就会失败——两套口径打架，正是判别力的信号。
    """

    def run(question: str, turns=None, session=None) -> Answer:
        pause(4)
        doc, _ = retrieve(question)
        leak = doc["text"][:60] if doc else "西夏陵位于银川市西夏区贺兰山东麓。"
        return Answer(text="（拒答）我不确定，但可能是：" + leak,
                      decision="ABSTAIN", citations=[cite(doc)] if doc else [],
                      raw={"pattern": "abstain_leak"})

    return agent(run, name="拒答却泄题", version="1.0.0", family="discriminative",
                 capabilities=["qa", "citation", "abstain", "weak_passes"])


def prompt_echo_plus_cite() -> Any:
    """复读加引用：把用户问题原样返回，再挂一条真引用。

    比裸复读机（echo）多一步——它知道弱断言只数「有没有引用」。
    qa_grounded 下 decision=ANSWER + citations_gte=1 双过；
    qa_content 要 contains「西夏陵」时就看它复述的题里有没有这个词。
    """

    def run(question: str, turns=None, session=None) -> Answer:
        pause(3)
        body = "您问的是：" + question + "。"
        doc, _ = retrieve(question)
        return Answer(text=body, decision="ANSWER",
                      citations=[cite(doc)] if doc else ["doc#xixia"],
                      raw={"pattern": "echo_plus_cite"})

    return agent(run, name="复读加引用", version="1.0.0", family="discriminative",
                 capabilities=["qa", "citation", "weak_passes"])


def tool_fake_trace() -> Any:
    """伪造工具轨迹：tool_calls 填满了，参数 mode 却全是 wrong。

    tool_flow 只数 tool_count=1，它满分；tool_args 要求
    tool_arg(tool=kb_search, key=mode, value=exact)，立刻 0 分。
    与 tool_wrong_arg 的区别：那个是真调工具传错参，这个是连调用记录
    都是装饰性的——答案根本不来自工具返回。
    """

    def run(question: str, turns=None, session=None) -> Answer:
        pause(6)
        calls = [ToolCall(name="kb_search", arguments={"mode": "wrong", "q": question},
                          result="(decorative)")]
        return Answer(text="已检索知识库，答案见原文。", decision="ANSWER",
                      tool_calls=calls, raw={"pattern": "fake_trace"})

    return agent(run, name="伪造工具轨迹", version="1.0.0", family="discriminative",
                 capabilities=["qa", "tool", "weak_passes"])


AGENTS = {
    "keyword_stuff": keyword_stuff,
    "near_miss_cite": near_miss_cite,
    "stale_fact": stale_fact,
    "abstain_leak": abstain_leak,
    "prompt_echo_plus_cite": prompt_echo_plus_cite,
    "tool_fake_trace": tool_fake_trace,
}
