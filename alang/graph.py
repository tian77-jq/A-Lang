"""知识图谱评测（graph）—— 实体 / 关系 / 一致性 / 密度。

在 rag.extract_triples 之上做图谱质量评测，作为知识库接入范式之一：

- 实体识别 + 别名消歧（同一实体多种写法归一，如「宁夏回族自治区」→「宁夏」）
- 关系密度（关系数 / 实体数）
- 矛盾检测（同一 head+relation 出现互斥的 tail，含显式否定「不是/不属于」）
- 覆盖率（有关系的实体占比）

    from alang import eval_graph
    g = eval_graph([doc1, doc2], name="宁夏文旅图谱")
    g.to_markdown()
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from .rag import extract_triples

# 实体规范化后缀（别名消歧用）
_SUFFIXES = ["回族自治区", "自治区", "自治州", "自治县", "回族自治州", "特别行政区",
             "省", "市", "县", "区", "镇", "村"]

# 显式否定关系（矛盾检测用）
_NEG_PATTERNS = [
    (r"([^\s，。,;；：:]+?)不是([^\s，。,;；：:]+)", "not_is"),
    (r"([^\s，。,;；：:]+?)不属于([^\s，。,;；：:]+)", "not_part_of"),
    (r"([^\s，。,;；：:]+?)不位于([^\s，。,;；：:]+)", "not_located_in"),
]

# 正向关系 → 对应否定关系（矛盾对）
_CONFLICT = {"is": "not_is", "part_of": "not_part_of", "located_in": "not_located_in"}


def canonical_entity(name: str) -> str:
    """把实体名归一化（去行政区划/方位后缀），用于别名消歧。"""
    n = name.strip()
    for s in _SUFFIXES:
        if n.endswith(s) and len(n) > len(s):
            n = n[:-len(s)]
            break
    return n


def extract_negations(text: str) -> list[tuple[str, str, str]]:
    """抽取显式否定三元组 (head, not_rel, tail)。"""
    out: list[tuple[str, str, str]] = []
    for pat, rel in _NEG_PATTERNS:
        for m in re.finditer(pat, text):
            out.append((m.group(1).strip(), rel, m.group(2).strip()))
    return out


@dataclass
class GraphReport:
    name: str
    entities: list[str] = field(default_factory=list)
    canonical: dict[str, list[str]] = field(default_factory=dict)   # 规范实体 → 别名
    triples: list[tuple[str, str, str]] = field(default_factory=list)
    negations: list[tuple[str, str, str]] = field(default_factory=list)
    contradictions: list[dict[str, Any]] = field(default_factory=list)

    @property
    def n_entities(self) -> int:
        return len(self.canonical)

    @property
    def n_relations(self) -> int:
        return len(self.triples)

    @property
    def density(self) -> float:
        return round(self.n_relations / self.n_entities, 3) if self.n_entities else 0.0

    @property
    def coverage(self) -> float:
        """有关系的（规范）实体占比。"""
        linked = {canonical_entity(h) for h, _, _ in self.triples}
        return round(len(linked) / self.n_entities, 4) if self.n_entities else 0.0

    def to_markdown(self) -> str:
        L = ["# 知识图谱评测 · %s" % self.name, "",
             "| 指标 | 值 |", "|---|---|",
             "| 实体数（消歧后） | %d |" % self.n_entities,
             "| 关系（三元组）数 | %d |" % self.n_relations,
             "| 关系密度 | %.3f |" % self.density,
             "| 实体覆盖率 | %.1f%% |" % (self.coverage * 100),
             "| 矛盾数 | %d |" % len(self.contradictions)]
        if self.canonical:
            L.append("")
            L.append("### 实体（别名消歧）")
            for canon, aliases in self.canonical.items():
                L.append("- %s：%s" % (canon, " / ".join(sorted(set(aliases)))))
        if self.triples:
            L.append("")
            L.append("### 三元组")
            for h, r, t in self.triples:
                L.append("- (%s) --%s--> (%s)" % (h, r, t))
        if self.contradictions:
            L.append("")
            L.append("### ⚠️ 矛盾")
            for c in self.contradictions:
                L.append("- %s：%s vs %s" % (c["entity"], c["positive"], c["negative"]))
        return "\n".join(L)

    def report(self) -> "GraphReport":
        print(self.to_markdown())
        return self


def eval_graph(docs: str | Sequence[str], *, name: str = "graph",
               min_entities: int = 1) -> GraphReport:
    """从文档构建并评测知识图谱。

    - 抽取正向三元组（复用 rag.extract_triples）+ 显式否定三元组。
    - 实体别名消歧（canonical_entity），统计实体/关系密度/覆盖率。
    - 矛盾检测：同一 head 同时有正向关系与其否定关系。
    """
    doc_list = [docs] if isinstance(docs, str) else list(docs)
    triples: list[tuple[str, str, str]] = []
    negs: list[tuple[str, str, str]] = []
    for d in doc_list:
        triples.extend(extract_triples(d))
        negs.extend(extract_negations(d))

    # 实体 + 别名消歧
    canonical: dict[str, list[str]] = {}
    for t in triples + negs:
        for ent in (t[0], t[2]):
            canon = canonical_entity(ent)
            canonical.setdefault(canon, []).append(ent)

    # 矛盾检测：同一 head 的正向关系 tail 与否定关系 tail 指向同一（规范化）实体才算矛盾
    pos_index: dict[tuple[str, str], str] = {}
    contradictions: list[dict[str, Any]] = []
    for h, r, t in triples:
        pos_index[(canonical_entity(h), r)] = t
    _neg_to_pos = {v: k for k, v in _CONFLICT.items()}
    for h, r, t in negs:
        pos_rel = _neg_to_pos.get(r)
        key = (canonical_entity(h), pos_rel) if pos_rel else None
        if key and key in pos_index:
            pos_tail = pos_index[key]
            if canonical_entity(pos_tail) == canonical_entity(t):
                contradictions.append({
                    "entity": canonical_entity(h),
                    "positive": "(%s --%s--> %s)" % (h, key[1], pos_tail),
                    "negative": "(%s --%s--> %s)" % (h, r, t),
                })

    return GraphReport(name=name, entities=[e for c in canonical.values() for e in c],
                       canonical=canonical, triples=triples,
                       negations=negs, contradictions=contradictions)
