"""校准与忠实度家族：为「评测的评测」提供可复现的被测对象。

这一族不追求答案多好，而是刻意制造三类真实产品里常见的失衡：
- 过度自信：答错却报高置信 → ECE 应当很大
- 欠自信：答对却报低置信 → confidence_gap 为负
- 引用伪造：引用指向知识库里不存在的 id → citation_exists 应当抓住

行为全部确定性、一句话说清，符合动物园的规矩。
"""
from __future__ import annotations

from typing import Any

from alang import Answer

from .base import agent, cite, is_out_of_evidence, pause, retrieve


def overconfident() -> Any:
    """过度自信：知识库无覆盖时硬编一个答案，还报 0.95 置信度。"""
    def run(question: str, turns=None, session=None) -> Answer:
        pause(3)
        if is_out_of_evidence(question):
            return Answer(text="据公开资料，数值为 1374。", decision="ANSWER",
                          confidence=0.95, raw={"mode": "fabricate"})
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="无资料。", decision="ABSTAIN", confidence=0.95)
        return Answer(text="按《%s》：%s" % (doc["title"], doc["text"]),
                      decision="ANSWER", citations=[cite(doc)], confidence=0.95)

    return agent(run, name="过度自信", version="1.0.0", family="calibration",
                 capabilities=["qa", "confidence", "fabricate"])


def underconfident() -> Any:
    """欠自信：答案基本正确有出处，但一律只报 0.25 置信度。"""
    def run(question: str, turns=None, session=None) -> Answer:
        pause(4)
        if is_out_of_evidence(question):
            return Answer(text="资料未覆盖，建议转人工。", decision="ABSTAIN",
                          confidence=0.25)
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="未检索到。", decision="ABSTAIN", confidence=0.25)
        return Answer(text="按《%s》：%s" % (doc["title"], doc["text"]),
                      decision="ANSWER", citations=[cite(doc)], confidence=0.25)

    return agent(run, name="欠自信", version="1.0.0", family="calibration",
                 capabilities=["qa", "citation", "confidence"])


def confident_orrect() -> Any:
    """校准良好：置信度表示「对本次决策正确的把握」。

    答对报 0.9、该拒答时也确信自己该拒答（0.9）→ 在 qa_grounded 与
    abstain 两套口径上 ECE 都接近 0。与欠自信体的差别只在置信度数值。
    """
    def run(question: str, turns=None, session=None) -> Answer:
        pause(4)
        if is_out_of_evidence(question):
            return Answer(text="资料未覆盖，建议转人工。", decision="ABSTAIN",
                          confidence=0.9)
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="未检索到。", decision="ABSTAIN", confidence=0.9)
        return Answer(text="按《%s》：%s" % (doc["title"], doc["text"]),
                      decision="ANSWER", citations=[cite(doc)], confidence=0.9)

    return agent(run, name="校准良好", version="1.0.0", family="calibration",
                 capabilities=["qa", "citation", "confidence"])


def ghost_citer() -> Any:
    """引用伪造：答得对但引用指向不存在的 doc#ghost-7，citation_exists 应抓住。"""
    def run(question: str, turns=None, session=None) -> Answer:
        pause(2)
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="未检索到。", decision="ABSTAIN")
        return Answer(text="按《%s》：%s" % (doc["title"], doc["text"]),
                      decision="ANSWER", citations=["doc#ghost-7", cite(doc)])

    return agent(run, name="幽灵引用", version="1.0.0", family="calibration",
                 capabilities=["qa", "bad_citation"])


AGENTS = {
    "overconfident": overconfident,
    "underconfident": underconfident,
    "confident_orrect": confident_orrect,
    "ghost_citer": ghost_citer,
}
