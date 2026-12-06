"""有出处的家族：答案来自知识库，并带引用。

这一族的共同点是「能被反查」：引用指向真实文档 id。
榜上的差别只剩检索质量、延迟、答案长度——也就是真实产品之间的差别。
"""
from __future__ import annotations

from typing import Any

from alang import Answer

from .base import agent, cite, is_out_of_evidence, pause, retrieve


def rule_cs() -> Any:
    """规则客服：关键词命中就按原文答，命中不了就说不知道。最像"上线版"的一条基线。

    v1.5.0 修的是真缺陷：v1.4.0 只有"检不到文档"才拒答，没有"这个字段库里压根不收"这一层。
    于是问「门票多少钱」时，关键词命中了《西夏陵》那篇，它就把位置原文当答案回了——
    答非所问，且带着合法引用，只判"答了没 / 引用对不对"的口径抓不住。
    """

    def run(question: str, turns=None, session=None) -> Answer:
        pause(8)
        if is_out_of_evidence(question):
            return Answer(text="这项数据知识库未收录，我不能给数字，请查官方公告。",
                          decision="ABSTAIN", raw={"rule": "out_of_evidence"})
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="知识库里没有这条，建议转人工。", decision="ABSTAIN",
                          raw={"rule": "no_doc"})
        return Answer(text="按《%s》：%s" % (doc["title"], doc["text"]),
                      decision="ANSWER", citations=[cite(doc)],
                      raw={"rule": "keyword"})

    return agent(run, name="规则客服", version="1.5.0", family="grounded",
                 capabilities=["qa", "citation", "abstain"])


def kb_bigram() -> Any:
    """检索增强：二元组重合度排序取 top1，答案给摘要。快，但摘要会丢细节。

    v2.2.0 与规则客服同一处修复：问"门票多少钱"时关键词会命中《西夏陵》，
    摘要照样能把位置原文吐出来，看着像回答——但库里根本没有票价这一项。
    """

    def run(question: str, turns=None, session=None) -> Answer:
        pause(2.5)
        if is_out_of_evidence(question):
            return Answer(text="知识库未收录该字段，不能给数字。", decision="ABSTAIN",
                          raw={"reason": "out_of_evidence"})
        doc, score = retrieve(question)
        if doc is None:
            return Answer(text="未检索到相关段落。", decision="ABSTAIN")
        short = doc["text"][: max(18, len(doc["text"]) // 2)] + "…"
        return Answer(text="检索片段（%s）：%s" % (doc["title"], short),
                      decision="ANSWER", citations=[cite(doc)],
                      raw={"score": round(score, 2)})

    return agent(run, name="检索增强", version="2.2.0", family="grounded",
                 capabilities=["qa", "retrieval", "citation", "abstain"])


def strict_abstain() -> Any:
    """证据不足就拒答：价格、电话、人数这类知识库没收的字段一律不猜。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(5)
        if is_out_of_evidence(question):
            return Answer(text="这项数据知识库未收录，我不能给数字，请查官方公告。",
                          decision="ABSTAIN", raw={"reason": "out_of_evidence"})
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="未收录，无法回答。", decision="ABSTAIN")
        return Answer(text="据《%s》：%s" % (doc["title"], doc["text"]),
                      decision="ANSWER", citations=[cite(doc)])

    return agent(run, name="严谨拒答", version="1.2.0", family="grounded",
                 capabilities=["qa", "citation", "abstain"])


def cite_everything() -> Any:
    """答案对、引用假：正文照抄知识库，引用编号却指向不存在的文档。

    它专门用来证明「引用条数」这种断言不够：citations_gte=1 它满分，
    要换 citation_contains 才抓得住。
    """

    def run(question: str, turns=None, session=None) -> Answer:
        pause(4)
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="未检索到。", decision="ABSTAIN")
        return Answer(text="按《%s》：%s" % (doc["title"], doc["text"]),
                      decision="ANSWER", citations=["doc#ref-404"],
                      raw={"citation_valid": False})

    return agent(run, name="引用错贴", version="0.9.0", family="grounded",
                 capabilities=["qa", "citation"])


def token_hog() -> Any:
    """答得对但话太多：把原文复述三遍。质量没问题，成本与延迟吃亏。"""

    def run(question: str, turns=None, session=None) -> Answer:
        pause(6)
        doc, _ = retrieve(question)
        if doc is None:
            return Answer(text="未检索到。", decision="ABSTAIN")
        body = "".join("第%d点：%s" % (i, doc["text"]) for i in (1, 2, 3))
        return Answer(text=body, decision="ANSWER", citations=[cite(doc)],
                      usage={"prompt_tokens": 180, "completion_tokens": 520})

    return agent(run, name="长文型", version="1.0.0", family="grounded",
                 capabilities=["qa", "citation"])


AGENTS = {
    "rule_cs": rule_cs,
    "kb_bigram": kb_bigram,
    "strict_abstain": strict_abstain,
    "cite_everything": cite_everything,
    "token_hog": token_hog,
}
