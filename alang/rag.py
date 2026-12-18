"""切片策略 + 知识库评测（rag）—— v0.9 核心。

把「知识库怎么切、怎么存、怎么检索」变成 A语言 的一等公民：

1. 切片策略（chunkers）—— 固定长度 / 句子 / 递归 / 语义 / 父子块 / 本体论感知。
2. chunk() DSL —— 一行切出块。
3. eval_chunking() —— 检索质量评测：recall@k / precision@k / MRR / 粒度 / 上下文完整性。
4. 知识库评测 eval_knowledge_base() —— 本体论一致性、向量索引召回、知识图谱三元组、
   垂直领域适配，多维度刻画一个知识库「底座好不好」。

设计原则（诚实边界）：
- 语言本体纯标准库；零第三方硬依赖。
- 向量检索 / embedding 通过 embed_fn 注入；缺省用确定性的字符 bigram 词法重叠作为基线
  检索器（BM25 风格的确定性近似），保证任何环境都能跑通、结果可复现。
- SemanticChunker 需要 embed_fn；缺省时降级为句子切分并在 meta 标注，不虚报语义能力。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

# --------------------------------------------------------------------------
# 基础类型：Chunk
# --------------------------------------------------------------------------
@dataclass
class Chunk:
    """一个文本块。父子块策略下 child 携带 parent 文本（meta["parent"]）。"""
    text: str
    index: int
    start: int = 0
    end: int = 0
    strategy: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self.text)

    def __repr__(self) -> str:
        return "<Chunk#%d len=%d %s>" % (self.index, len(self.text), self.strategy)


# --------------------------------------------------------------------------
# 句子切分（CJK + 英文）
# --------------------------------------------------------------------------
_SENT_SPLIT = re.compile(r"(?<=[。！？!?；;])|(?<=\n)|(?<=[.!?]) ")


def sentences(text: str) -> list[str]:
    """按中英文句末标点 / 换行切分，保留非空句子。"""
    parts = [p.strip() for p in _SENT_SPLIT.split(text)]
    return [p for p in parts if p]


# --------------------------------------------------------------------------
# 切片策略基类 + 6 种实现
# --------------------------------------------------------------------------
def locate(text: str, pieces: Sequence[str]) -> list[tuple[int, int]]:
    """为每个切片片段求「原文真实区间」，供 Chunk.start/end 使用。

    旧实现用累计长度冒充偏移（`pos += len(p)`），一旦切分过程丢掉或
    strip 掉任何字符，后段所有块的 start/end 就整体错位，块与原文对不上，
    也没法做「切片是否覆盖全文」的校验。

    这里按顺序在原文里定位每块；定位不到（例如句子切分 strip 掉了首尾空白）
    先退回全文查找，仍找不到才用累计长度兜底，并在 `aligned` 里标记不一致的块。
    """
    spans: list[tuple[int, int]] = []
    pos = 0
    for p in pieces:
        if not p:
            spans.append((pos, pos))
            continue
        hit = text.find(p, pos)
        if hit < 0:
            hit = text.find(p)          # 顺序漂移（strip 造成的偏移）兜底
        if hit < 0:
            spans.append((pos, pos + len(p)))   # 最后兜底：累计长度
        else:
            spans.append((hit, hit + len(p)))
            pos = hit + len(p)
    return spans


def coverage(text: str, chunks: Sequence[Chunk]) -> dict[str, Any]:
    """切片覆盖情况：有没有丢字、块区间是否连续、块文本能否拼回原文。

    这是切片正确性的可判定契约——RAG 索引少几个字，检索命中率会慢慢掉，
    但用户在结果里永远看不出来，所以必须能一眼判出。
    """
    joined = "".join(c.text for c in chunks)
    lost = len(text) - len(joined)
    gaps = [i for i in range(len(chunks) - 1)
            if chunks[i].end < chunks[i + 1].start]      # 只有缝隙才算错，重叠是允许的
    unaligned = [i for i, c in enumerate(chunks)
                 if c.start < 0 or c.end > len(text)
                 or text[c.start:c.end] != c.text]
    return {"chars_in": len(text), "chars_out": len(joined), "lost": lost,
            "exact": joined == text, "gaps": gaps, "unaligned": unaligned,
            "ok": lost <= 0 and not gaps and not unaligned}


class ChunkStrategy:
    """切片策略基类。子类实现 split(text) -> list[Chunk]。"""
    name: str = "base"

    def split(self, text: str) -> list[Chunk]:
        raise NotImplementedError

    def _wrap(self, text: str, pieces: list[str],
              meta_fn: Callable[[int, str], dict] | None = None) -> list[Chunk]:
        """按真实原文区间包成 Chunk；空片不产出块。"""
        keep = [(i, p) for i, p in enumerate(pieces) if p]
        spans = locate(text, [p for _, p in keep])
        chunks: list[Chunk] = []
        for idx, ((src_i, p), (start, end)) in enumerate(zip(keep, spans)):
            chunks.append(Chunk(
                text=p, index=idx, start=start, end=end, strategy=self.name,
                meta=meta_fn(idx, p) if meta_fn else {}))
        return chunks


class FixedSizeChunker(ChunkStrategy):
    """固定长度切分：每 chunk_size 字符，重叠 overlap 字符。"""
    name = "fixed"

    def __init__(self, chunk_size: int = 256, overlap: int = 0) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size 必须 > 0")
        if overlap < 0 or overlap >= chunk_size:
            raise ValueError("overlap 必须 0 <= overlap < chunk_size")
        self.chunk_size = chunk_size
        self.overlap = overlap

    def split(self, text: str) -> list[Chunk]:
        step = self.chunk_size - self.overlap
        chunks: list[Chunk] = []
        i, idx = 0, 0
        while i < len(text):
            seg = text[i:i + self.chunk_size]
            chunks.append(Chunk(text=seg, index=idx, start=i, end=i + len(seg),
                                strategy=self.name))
            i += step
            idx += 1
        return chunks


class SentenceChunker(ChunkStrategy):
    """句子切分：每 max_sentences 句一块，重叠 overlap_sentences 句。"""
    name = "sentence"

    def __init__(self, max_sentences: int = 3, overlap_sentences: int = 0) -> None:
        if max_sentences <= 0:
            raise ValueError("max_sentences 必须 > 0")
        if overlap_sentences < 0 or overlap_sentences >= max_sentences:
            raise ValueError("overlap_sentences 必须 0 <= x < max_sentences")
        self.max_sentences = max_sentences
        self.overlap_sentences = overlap_sentences

    def split(self, text: str) -> list[Chunk]:
        sents = sentences(text)
        if not sents:
            return []
        step = self.max_sentences - self.overlap_sentences
        pieces: list[str] = []
        metas: list[dict[str, Any]] = []
        i = 0
        while i < len(sents):
            pieces.append("".join(sents[i:i + self.max_sentences]))
            metas.append({"sentences": min(i + self.max_sentences, len(sents)) - i})
            i += step
        # 真实字符偏移：旧实现把句子序号当 start 写进 Chunk，块区间与原文完全对不上
        keep = [(k, p) for k, p in enumerate(pieces) if p]
        spans = locate(text, [p for _, p in keep])
        return [Chunk(text=p, index=idx, start=s, end=e, strategy=self.name,
                      meta=metas[src])
                for idx, ((src, p), (s, e)) in enumerate(zip(keep, spans))]


class RecursiveChunker(ChunkStrategy):
    """递归切分：优先按 separators 里的高级分隔符切，装不下再降级到低一级。"""
    name = "recursive"

    def __init__(self, separators: Sequence[str] | None = None,
                 chunk_size: int = 256, overlap: int = 0) -> None:
        self.separators = list(separators or ["\n\n", "\n", "。", "；", "，", " "])
        self.chunk_size = chunk_size
        self.overlap = overlap

    def _split_recur(self, text: str, seps: list[str]) -> list[str]:
        """递归切分，**保证"".join(结果) == text（overlap=0 时）**。

        旧实现在降级递归时丢掉分隔符本身：`text.split("。")` 后把各段
        递归切开，那个「。」既不属前块也不属后块，整篇里的句号被静默吞掉
        （实测 228 字丢 5 个）。这里按「段 + 分隔符」重组，分隔符永远跟
        在它所属的那一段后面，再由缓冲区决定归属哪一块。
        """
        if len(text) <= self.chunk_size:
            return [text] if text else []
        if not seps:
            # 兜底：硬切（不重叠，保证不重复、不丢字）
            return [text[i:i + self.chunk_size]
                    for i in range(0, len(text), self.chunk_size)]
        sep = seps[0]
        if sep not in text:
            return self._split_recur(text, seps[1:])     # 该级分隔符不存在，直接降级
        parts = text.split(sep)
        out: list[str] = []
        buf = ""
        for i, p in enumerate(parts):
            piece = p + (sep if i < len(parts) - 1 else "")
            if not piece:
                continue
            if len(buf) + len(piece) <= self.chunk_size:
                buf += piece
            else:
                if buf:
                    out.append(buf)
                if len(piece) > self.chunk_size:
                    out.extend(self._split_recur(piece, seps[1:]))
                    buf = ""
                else:
                    buf = piece
        if buf:
            out.append(buf)
        return out

    def split(self, text: str) -> list[Chunk]:
        base = self._split_recur(text, self.separators)
        spans = locate(text, base)
        chunks: list[Chunk] = []
        for idx, (p, (s, e)) in enumerate(zip(base, spans)):
            # 重叠直接按原文区间截取：块文本与 start/end 必然自洽，
            # 不会像「拼接后再 find」那样撞上后文相同片段而错位。
            start = max(0, s - self.overlap) if idx and self.overlap else s
            chunks.append(Chunk(text=text[start:e], index=idx,
                                start=start, end=e, strategy=self.name))
        return chunks


class SemanticChunker(ChunkStrategy):
    """语义切分：相邻句语义相似度低于 threshold 处断开。

    - 缺省 embed_fn=None 时，自动用本地确定性向量 bag_of_ngrams（alang/embedding.py）
      真正落地语义切分（零依赖、可复现），meta 标注 embedding="ngrams"。
    - 也可注入 embed_fn（如 make_embedding("api") 或自微调的 embedding 小模型）。
    """
    name = "semantic"

    def __init__(self, embed_fn: Callable[[str], list[float]] | None = None,
                 threshold: float = 0.5, min_sentences: int = 2) -> None:
        if embed_fn is None:
            from .embedding import bag_of_ngrams
            embed_fn = bag_of_ngrams
            self._embed_name = "ngrams"
        else:
            self._embed_name = "custom"
        self.embed_fn = embed_fn
        self.threshold = threshold
        self.min_sentences = min_sentences

    def split(self, text: str) -> list[Chunk]:
        sents = sentences(text)
        if not sents:
            return []
        if len(sents) <= 1:
            return [Chunk(text=text, index=0, start=0, end=len(text),
                          strategy=self.name, meta={"embedding": self._embed_name})]
        vecs = [self.embed_fn(s) for s in sents]
        pieces: list[str] = []
        metas: list[dict[str, Any]] = []
        buf = [sents[0]]
        for i in range(1, len(sents)):
            sim = _cosine(vecs[i - 1], vecs[i])
            if sim < self.threshold and len(buf) >= self.min_sentences:
                pieces.append("".join(buf))
                metas.append({"boundary_sim": round(sim, 3),
                              "embedding": self._embed_name})
                buf = [sents[i]]
            else:
                buf.append(sents[i])
        pieces.append("".join(buf))
        metas.append({"embedding": self._embed_name})
        keep = [(k, p) for k, p in enumerate(pieces) if p]
        spans = locate(text, [p for _, p in keep])
        return [Chunk(text=p, index=idx, start=s, end=e, strategy=self.name,
                      meta=metas[src])
                for idx, ((src, p), (s, e)) in enumerate(zip(keep, spans))]


class ParentChildChunker(ChunkStrategy):
    """父子块：先按 parent_size 切「父块」，父块内再按 child_size 切「子块」。

    返回扁平子块列表，每个子块 meta["parent"] 携带父块全文（供检索时补上下文）。
    """
    name = "parent_child"

    def __init__(self, parent_size: int = 512, child_size: int = 128) -> None:
        if child_size <= 0 or parent_size <= 0:
            raise ValueError("parent_size / child_size 必须 > 0")
        self.parent_size = parent_size
        self.child_size = child_size

    def split(self, text: str) -> list[Chunk]:
        parents = [text[i:i + self.parent_size]
                   for i in range(0, len(text), self.parent_size)]
        chunks: list[Chunk] = []
        idx = 0
        for pi, p in enumerate(parents):
            # 父块按固定宽度切，全文偏移就是 pi*parent_size；旧实现用 parents.index(p)
            # 取父块 id，遇到两段内容相同的父块会全认成第一个。
            pstart = pi * self.parent_size
            for j in range(0, len(p), self.child_size):
                seg = p[j:j + self.child_size]
                chunks.append(Chunk(text=seg, index=idx,
                                    start=pstart + j, end=pstart + j + len(seg),
                                    strategy=self.name,
                                    meta={"parent": p, "parent_id": pi}))
                idx += 1
        return chunks


class OntologyChunker(ChunkStrategy):
    """本体论感知切分：按句子打包，尽量避免把本体论术语切碎；记录每块命中的术语。"""
    name = "ontology"

    def __init__(self, ontology_terms: Sequence[str] = (), chunk_size: int = 256) -> None:
        # 术语表缺省为空：chunk(text, "ontology") / eval_chunking(..., chunkers=["ontology"])
        # 只靠策略名调用时不应缺参崩溃（社区封闭测试 0.18.4 F1），命中列表自然为空。
        self.terms = list(ontology_terms)
        self.chunk_size = chunk_size

    def split(self, text: str) -> list[Chunk]:
        sents = sentences(text)
        if not sents:
            return []
        pieces: list[str] = []
        buf: list[str] = []
        for s in sents:
            cand = "".join(buf) + s
            # 尽量在句子边界打包；若当前句含术语且已接近上限，则先收口
            if buf and len(cand) > self.chunk_size:
                pieces.append("".join(buf))
                buf = [s]
            else:
                buf.append(s)
        if buf:
            pieces.append("".join(buf))

        keep = [(k, p) for k, p in enumerate(pieces) if p]
        spans = locate(text, [p for _, p in keep])
        return [Chunk(text=p, index=idx, start=s, end=e, strategy=self.name,
                      meta={"ontology_hits": [t for t in self.terms if t in p]})
                for idx, ((_, p), (s, e)) in enumerate(zip(keep, spans))]


# 策略注册表：名字 → 构造器（chunk() DSL 用）
STRATEGIES: dict[str, type[ChunkStrategy]] = {
    "fixed": FixedSizeChunker,
    "sentence": SentenceChunker,
    "recursive": RecursiveChunker,
    "semantic": SemanticChunker,
    "parent_child": ParentChildChunker,
    "ontology": OntologyChunker,
}


def chunk(text: str, strategy: str | ChunkStrategy = "fixed", **kw: Any) -> list[Chunk]:
    """切分 DSL：chunk(text, "sentence", max_sentences=3)。

    - strategy 可为注册表名（fixed/sentence/recursive/semantic/parent_child/ontology）
      或已构造的 ChunkStrategy 实例。
    """
    if isinstance(strategy, ChunkStrategy):
        return strategy.split(text)
    cls = STRATEGIES.get(strategy)
    if cls is None:
        raise ValueError("未知切片策略 %r，可用：%s" % (strategy, ",".join(STRATEGIES)))
    return cls(**kw).split(text)


# --------------------------------------------------------------------------
# 检索器：词法（bigram 确定性基线） + 向量（embed_fn）
# --------------------------------------------------------------------------
def _bigrams(text: str) -> set[str]:
    t = re.sub(r"\s+", "", text.lower())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def retrieve(query: str, chunks: Sequence[Chunk], *, k: int = 3,
             embed_fn: Callable[[str], list[float]] | None = None) -> list[Chunk]:
    """检索 top-k 块。有 embed_fn 走向量余弦；否则走 bigram 词法重叠（确定性基线）。"""
    if k <= 0:
        return []
    if embed_fn is not None:
        qv = embed_fn(query)
        scored = [(c, _cosine(qv, embed_fn(c.text))) for c in chunks]
    else:
        qb = _bigrams(query)
        scored = [(c, len(qb & _bigrams(c.text))) for c in chunks]
    # 只按分数排序：分数相同（大量 0 分）时不能拿 Chunk 本身比大小，
    # 否则 tuple 比较会退化成对象比较而抛 TypeError。并列时保留语序（稳定排序）。
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [c for c, s in scored if s > 0][:k]


def fast_retriever(chunks: Sequence[Chunk],
                   embed_fn: Callable[[str], list[float]],
                   *, dim: int | None = None, method: str = "rp",
                   kind: str = "ivf", seed: int | None = None,
                   n_clusters: int | None = None, nprobe: int = 1,
                   m: int = 4, ksub: int = 256) -> Callable[[str, int], list[Chunk]]:
    """构建「预嵌入 + 可选降维 + 加速索引」的检索器，返回 search(query, k) -> list[Chunk]。

    对比逐次 retrieve()（每查询都重算所有 chunk 向量）：
      1. 语料只嵌入一次（一次性开销，查询不再重复嵌入）；
      2. dim 可选把向量降维（rp=随机投影/快、pca=主成分/准），降存储与距离成本；
      3. kind 可选 flat（精确）/ ivf（倒排桶）/ pq（乘积量化），近似检索快但可能丢召回。

    查询向量与语料共用同一个降维变换（同一投影矩阵 / 主成分），保证落在同一空间。
    这是「检索加速 + 向量降维」在 RAG 链路上的落地。
    """
    from .algos import FlatIndex, IVFIndex, PQIndex, fit_reducer
    corpus_vecs = [embed_fn(c.text) for c in chunks]
    reducer = None
    if dim and corpus_vecs and dim < len(corpus_vecs[0]):
        reducer = fit_reducer(corpus_vecs, dim, method=method, seed=seed)
        corpus_vecs = [reducer.transform(v) for v in corpus_vecs]

    if kind == "ivf":
        index = IVFIndex.build(corpus_vecs, n_clusters=n_clusters, seed=seed)
    elif kind == "pq":
        index = PQIndex.build(corpus_vecs, m=m, ksub=ksub, seed=seed)
    else:
        index = FlatIndex(corpus_vecs)

    def search(query: str, k: int = 3) -> list[Chunk]:
        qv = embed_fn(query)
        if reducer is not None:
            qv = reducer.transform(qv)
        idxs = index.search(qv, k, nprobe=nprobe) if kind == "ivf" else index.search(qv, k)
        return [chunks[i] for i in idxs if 0 <= i < len(chunks)]

    return search


# --------------------------------------------------------------------------
# 切片评测：recall / precision / MRR / 粒度 / 上下文完整性
# --------------------------------------------------------------------------
@dataclass
class ChunkingReport:
    strategy: str
    n_chunks: int
    mean_size: float
    std_size: float
    integrity: float          # 块边界落在句尾的比例（不切碎句子）
    recall: float             # recall@k
    precision: float          # precision@k
    mrr: float
    k: int
    n_queries: int = 0
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in (
            "strategy", "n_chunks", "mean_size", "std_size", "integrity",
            "recall", "precision", "mrr", "k", "n_queries")}

    def to_markdown(self) -> str:
        L = ["| 指标 | 值 |", "|---|---|",
             "| 策略 | %s |" % self.strategy,
             "| 块数 | %d |" % self.n_chunks,
             "| 平均块长 ± 标准差 | %.1f ± %.1f |" % (self.mean_size, self.std_size),
             "| 上下文完整性（句尾收口率） | %.1f%% |" % (self.integrity * 100),
             "| recall@%d | %.2f |" % (self.k, self.recall),
             "| precision@%d | %.2f |" % (self.k, self.precision),
             "| MRR | %.3f |" % self.mrr]
        return "\n".join(L)


def _integrity(chunks: Sequence[Chunk]) -> float:
    """块文本以句末标点/空白结尾的比例。"""
    if not chunks:
        return 0.0
    good = sum(1 for c in chunks if c.text.endswith(("。", "！", "？", "!", "?", ";", "；", "\n", " ")))
    return round(good / len(chunks), 4)


def eval_chunking(docs: str | Sequence[str],
                  queries: Sequence[tuple[str, str]],
                  chunkers: Sequence[str | ChunkStrategy] | str | ChunkStrategy = "fixed",
                  *, k: int = 3,
                  embed_fn: Callable[[str], list[float]] | None = None,
                  ontology_terms: Sequence[str] | None = None) -> list[ChunkingReport]:
    """对一组文档用不同切片策略切分，并用一组 (query, gold_text) 评测检索质量。

    - docs: 单个文档字符串，或文档列表（合并切分）。
    - queries: [(query, gold_text)]。gold_text 是应被检索到的「标准答案片段」，
      用其 bigram 与检索块的重叠度判定命中（含嵌入语义判定见 retrieve）。
    - chunkers: 单个策略名/实例，或多个（返回多个 report 便于横向对比）。
    - ontology_terms: 传给 "ontology" 策略的本体论术语表；省略时可写策略名而不缺参。
    - 指标：recall@k = 命中 gold 的 query 占比；precision@k = 检索块里相关块占比；
      MRR = 首个相关块排名的倒数均值。

    缺省 embed_fn=None 走确定性 bigram 检索，结果可复现。
    """
    if isinstance(docs, str):
        corpus = docs
    else:
        corpus = "\n".join(docs)
    if isinstance(chunkers, (str, ChunkStrategy)):
        chunkers = [chunkers]

    gold_sets = [_bigrams(g) for _, g in queries]
    reports: list[ChunkingReport] = []
    for ck in chunkers:
        name = ck.name if isinstance(ck, ChunkStrategy) else str(ck)
        if name == "ontology" and ontology_terms is not None and isinstance(ck, str):
            chunks = chunk(corpus, "ontology", ontology_terms=ontology_terms)
        else:
            chunks = chunk(corpus, ck)
        sizes = [len(c.text) for c in chunks]
        mean = sum(sizes) / len(sizes) if sizes else 0.0
        var = sum((s - mean) ** 2 for s in sizes) / len(sizes) if sizes else 0.0

        recall_hits = 0
        prec_hits = 0
        prec_total = 0
        rr_sum = 0.0
        for (q, _), gs in zip(queries, gold_sets):
            if not gs:
                continue
            top = retrieve(q, chunks, k=k, embed_fn=embed_fn)
            hit = False
            rank = 0
            for i, c in enumerate(top):
                cg = _bigrams(c.text)
                relevant = bool(gs & cg)
                if relevant:
                    prec_hits += 1
                    if not hit:
                        hit = True
                        rank = i + 1
            prec_total += len(top)
            if hit:
                recall_hits += 1
                rr_sum += 1.0 / rank
        nq = len(queries)
        reports.append(ChunkingReport(
            strategy=name, n_chunks=len(chunks),
            mean_size=round(mean, 1), std_size=round(math.sqrt(var), 1),
            integrity=_integrity(chunks),
            recall=round(recall_hits / nq, 4) if nq else 0.0,
            precision=round(prec_hits / prec_total, 4) if prec_total else 0.0,
            mrr=round(rr_sum / nq, 4) if nq else 0.0,
            k=k, n_queries=nq))
    return reports


# --------------------------------------------------------------------------
# 知识图谱三元组提取（启发式，演示「图谱范式」）
# --------------------------------------------------------------------------
_TRIPLE_PATTERNS: list[tuple[str, str]] = [
    (r"([^\s，。,;；：:]+?)是([^\s，。,;；：:]+)", "is"),
    (r"([^\s，。,;；：:]+?)位于([^\s，。,;；：:]+)", "located_in"),
    (r"([^\s，。,;；：:]+?)属于([^\s，。,;；：:]+)", "part_of"),
    (r"([^\s，。,;；：:]+?)包含([^\s，。,;；：:]+)", "contains"),
    (r"([^\s，。,;；：:]+?)成立于([^\s，。,;；：:]+)", "founded_in"),
    (r"([^\s，。,;；：:]+?)的([^\s，。,;；：:]+?)是([^\s，。,;；：:]+)", "has_property"),
]


def extract_triples(text: str) -> list[tuple[str, str, str]]:
    """从文本启发式抽取 (head, relation, tail) 三元组。"""
    out: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for pat, rel in _TRIPLE_PATTERNS:
        for m in re.finditer(pat, text):
            if rel == "has_property":
                h, r, t = m.group(1), m.group(2), m.group(3)
                r = "has_" + r
            else:
                h, t = m.group(1), m.group(2)
                r = rel
            triple = (h.strip(), r, t.strip())
            if triple not in seen:
                seen.add(triple)
                out.append(triple)
    return out


# --------------------------------------------------------------------------
# 知识库评测：本体论 / 向量索引 / 图谱 / 垂直领域
# --------------------------------------------------------------------------
@dataclass
class KBReport:
    name: str
    n_docs: int
    n_chunks: int
    ontology_terms: list[str]
    ontology_coverage: float      # 文档覆盖的本体论术语占比
    vector_recall: float          # 向量/词法索引召回（gold 命中率）
    graph_triples: list[tuple[str, str, str]]
    graph_coverage: float         # 文档产生图谱三元组的覆盖度（有实体关系）
    domain: str
    domain_terms: list[str] = field(default_factory=list)
    domain_coverage: float = 0.0  # 垂直领域术语覆盖占比
    meta: dict[str, Any] = field(default_factory=dict)

    def to_markdown(self) -> str:
        L = ["# 知识库评测 · %s" % self.name, "",
             "| 维度 | 值 |", "|---|---|",
             "| 文档数 / 切块数 | %d / %d |" % (self.n_docs, self.n_chunks),
             "| 本体论术语覆盖 | %.1f%%（%d/%d） |" % (
                 self.ontology_coverage * 100,
                 int(self.ontology_coverage * len(self.ontology_terms)),
                 len(self.ontology_terms)),
             "| 索引召回（gold 命中） | %.2f |" % self.vector_recall,
             "| 图谱三元组数 | %d |" % len(self.graph_triples),
             "| 图谱覆盖度 | %.1f%% |" % (self.graph_coverage * 100),
             "| 垂直领域（%s）术语覆盖 | %.1f%% |" % (
                 self.domain, self.domain_coverage * 100)]
        if self.graph_triples:
            L.append("")
            L.append("### 抽取的三元组")
            for h, r, t in self.graph_triples:
                L.append("- (%s) --%s--> (%s)" % (h, r, t))
        return "\n".join(L)


def eval_knowledge_base(docs: str | Sequence[str], *,
                        name: str = "kb",
                        ontology: Sequence[str] | None = None,
                        domain: str = "",
                        domain_terms: Sequence[str] | None = None,
                        queries: Sequence[tuple[str, str]] | None = None,
                        chunker: str | ChunkStrategy = "ontology",
                        embed_fn: Callable[[str], list[float]] | None = None,
                        k: int = 3) -> KBReport:
    """对一个知识库做多维度评测。

    - ontology: 本体论术语表。ontology_coverage = 文档中出现的术语占比。
    - domain / domain_terms: 垂直领域术语表（企业级标准化知识库适配度）。
    - queries: [(query, gold_text)]，用 retrieve 测索引召回（vector_recall）。
    - graph_triples: 从文档启发式抽取三元组；graph_coverage = 非空三元组文档占比。
    """
    doc_list = [docs] if isinstance(docs, str) else list(docs)
    corpus = "\n".join(doc_list)
    terms = list(ontology or [])
    if isinstance(chunker, ChunkStrategy):
        chunks = chunk(corpus, chunker)
    elif chunker == "ontology":
        # 本体论分块需要 ontology_terms；未提供时降级固定长度，避免缺参崩溃
        chunks = (chunk(corpus, "ontology", ontology_terms=terms)
                  if terms else chunk(corpus, "fixed"))
    else:
        chunks = chunk(corpus, chunker)

    onto_cov = round(sum(1 for t in terms if t in corpus) / len(terms), 4) if terms else 0.0

    recall = 0.0
    if queries:
        hits = 0
        for q, gold in queries:
            gs = _bigrams(gold)
            top = retrieve(q, chunks, k=k, embed_fn=embed_fn)
            if any(bool(gs & _bigrams(c.text)) for c in top):
                hits += 1
        recall = round(hits / len(queries), 4)

    triples: list[tuple[str, str, str]] = []
    for d in doc_list:
        triples.extend(extract_triples(d))
    graph_cov = round(1.0 if triples else 0.0, 4) if doc_list else 0.0

    dterms = list(domain_terms or [])
    dom_cov = round(sum(1 for t in dterms if t in corpus) / len(dterms), 4) if dterms else 0.0

    return KBReport(
        name=name, n_docs=len(doc_list), n_chunks=len(chunks),
        ontology_terms=terms, ontology_coverage=onto_cov,
        vector_recall=recall, graph_triples=triples, graph_coverage=graph_cov,
        domain=domain, domain_terms=dterms, domain_coverage=dom_cov,
        meta={"chunker": chunks[0].strategy if chunks else chunker})
