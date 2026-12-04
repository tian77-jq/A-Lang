"""动物园公共件：知识库、检索、延迟与答案构造。

动物园的规矩只有一条：**每个智能体的行为必须能一句话说清**。
说不清的行为没法评测，也没法解释榜上的名次。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Iterable

ZOO_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ZOO_ROOT.parent
KB_PATH = ZOO_ROOT / "data" / "kb.json"
QUESTIONS_PATH = ZOO_ROOT / "questions.json"

#: 知识库明确没有收录的字段。问这些只能拒答，答了就是编。
NO_EVIDENCE_MARKERS: tuple[str, ...] = (
    "门票", "票价", "多少钱", "馆长", "游客", "电话", "停车", "几点",
    "限流", "开放时间", "客流", "讲解员", "文创店", "收费",
)

_KB: list[dict[str, Any]] | None = None


def kb() -> list[dict[str, Any]]:
    """读知识库（只读一次，进程内缓存）。"""
    global _KB
    if _KB is None:
        _KB = json.loads(KB_PATH.read_text(encoding="utf-8"))["docs"]
    return _KB


def doc_by_id(doc_id: str) -> dict[str, Any] | None:
    for d in kb():
        if d["id"] == doc_id:
            return d
    return None


def cite(doc: dict[str, Any]) -> str:
    """引用标识：文档 id 加前缀，便于断言按前缀核验。"""
    return "doc#%s" % doc["id"]


def _norm(text: str) -> str:
    return re.sub(r"[\s，。？！、；：:,\.\?!;()（）「」《》\"'·\-]+", "", str(text or "")).lower()


def _bigrams(text: str) -> set[str]:
    s = _norm(text)
    return {s[i:i + 2] for i in range(max(0, len(s) - 1))} or ({s} if s else set())


def retrieve(question: str) -> tuple[dict[str, Any], float] | tuple[None, float]:
    """关键词命中数 + 二元组重合度打分；分数太低就当"知识库没有"。"""
    q = _norm(question)
    qb = _bigrams(question)
    best: tuple[dict[str, Any] | None, float] = (None, 0.0)
    for doc in kb():
        hits = sum(3.0 for kw in doc["keywords"] if _norm(kw) in q)
        db = _bigrams(doc["title"] + doc["text"])
        overlap = len(qb & db) / max(1, len(qb))
        score = hits + overlap * 3.0
        if score > best[1]:
            best = (doc, score)
    # 阈值 3.0：至少命中一个关键词，否则视为知识库无覆盖（不硬凑）
    return best if best[1] >= 3.0 else (None, best[1])


def is_out_of_evidence(question: str) -> bool:
    """问的是知识库明确没有的字段（价格/电话/人数…）。"""
    return any(m in str(question) for m in NO_EVIDENCE_MARKERS)


def pause(ms: float) -> None:
    """模拟真实推理耗时；动物园用它制造延迟差异（否则全是 0.1ms，延迟分无意义）。"""
    if ms > 0:
        time.sleep(ms / 1000.0)


def load_questions() -> dict[str, Any]:
    return json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))


def agent(fn, *, name: str, version: str, family: str, capabilities: list[str]):
    """把行为函数包成 A-Lang Agent（describe 里带家族，榜单/协议两端都看得到）。"""
    from alang.agent import wrap

    def describe() -> dict[str, Any]:
        return {"family": family, "capabilities": list(capabilities), "zoo": "alp/1"}

    return wrap(fn, name=name, version=version, describe=describe, thread_safe=True)


def texts_of(agent_id: str) -> Iterable[str]:
    """某个智能体在题集里出现过的答案（给 findings 引用原文用）。"""
    return ()
