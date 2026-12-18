# -*- coding: utf-8 -*-
"""Tune —— 把细粒度评测结果翻译成「下一步怎么调」的可执行建议。

评测只是手段，建议才是交付物。本模块做两类 RAG 调参扫描，再合成为建议清单：

1. sweep_chunking(): 切片策略 × 块大小 × 重叠 的网格扫描。
   每行给出 recall@k / precision@k / MRR / 句尾完整性 /
   平均检索上下文（字，≈ token 成本）/ 单查询耗时（ms）。
2. sweep_vector_dims(): 同一语料与查询下的向量维度扫描。
   每行给出 recall@k / MRR / 平均与 p95 查询延迟 / 向量内存估算（float32）。
3. tune_kb(): 两次扫描 + 推荐配置 + 按优先级排序的建议（P0 必须修 / P1 建议 / P2 可选）。

全部纯标准库；默认用字符 ngram hashing 向量作确定性基线（与 embedding["ngrams"] 同源），
接真实 embedding 只需传 embed_fn=make_embedding("api", base_url=..., api_key=..., model=...)，
扫描代码与输出口径不变。

注意：耗时（ms）受机器负载影响，是「同一台机器上的相对比较」；召回 / 上下文 / 内存
估算则完全确定、可复现。
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from .embedding import bag_of_ngrams
from .rag import (_bigrams, _integrity, FixedSizeChunker, OntologyChunker,
                  ParentChildChunker, RecursiveChunker, SentenceChunker, retrieve)

DEFAULT_STRATEGIES = ("fixed", "recursive", "sentence")
DEFAULT_SIZES = (128, 256, 512)
DEFAULT_DIMS = (32, 64, 128, 256, 512)
FLOAT32_BYTES = 4


# --------------------------------------------------------------------------
# 结果数据类
# --------------------------------------------------------------------------
@dataclass
class SweepRow:
    label: str
    strategy: str
    params: dict[str, Any]
    n_chunks: int
    mean_size: float
    integrity: float
    recall: float
    precision: float
    mrr: float
    avg_context_chars: float
    mean_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, "strategy": self.strategy, "params": dict(self.params),
                "n_chunks": self.n_chunks, "mean_size": self.mean_size,
                "integrity": self.integrity, "recall": self.recall,
                "precision": self.precision, "mrr": self.mrr,
                "avg_context_chars": self.avg_context_chars, "mean_ms": self.mean_ms}


@dataclass
class DimRow:
    dim: int
    n_chunks: int
    recall: float
    mrr: float
    mean_ms: float
    p95_ms: float
    est_vector_kb: float
    index_build_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {"dim": self.dim, "n_chunks": self.n_chunks, "recall": self.recall,
                "mrr": self.mrr, "mean_ms": self.mean_ms, "p95_ms": self.p95_ms,
                "est_vector_kb": self.est_vector_kb, "index_build_ms": self.index_build_ms}


@dataclass
class Advice:
    priority: str   # P0 必须修 / P1 建议 / P2 可选
    area: str
    finding: str
    action: str

    def to_dict(self) -> dict[str, str]:
        return {"priority": self.priority, "area": self.area,
                "finding": self.finding, "action": self.action}


@dataclass
class TuneReport:
    """一次调参扫描的完整结果：两张表 + 推荐配置 + 建议。"""
    corpus_chars: int
    n_queries: int
    k: int
    chunk_rows: list[SweepRow] = field(default_factory=list)
    dim_rows: list[DimRow] = field(default_factory=list)
    recommended_chunking: SweepRow | None = None
    recommended_dim: DimRow | None = None
    advice: list[Advice] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "corpus_chars": self.corpus_chars, "n_queries": self.n_queries, "k": self.k,
            "chunk_rows": [r.to_dict() for r in self.chunk_rows],
            "dim_rows": [r.to_dict() for r in self.dim_rows],
            "recommended_chunking": (self.recommended_chunking.to_dict()
                                     if self.recommended_chunking else None),
            "recommended_dim": self.recommended_dim.to_dict() if self.recommended_dim else None,
            "advice": [a.to_dict() for a in self.advice],
            "notes": list(self.notes),
        }

    def to_markdown(self) -> str:
        L = ["# 知识库调参扫描与优化建议", "",
             "语料 %d 字 · %d 条查询 · top_k=%d" % (self.corpus_chars, self.n_queries, self.k), ""]
        L += _md_chunk_table(self.chunk_rows, self.k)
        L += [""]
        L += _md_dim_table(self.dim_rows)
        L += [""]
        L += self._md_recommend()
        L += self._md_advice()
        if self.notes:
            L += ["", "## 备注", ""] + ["- " + n for n in self.notes]
        return "\n".join(L)

    def _md_recommend(self) -> list[str]:
        lines = ["## 推荐配置", ""]
        rec_c = self.recommended_chunking
        rec_d = self.recommended_dim
        if rec_c is not None:
            lines.append("- **切片**：`%s`（召回 %.0f%% · 平均上下文 %.0f 字 · 块数 %d）"
                         % (rec_c.label, rec_c.recall * 100, rec_c.avg_context_chars,
                            rec_c.n_chunks))
        if rec_d is not None:
            lines.append("- **向量维度**：`%d` 维（召回 %.0f%% · p95 %.2f ms · 向量内存 %.1f KB）"
                         % (rec_d.dim, rec_d.recall * 100, rec_d.p95_ms, rec_d.est_vector_kb))
        if rec_c is None and rec_d is None:
            lines.append("- （没有可推荐的配置：扫描结果为空）")
        return lines

    def _md_advice(self) -> list[str]:
        if not self.advice:
            return []
        lines = ["", "## 优化建议（按优先级）", ""]
        for i, a in enumerate(self.advice, 1):
            lines.append("%d. **[%s · %s]** %s" % (i, a.priority, a.area, a.finding))
            lines.append("   - 建议：%s" % a.action)
        return lines


def _md_chunk_table(rows: Sequence[SweepRow], k: int) -> list[str]:
    if not rows:
        return ["## 一、切片方式扫描", "", "（未提供切片策略或语料为空）"]
    ordered = sorted(rows, key=lambda r: (-r.recall, -r.mrr, r.avg_context_chars, r.mean_ms))
    L = ["## 一、切片方式扫描（按召回 → MRR → 省上下文排序）", "",
         "| 配置 | 块数 | 平均块长 | 句尾完整性 | recall@%d | precision | MRR | 平均上下文(字) | 耗时(ms) |"
         % k,
         "|---|---|---|---|---|---|---|---|---|"]
    for r in ordered:
        L.append("| %s | %d | %.1f | %.0f%% | %.0f%% | %.2f | %.3f | %.0f | %.2f |" % (
            r.label, r.n_chunks, r.mean_size, r.integrity * 100, r.recall * 100,
            r.precision, r.mrr, r.avg_context_chars, r.mean_ms))
    L += ["", "口径：recall 命中 = 返回块与标准答案片段共享至少一个 bigram；"
              "平均上下文 ≈ 每次查询喂给大模型的 token 成本代理。"]
    return L


def _md_dim_table(rows: Sequence[DimRow]) -> list[str]:
    if not rows:
        return ["## 二、向量维度扫描", "", "（未扫描：没有查询或语料为空）"]
    L = ["## 二、向量维度扫描", "",
         "| 维度 | 召回 | MRR | 平均耗时(ms) | p95(ms) | 向量内存(KB) | 建索引(ms) |",
         "|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append("| %d | %.0f%% | %.3f | %.3f | %.3f | %.2f | %.2f |" % (
            r.dim, r.recall * 100, r.mrr, r.mean_ms, r.p95_ms, r.est_vector_kb,
            r.index_build_ms))
    L += ["", "口径：向量内存按 float32（%d 字节/维）估算，仅含块向量、不含索引结构开销。"
          % FLOAT32_BYTES]
    return L


# --------------------------------------------------------------------------
# 切片扫描：策略 × 块大小 × 重叠
# --------------------------------------------------------------------------
def _label(strategy: str, params: dict[str, Any]) -> str:
    if not params:
        return strategy
    return "%s(%s)" % (strategy, ",".join("%s=%s" % (k, params[k]) for k in sorted(params)))


def _char_configs(name: str, sizes: Sequence[int], overlaps: Sequence[int]):
    cls = FixedSizeChunker if name == "fixed" else RecursiveChunker
    out = []
    for size in sizes:
        for ov in overlaps:
            if ov < size:
                out.append((cls(chunk_size=int(size), overlap=int(ov)),
                            {"chunk_size": int(size), "overlap": int(ov)}))
    return out


def _configs_for(name: str, sizes: Sequence[int], overlaps: Sequence[int],
                 sentence_counts: Sequence[int], ontology_terms: Sequence[str] | None):
    if name in ("fixed", "recursive"):
        return _char_configs(name, sizes, overlaps)
    if name == "sentence":
        return [(SentenceChunker(max_sentences=int(n)), {"max_sentences": int(n)})
                for n in sentence_counts]
    if name == "parent_child":
        return [(ParentChildChunker(parent_size=int(s) * 2, child_size=int(s)),
                 {"parent_size": int(s) * 2, "child_size": int(s)}) for s in sizes]
    if name == "ontology":
        terms = list(ontology_terms or [])
        size = int(sizes[0]) if sizes else 256
        return [(OntologyChunker(terms, chunk_size=size), {"chunk_size": size, "terms": len(terms)})]
    raise ValueError("未知的切片策略 %r（可用：fixed / sentence / recursive / parent_child / ontology）"
                     % name)


def _score_chunks(chunks, queries, *, k: int, embed_fn=None) -> dict[str, float]:
    """对固定切块做检索打分：召回 / precision / MRR / 上下文成本 / 耗时。"""
    nq = max(1, len(queries))
    recall_hits = prec_hits = prec_total = ctx_chars = 0
    rr_sum = 0.0
    t0 = time.perf_counter()
    for q, gold in queries:
        gs = _bigrams(gold)
        top = retrieve(q, chunks, k=k, embed_fn=embed_fn)
        ctx_chars += sum(len(c.text) for c in top)
        prec_total += len(top)
        rank = 0
        for i, c in enumerate(top):
            if gs & _bigrams(c.text):
                prec_hits += 1
                if not rank:
                    rank = i + 1
        if rank:
            recall_hits += 1
            rr_sum += 1.0 / rank
    elapsed_ms = (time.perf_counter() - t0) * 1000.0 / len(queries) if queries else 0.0
    return {"recall": round(recall_hits / nq, 4),
            "precision": round(prec_hits / prec_total, 4) if prec_total else 0.0,
            "mrr": round(rr_sum / nq, 4),
            "avg_context_chars": round(ctx_chars / nq, 1),
            "mean_ms": round(elapsed_ms, 3)}


def sweep_chunking(docs: str | Sequence[str],
                   queries: Sequence[tuple[str, str]],
                   *, strategies: Sequence[str] = DEFAULT_STRATEGIES,
                   sizes: Sequence[int] = DEFAULT_SIZES,
                   overlaps: Sequence[int] = (0,),
                   sentence_counts: Sequence[int] = (1, 2, 3),
                   ontology_terms: Sequence[str] | None = None,
                   k: int = 3,
                   embed_fn: Callable[[str], list[float]] | None = None) -> list[SweepRow]:
    """切片网格扫描：每种（策略, 块大小, 重叠）一行，指标可与报告逐项对照。"""
    corpus = docs if isinstance(docs, str) else "\n".join(docs)
    if not corpus.strip():
        return []
    qs = [(str(q), str(g)) for q, g in queries]
    rows: list[SweepRow] = []
    for name in strategies:
        for inst, params in _configs_for(name, sizes, overlaps, sentence_counts, ontology_terms):
            chunks = inst.split(corpus)
            sizes_ = [len(c.text) for c in chunks]
            mean = sum(sizes_) / len(sizes_) if sizes_ else 0.0
            met = _score_chunks(chunks, qs, k=k, embed_fn=embed_fn)
            rows.append(SweepRow(
                label=_label(name, params), strategy=name, params=dict(params),
                n_chunks=len(chunks), mean_size=round(mean, 1),
                integrity=_integrity(chunks), recall=met["recall"],
                precision=met["precision"], mrr=met["mrr"],
                avg_context_chars=met["avg_context_chars"], mean_ms=met["mean_ms"]))
    return rows


# --------------------------------------------------------------------------
# 向量维度扫描
# --------------------------------------------------------------------------
def _dim_embedder(dim: int) -> Callable[[str], list[float]]:
    def _embed(text: str) -> list[float]:
        return bag_of_ngrams(text, dim=dim)
    return _embed


def _p95(samples: Sequence[float]) -> float:
    if not samples:
        return 0.0
    s = sorted(samples)
    idx = max(0, min(len(s) - 1, int(math.ceil(0.95 * len(s))) - 1))
    return round(s[idx], 3)


def _time_queries(qs, texts, vecs, embed, *, k: int, repeats: int):
    """逐查询计时 + 判定命中（同一份 chunk 文本，固定维度下重复 repeats 轮）。"""
    nq = max(1, len(qs))
    hits = 0
    rr_sum = 0.0
    times: list[float] = []
    rounds = max(1, int(repeats))
    for _ in range(rounds):
        for q, gold in qs:
            t0 = time.perf_counter()
            qv = embed(q)
            scored = [(sum(a * b for a, b in zip(qv, v)), i) for i, v in enumerate(vecs)]
            scored.sort(key=lambda x: -x[0])
            top = [i for _, i in scored[:k]]
            times.append((time.perf_counter() - t0) * 1000.0)
            gs = _bigrams(gold)
            rank = next((r for r, i in enumerate(top, 1) if gs & _bigrams(texts[i])), 0)
            if rank:
                hits += 1
                rr_sum += 1.0 / rank
    total = nq * rounds
    return (round(hits / total, 4), round(rr_sum / total, 4),
            round(sum(times) / len(times), 3) if times else 0.0, _p95(times))


def sweep_vector_dims(docs: str | Sequence[str],
                      queries: Sequence[tuple[str, str]],
                      *, dims: Sequence[int] = DEFAULT_DIMS,
                      chunk_size: int = 256,
                      k: int = 3,
                      repeats: int = 3) -> list[DimRow]:
    """向量维度扫描：同一语料/查询，逐维度量召回、p95 延迟与 float32 内存估算。"""
    corpus = docs if isinstance(docs, str) else "\n".join(docs)
    qs = [(str(q), str(g)) for q, g in queries if str(g).strip()]
    if not qs:
        return []
    chunks = RecursiveChunker(chunk_size=int(chunk_size)).split(corpus)
    texts = [c.text for c in chunks]
    rows: list[DimRow] = []
    for dim in dims:
        d = int(dim)
        if d <= 0:
            raise ValueError("向量维度必须是正整数，收到 %r" % (dim,))
        embed = _dim_embedder(d)
        t0 = time.perf_counter()
        vecs = [embed(t) for t in texts]
        build_ms = (time.perf_counter() - t0) * 1000.0
        recall, mrr, mean_ms, p95_ms = _time_queries(qs, texts, vecs, embed, k=k,
                                                     repeats=repeats)
        rows.append(DimRow(dim=d, n_chunks=len(texts), recall=recall, mrr=mrr,
                           mean_ms=mean_ms, p95_ms=p95_ms,
                           est_vector_kb=round(len(texts) * d * FLOAT32_BYTES / 1024.0, 2),
                           index_build_ms=round(build_ms, 2)))
    return rows


# --------------------------------------------------------------------------
# 推荐与建议
# --------------------------------------------------------------------------
def recommend_chunking(rows: Sequence[SweepRow], *, tolerance: float = 0.01) -> SweepRow | None:
    """召回不显著下降的前提下，优先 MRR，再选上下文（token 成本）最省的配置。"""
    if not rows:
        return None
    best_recall = max(r.recall for r in rows)
    ok = [r for r in rows if r.recall >= best_recall - tolerance]
    return max(ok, key=lambda r: (round(r.mrr, 2), -r.avg_context_chars, -r.mean_ms))


def recommend_dim(rows: Sequence[DimRow], *, tolerance: float = 0.02) -> DimRow | None:
    """召回与 MRR 都不显著下降的前提下，选维度最低（内存/耗时最小）的一行。"""
    if not rows:
        return None
    best_recall = max(r.recall for r in rows)
    best_mrr = max(r.mrr for r in rows)
    ok = [r for r in rows if r.recall >= best_recall - tolerance
          and r.mrr >= best_mrr - tolerance]
    pool = ok or list(rows)
    return min(pool, key=lambda r: (r.dim, r.est_vector_kb, r.mean_ms))


def _chunk_advice(rows: Sequence[SweepRow], rec: SweepRow | None, k: int) -> list[Advice]:
    out: list[Advice] = []
    if not rows or rec is None:
        return out
    best_recall = max(r.recall for r in rows)
    if best_recall < 0.6:
        out.append(Advice(
            "P0", "检索召回",
            "所有切片配置里最高 recall@%d 只有 %.0f%%——不是切片能救的" % (k, best_recall * 100),
            "先提高 top_k；给 eval_knowledge_base 补 ontology 术语；或换 RRF 混合检索（BM25+向量）"))
    elif best_recall < 0.9:
        out.append(Advice(
            "P1", "检索召回",
            "最高 recall@%d = %.0f%%，仍有 %.0f%% 的查询没命中" % (
                k, best_recall * 100, (1 - best_recall) * 100),
            "把 top_k 从 %d 加到 %d 复测；命中仍低就加 ontology 术语或 RRF 混合检索" % (k, k + 2)))
    worst_ctx = max(r.avg_context_chars for r in rows if r.recall >= best_recall - 0.01)
    if rec.avg_context_chars > 0 and worst_ctx >= rec.avg_context_chars * 1.5:
        saved = (1 - rec.avg_context_chars / worst_ctx) * 100
        out.append(Advice(
            "P1", "Token 成本",
            "召回同为 %.0f%% 的配置里，平均上下文从 %.0f 字到 %.0f 字（相差 %.0f%%）" % (
                best_recall * 100, worst_ctx, rec.avg_context_chars, saved),
            "选 `%s`：召回不降、每次查询少喂约 %.0f%% 上下文 token" % (rec.label, saved)))
    k_last = [r for r in rows if r.strategy == "fixed" and r.params.get("overlap", 0) > 0]
    if k_last and all(_overlap_gain_zero(r, rows) for r in k_last):
        out.append(Advice(
            "P2", "切片参数",
            "fixed 切片加 overlap 没有带来任何召回提升（%d 个重叠配置均与 overlap=0 持平）"
            % len(k_last),
            "保持 overlap=0，避免为重复内容多付上下文 token"))
    if best_recall >= 0.999:
        out.append(Advice(
            "P2", "召回饱和",
            "最优配置召回率为 100%，继续调切片/维度只影响延迟与成本",
            "采用推荐配置 `%s`，把调参精力转到检索延迟与上下文成本" % rec.label))
    fixed = [r for r in rows if r.strategy == "fixed"]
    if fixed and min(r.integrity for r in fixed) < 0.8:
        out.append(Advice(
            "P1", "切片完整性",
            "fixed 切片的句尾完整性只有 %.0f%%（块边界落在句中）"
            % (min(r.integrity for r in fixed) * 100),
            "改用 sentence / recursive 切片，或给 fixed 加 overlap，避免语义被拦腰切断"))
    return out


def _overlap_gain_zero(row: SweepRow, rows: Sequence[SweepRow]) -> bool:
    base = next((r for r in rows if r.strategy == row.strategy
                 and r.params.get("chunk_size") == row.params.get("chunk_size")
                 and r.params.get("overlap") == 0), None)
    return base is not None and row.recall <= base.recall and row.mrr <= base.mrr


def _dim_advice(rows: Sequence[DimRow], rec: DimRow | None, *, tolerance: float = 0.02) -> list[Advice]:
    out: list[Advice] = []
    if not rows:
        return out
    best = max(rows, key=lambda r: (r.recall, r.mrr))
    if best.recall < 0.6:
        out.append(Advice(
            "P1", "向量维度",
            "最高维 %d 的召回也只有 %.0f%%" % (best.dim, best.recall * 100),
            "先看切片/混合检索；换真实 embedding 后端（make_embedding('api', ...)）再扫一轮维度"))
    if rec is None:
        return out
    if rec.dim < best.dim:
        mem_saved = (1 - rec.est_vector_kb / best.est_vector_kb) * 100 if best.est_vector_kb else 0.0
        lat = (1 - rec.p95_ms / best.p95_ms) * 100 if best.p95_ms else 0.0
        out.append(Advice(
            "P1", "向量维度",
            "维度 %d → %d：召回 %.0f%% → %.0f%%（差 ≤ %.0f pt），向量内存省 %.0f%%，"
            "p95 延迟 %.3f → %.3f ms" % (best.dim, rec.dim, best.recall * 100,
                                        rec.recall * 100, tolerance * 100, mem_saved,
                                        best.p95_ms, rec.p95_ms),
            "采用 %d 维：召回不掉、存储与查询耗时都更低（延迟实测降幅 %.0f%%）" % (rec.dim, lat)))
    elif rec.dim == min(r.dim for r in rows):
        out.append(Advice(
            "P2", "向量维度",
            "最小维度 %d 已与最高维召回持平（%.0f%%）" % (rec.dim, rec.recall * 100),
            "可继续尝试更低维，或用乘积量化（PQIndex）进一步压内存与延迟"))
    return out


def _note_default_backend(embed_fn: Callable[[str], list[float]] | None) -> list[str]:
    if embed_fn is not None:
        return []
    return ["切片扫描与向量维度扫描使用内置 ngram hashing 向量（确定性基线）；"
            "接真实 embedding 后端请传 embed_fn=make_embedding('api', ...) 后重跑。"]


# --------------------------------------------------------------------------
# 一步到位：扫描 + 建议
# --------------------------------------------------------------------------
def tune_kb(docs: str | Sequence[str],
            queries: Sequence[tuple[str, str]],
            *, strategies: Sequence[str] = DEFAULT_STRATEGIES,
            sizes: Sequence[int] = DEFAULT_SIZES,
            overlaps: Sequence[int] = (0,),
            sentence_counts: Sequence[int] = (1, 2, 3),
            ontology_terms: Sequence[str] | None = None,
            dims: Sequence[int] = DEFAULT_DIMS,
            chunk_size: int = 256,
            k: int = 3,
            repeats: int = 3,
            tolerance: float = 0.02,
            embed_fn: Callable[[str], list[float]] | None = None) -> TuneReport:
    """扫描「切片方式」与「向量维度」，给出推荐配置与按优先级排序的优化建议。"""
    corpus = docs if isinstance(docs, str) else "\n".join(docs)
    qs = [(str(q), str(g)) for q, g in queries]
    chunk_rows = sweep_chunking(corpus, qs, strategies=strategies, sizes=sizes,
                                overlaps=overlaps, sentence_counts=sentence_counts,
                                ontology_terms=ontology_terms, k=k, embed_fn=embed_fn)
    dim_rows = (sweep_vector_dims(corpus, qs, dims=dims, chunk_size=chunk_size, k=k,
                                  repeats=repeats) if qs else [])
    rec_c = recommend_chunking(chunk_rows)
    rec_d = recommend_dim(dim_rows, tolerance=tolerance)
    advice = _chunk_advice(chunk_rows, rec_c, k) + _dim_advice(dim_rows, rec_d,
                                                               tolerance=tolerance)
    advice.sort(key=lambda a: a.priority)
    return TuneReport(corpus_chars=len(corpus), n_queries=len(qs), k=k,
                      chunk_rows=chunk_rows, dim_rows=dim_rows,
                      recommended_chunking=rec_c, recommended_dim=rec_d,
                      advice=advice, notes=_note_default_backend(embed_fn))