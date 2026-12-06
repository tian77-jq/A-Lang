"""算法库（v0.14）—— 检索加速 / 降维 / 聚类，附「应用型算法介绍」。

设计思想（应用型，非计算机专业也能看懂）：
    A-Lang 不要求用户手搓算法的每一行代码，只要求用户知道「这个算法解决什么问题、
    能带来什么提升」。所以每个算法都带一段人话元数据：

        Algorithm(name, title, category, problem, benefit, how, complexity, tags)

    底层复杂度（协方差、JL 引理、Lloyd 迭代、乘积量化的 ADC）全部藏起来，
    用户只看到「检索慢 → 用 IVF/PQ 加速 → 快 N 倍」这一层。

纯标准库、确定性（seed 可复现），零第三方依赖。向量用 list[float]（L2 空间）。
"""
from __future__ import annotations

import math
import random
import re
import time
from dataclasses import dataclass, field
from typing import Sequence


# --------------------------------------------------------------------------
# 基础线性代数（list[float] 上的点积 / 距离 / 余弦）
# --------------------------------------------------------------------------
def dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def norm(a: Sequence[float]) -> float:
    return math.sqrt(sum(x * x for x in a))


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    na, nb = norm(a), norm(b)
    if na == 0 or nb == 0:
        return 0.0
    return dot(a, b) / (na * nb)


def _sq_dist(a: Sequence[float], b: Sequence[float]) -> float:
    return sum((x - y) * (x - y) for x, y in zip(a, b))


def _dist(a: Sequence[float], b: Sequence[float]) -> float:
    return math.sqrt(_sq_dist(a, b))


def _mean(vecs: Sequence[Sequence[float]]) -> list[float]:
    if not vecs:
        return []
    d = len(vecs[0])
    n = len(vecs)
    return [sum(v[i] for v in vecs) / n for i in range(d)]


# --------------------------------------------------------------------------
# 降维：随机投影（快） + PCA（准）—— fit/transform 可复用变换
# --------------------------------------------------------------------------
class Reducer:
    """降维变换基类。fit 学习变换后，可对任意「新向量」复用同一变换。

    关键点：检索场景里，语料和查询必须用同一个变换（同一个投影矩阵 / 同一组
    主成分），否则两边落在不同空间、距离失效。
    """

    def fit(self, vectors: Sequence[Sequence[float]]) -> "Reducer":
        raise NotImplementedError

    def transform(self, vector: Sequence[float]) -> list[float]:
        raise NotImplementedError

    def fit_transform(self, vectors: Sequence[Sequence[float]]) -> list[list[float]]:
        self.fit(vectors)
        return [self.transform(v) for v in vectors]


class RandomProjectionReducer(Reducer):
    """高斯随机投影（Johnson-Lindenstrauss 引理保证距离近似）。快、确定（seed 可复现）。"""

    def __init__(self, target_dim: int, seed: int | None = None) -> None:
        self.target_dim = target_dim
        self.seed = seed
        self.d = 0
        self.R: list[list[float]] = []

    def fit(self, vectors: Sequence[Sequence[float]]) -> "RandomProjectionReducer":
        if not vectors:
            return self
        self.d = len(vectors[0])
        if self.target_dim >= self.d:
            self.R = []
            return self
        rng = random.Random(self.seed)
        scale = 1.0 / math.sqrt(self.target_dim)
        self.R = [[rng.gauss(0.0, 1.0) * scale for _ in range(self.target_dim)]
                  for _ in range(self.d)]
        return self

    def transform(self, vector: Sequence[float]) -> list[float]:
        if not self.R:
            return list(vector)[:self.target_dim]
        return [sum(vector[i] * self.R[i][j] for i in range(self.d))
                for j in range(self.target_dim)]


class PCAReducer(Reducer):
    """PCA 主成分降维：协方差矩阵幂迭代 + 收缩，纯标准库（无 numpy）。"""

    def __init__(self, target_dim: int, max_iter: int = 50,
                 seed: int | None = None) -> None:
        self.target_dim = target_dim
        self.max_iter = max_iter
        self.seed = seed
        self.d = 0
        self.mean: list[float] = []
        self.comps: list[list[float]] = []

    def fit(self, vectors: Sequence[Sequence[float]]) -> "PCAReducer":
        n = len(vectors)
        self.comps = []
        self.mean = []
        if n == 0:
            return self
        self.d = len(vectors[0])
        if self.target_dim >= self.d:
            return self
        self.mean = _mean(vectors)
        X = [[vectors[j][i] - self.mean[i] for i in range(self.d)] for j in range(n)]
        rng = random.Random(self.seed)
        for _ in range(self.target_dim):
            v = [rng.gauss(0.0, 1.0) for _ in range(self.d)]
            nv = norm(v) or 1.0
            v = [x / nv for x in v]
            for _ in range(self.max_iter):
                Xv = [dot(row, v) for row in X]
                Cv = [sum(X[j][i] * Xv[j] for j in range(n)) for i in range(self.d)]
                ncv = norm(Cv)
                if ncv < 1e-12:
                    break
                new_v = [c / ncv for c in Cv]
                if _dist(new_v, v) < 1e-9:
                    v = new_v
                    break
                v = new_v
            self.comps.append(v)
            for j in range(n):
                proj = dot(X[j], v)
                X[j] = [X[j][i] - proj * v[i] for i in range(self.d)]
        return self

    def transform(self, vector: Sequence[float]) -> list[float]:
        if not self.comps:
            return list(vector)[:self.target_dim]
        centered = [vector[i] - self.mean[i] for i in range(self.d)]
        return [dot(centered, c) for c in self.comps]


def fit_reducer(vectors: Sequence[Sequence[float]], target_dim: int,
                method: str = "rp", seed: int | None = None,
                max_iter: int = 50) -> Reducer:
    """拟合一个降维变换（fit 后 transform 可复用）。method="rp"（快）/"pca"（准）。"""
    if method in ("rp", "random_projection", "random"):
        return RandomProjectionReducer(target_dim, seed=seed).fit(vectors)
    if method in ("pca",):
        return PCAReducer(target_dim, max_iter=max_iter, seed=seed).fit(vectors)
    raise ValueError("未知降维方法 %r（可用：rp / pca）" % method)


def random_projection(vectors: Sequence[Sequence[float]], target_dim: int,
                      seed: int | None = None) -> list[list[float]]:
    """高斯随机投影降维（批量，fit_transform 的便捷封装）。"""
    return RandomProjectionReducer(target_dim, seed=seed).fit_transform(vectors)


def pca_reduce(vectors: Sequence[Sequence[float]], target_dim: int,
               max_iter: int = 50, seed: int | None = None) -> list[list[float]]:
    """PCA 主成分降维（批量，fit_transform 的便捷封装）。"""
    return PCAReducer(target_dim, max_iter=max_iter, seed=seed).fit_transform(vectors)


def reduce_dims(vectors: Sequence[Sequence[float]], target_dim: int,
                method: str = "rp", seed: int | None = None,
                max_iter: int = 50) -> list[list[float]]:
    """统一降维入口。method="rp"（随机投影，快）或 "pca"（主成分，准）。"""
    reducer = fit_reducer(vectors, target_dim, method, seed=seed, max_iter=max_iter)
    return [reducer.transform(v) for v in vectors]


# --------------------------------------------------------------------------
# 聚类：k-means（k-means++ 初始化 + Lloyd 迭代）
# --------------------------------------------------------------------------
@dataclass
class KMeansResult:
    labels: list[int]
    centroids: list[list[float]]
    inertia: float

    def __repr__(self) -> str:
        return "<KMeans k=%d inertia=%.4f>" % (len(self.centroids), self.inertia)


def kmeans(vectors: Sequence[Sequence[float]], k: int, *,
           seed: int | None = None, max_iter: int = 100,
           tol: float = 1e-4) -> KMeansResult:
    """k-means 聚类（k-means++ 初始化）。

    - 应用：把语义相近的切片/向量聚成一组，用于倒排索引分桶（IVF）、
      产品量化的码本、或对知识库做「语义聚类概览」。
    - 复杂度：O(n·k·d·max_iter)。
    """
    n = len(vectors)
    if n == 0:
        return KMeansResult([], [], 0.0)
    if k <= 0:
        raise ValueError("k 必须 > 0")
    d = len(vectors[0])
    k = min(k, n)
    rng = random.Random(seed)

    # k-means++ 初始化
    centers_idx = [rng.randrange(n)]
    while len(centers_idx) < k:
        dists = [min(_sq_dist(vectors[i], vectors[c]) for c in centers_idx)
                 for i in range(n)]
        total = sum(dists)
        if total <= 0:
            # 有重复点，随机挑一个未选的
            remain = [i for i in range(n) if i not in centers_idx]
            centers_idx.append(rng.choice(remain) if remain else rng.randrange(n))
            continue
        r = rng.random() * total
        acc = 0.0
        for i, dd in enumerate(dists):
            acc += dd
            if acc >= r:
                if i not in centers_idx:
                    centers_idx.append(i)
                else:
                    remain = [j for j in range(n) if j not in centers_idx]
                    centers_idx.append(rng.choice(remain) if remain else i)
                break
        else:
            remain = [j for j in range(n) if j not in centers_idx]
            centers_idx.append(rng.choice(remain) if remain else 0)

    centroids = [list(vectors[i]) for i in centers_idx]
    labels = [0] * n
    for _ in range(max_iter):
        new_labels = [min(range(k), key=lambda c: _sq_dist(vectors[i], centroids[c]))
                      for i in range(n)]
        new_centroids = [[0.0] * d for _ in range(k)]
        counts = [0] * k
        for i, lab in enumerate(new_labels):
            counts[lab] += 1
            for j in range(d):
                new_centroids[lab][j] += vectors[i][j]
        for c in range(k):
            if counts[c]:
                new_centroids[c] = [x / counts[c] for x in new_centroids[c]]
            else:
                new_centroids[c] = list(centroids[c])
        moved = max(_dist(new_centroids[c], centroids[c]) for c in range(k))
        converged = new_labels == labels
        centroids = new_centroids
        labels = new_labels
        if converged or moved < tol:
            break

    inertia = sum(_sq_dist(vectors[i], centroids[labels[i]]) for i in range(n))
    return KMeansResult(labels, centroids, inertia)


# --------------------------------------------------------------------------
# 检索加速：IVF 倒排桶 + PQ 乘积量化
# --------------------------------------------------------------------------
class IVFIndex:
    """倒排文件索引（Inverted File）：先粗聚类分桶，查询只搜最近的 nprobe 个桶。

    - 应用：百万级向量暴力检索太慢 → 用 IVF 把搜索范围从「全部」缩到「若干桶」，
      快一个数量级，召回几乎不降。
    """

    def __init__(self, centroids: list[list[float]],
                 inverted: list[list[int]], vectors: list[list[float]]) -> None:
        self.centroids = centroids
        self.inverted = inverted
        self.vectors = vectors

    @classmethod
    def build(cls, vectors: Sequence[Sequence[float]], *,
              n_clusters: int | None = None, seed: int | None = None) -> "IVFIndex":
        n = len(vectors)
        if n == 0:
            return cls([], [], [])
        if n_clusters is None:
            n_clusters = max(1, int(math.sqrt(n)))
        res = kmeans(vectors, n_clusters, seed=seed)
        inverted: list[list[int]] = [[] for _ in res.centroids]
        for i, lab in enumerate(res.labels):
            inverted[lab].append(i)
        return cls(res.centroids, inverted, [list(v) for v in vectors])

    def search(self, query: Sequence[float], k: int, nprobe: int = 1) -> list[int]:
        """返回最相似的 k 个向量的下标（在 nprobe 个最近桶内精确排序）。"""
        if not self.vectors or k <= 0:
            return []
        nprobe = max(1, min(nprobe, len(self.centroids)))
        order = sorted(range(len(self.centroids)),
                       key=lambda c: _sq_dist(query, self.centroids[c]))[:nprobe]
        cands: set[int] = set()
        for c in order:
            cands.update(self.inverted[c])
        scored = sorted(cands, key=lambda i: _sq_dist(query, self.vectors[i]))
        return scored[:k]


class PQIndex:
    """乘积量化（Product Quantization）：把向量切成 m 段、各段做 k-means 码本，
    向量存成 m 个码（int），用 ADC（非对称距离计算）近似距离。

    - 应用：向量太多、内存吃紧 → PQ 把浮点向量压成短码，内存省几十倍、
      距离查表极快，精度小幅下降。
    """

    def __init__(self, m: int, sub: int,
                 centroids_per_sub: list[list[list[float]]],
                 codes: list[list[int]]) -> None:
        self.m = m
        self.sub = sub
        self.centroids_per_sub = centroids_per_sub
        self.codes = codes

    @classmethod
    def build(cls, vectors: Sequence[Sequence[float]], *,
              m: int = 4, ksub: int = 256,
              seed: int | None = None) -> "PQIndex":
        n = len(vectors)
        if n == 0:
            return cls(0, 0, [], [])
        d = len(vectors[0])
        sub = max(1, d // m)
        ksub = min(ksub, n)
        centroids_per_sub: list[list[list[float]]] = []
        codes_per_sub: list[list[int]] = []
        for s in range(m):
            subvecs = [list(v[s * sub:(s + 1) * sub]) for v in vectors]
            res = kmeans(subvecs, ksub, seed=seed)
            centroids_per_sub.append(res.centroids)
            codes_per_sub.append(res.labels)
        # 转置成 per-vector 的码
        codes = [[codes_per_sub[s][i] for s in range(m)] for i in range(n)]
        return cls(m, sub, centroids_per_sub, codes)

    def search(self, query: Sequence[float], k: int) -> list[int]:
        if not self.codes or k <= 0:
            return []
        # 预计算查询每段到该段各码心的距离表（ADC）
        tables: list[list[float]] = []
        for s in range(self.m):
            qs = query[s * self.sub:(s + 1) * self.sub]
            tables.append([_sq_dist(qs, c) for c in self.centroids_per_sub[s]])
        scored: list[tuple[float, int]] = []
        for i, code in enumerate(self.codes):
            dist = sum(tables[s][code[s]] for s in range(self.m))
            scored.append((dist, i))
        scored.sort()
        return [i for _, i in scored[:k]]


# --------------------------------------------------------------------------
# 统一加速入口 + 基准对比
# --------------------------------------------------------------------------
def build_index(vectors: Sequence[Sequence[float]], kind: str = "flat",
                **kw: object):
    """构建检索索引：kind ∈ {flat, ivf, pq}。

    - flat：暴力（精确，最慢）
    - ivf：倒排桶（近似，快，需 nprobe 调召回）
    - pq：乘积量化（近似，内存省，ADC 查表）
    """
    vecs = [list(v) for v in vectors]
    if kind == "flat":
        return FlatIndex(vecs)
    if kind == "ivf":
        return IVFIndex.build(vecs, n_clusters=kw.get("n_clusters"),   # type: ignore[arg-type]
                              seed=kw.get("seed"))                     # type: ignore[arg-type]
    if kind == "pq":
        return PQIndex.build(vecs, m=kw.get("m", 4),                    # type: ignore[arg-type]
                             ksub=kw.get("ksub", 256),                  # type: ignore[arg-type]
                             seed=kw.get("seed"))                       # type: ignore[arg-type]
    raise ValueError("未知索引 %r（可用：flat / ivf / pq）" % kind)


class FlatIndex:
    """暴力精确检索基线（对比基准）。"""

    def __init__(self, vectors: list[list[float]]) -> None:
        self.vectors = vectors

    def search(self, query: Sequence[float], k: int) -> list[int]:
        if not self.vectors or k <= 0:
            return []
        return sorted(range(len(self.vectors)),
                      key=lambda i: _sq_dist(query, self.vectors[i]))[:k]


@dataclass
class SearchBenchmark:
    method: str
    qps: float               # 每秒查询数（检索吞吐）
    avg_ms: float            # 单次平均耗时
    n_results: int
    exact_recall: float      # 相对 flat 精确 top-k 的召回
    speedup: float           # 相对 flat 的加速比

    def to_dict(self) -> dict[str, float | str | int]:
        return {
            "method": self.method,
            "qps": round(self.qps, 1),
            "avg_ms": round(self.avg_ms, 3),
            "n_results": self.n_results,
            "exact_recall": round(self.exact_recall, 4),
            "speedup": round(self.speedup, 2),
        }


def benchmark_search(vectors: Sequence[Sequence[float]],
                     queries: Sequence[Sequence[float]], *,
                     k: int = 5, methods: Sequence[str] = ("flat", "ivf", "pq"),
                     n_clusters: int | None = None,
                     m: int = 4, ksub: int = 256,
                     nprobe: int = 1, seed: int | None = None) -> list[SearchBenchmark]:
    """对同一组向量/查询，横向对比 flat / ivf / pq 的检索吞吐与召回。

    - 返回每个方法的 qps / 平均耗时 / 相对 flat 的召回 / 加速比。
    - 这是「检索加速算法」的可视化证据：一看就知道快多少、丢多少。
    """
    vecs = [list(v) for v in vectors]
    flat = FlatIndex(vecs)
    # 基准与 flat 计时合并成一次循环：原来对同一组查询跑了 40 遍，白花一倍时间
    t0 = time.perf_counter()
    ground = [flat.search(q, k) for q in queries]
    flat_elapsed = time.perf_counter() - t0
    nq = len(queries)
    flat_qps = nq / flat_elapsed if flat_elapsed > 0 else 0.0

    # 按需构建：只测 flat 时不该付 IVF/PQ 的 kmeans 代价
    # （400×16 维做 PQ 的 4 段 k-means 是 20 多秒，但 flat 检索本身只有毫秒级）
    builders: dict[str, Any] = {
        "flat": lambda: flat,
        "ivf": lambda: IVFIndex.build(vecs, n_clusters=n_clusters, seed=seed),
        "pq": lambda: PQIndex.build(vecs, m=m, ksub=ksub, seed=seed),
    }
    out: list[SearchBenchmark] = []
    for method in methods:
        if method not in builders:
            continue
        idx = builders[method]()
        t0 = time.perf_counter()
        results = [idx.search(q, k) for q in queries]
        elapsed = time.perf_counter() - t0
        if method == "flat":
            recall = 1.0
        else:
            recall = sum(len(set(r) & set(g)) / len(g)
                         for r, g in zip(results, ground) if g) / max(1, nq)
        qps = nq / elapsed if elapsed > 0 else 0.0
        speedup = (qps / flat_qps) if flat_qps > 0 else 0.0
        out.append(SearchBenchmark(
            method=method, qps=qps, avg_ms=(elapsed / nq * 1000) if nq else 0.0,
            n_results=len(results[0]) if results else 0,
            exact_recall=recall, speedup=speedup))
    return out


# --------------------------------------------------------------------------
# 检索算法：BM25 词法打分 + RRF 混合融合（纯标准库，确定性）
# --------------------------------------------------------------------------
_TOKEN_ASCII = re.compile(r"[a-zA-Z0-9_]+")


def tokenize(text: str) -> list[str]:
    """中英混排分词：英文按词、中文按字符 bigram（无需分词器，确定性可复现）。"""
    low = text.lower()
    toks = _TOKEN_ASCII.findall(low)
    cjk = "".join(ch for ch in low if "\u4e00" <= ch <= "\u9fff")
    toks.extend(cjk[i:i + 2] for i in range(max(0, len(cjk) - 1)))
    if len(cjk) == 1:
        toks.append(cjk)
    return toks


class BM25Index:
    """BM25（Okapi）词法检索：TF 饱和 + 文档长度归一 + IDF。

    为什么它至今仍是 RAG 的第一道基线：向量检索擅长语义相近，
    但对编号、型号、专有名词这类「字面必须命中」的查询反而更弱；
    BM25 恰好补这一块，所以生产系统常用「BM25 + 向量」双路召回。
    """

    def __init__(self, docs: Sequence[str], *, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.docs = list(docs)
        self.tfs: list[dict[str, int]] = []
        self.lengths: list[int] = []
        df: dict[str, int] = {}
        for d in self.docs:
            toks = tokenize(d)
            tf: dict[str, int] = {}
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
            self.tfs.append(tf)
            self.lengths.append(len(toks))
            for t in tf:
                df[t] = df.get(t, 0) + 1
        n = len(self.docs)
        self.avgdl = (sum(self.lengths) / n) if n else 0.0
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5))
                    for t, c in df.items()}

    def scores(self, query: str) -> list[float]:
        q = tokenize(query)
        out: list[float] = []
        for i, tf in enumerate(self.tfs):
            dl = self.lengths[i] or 1
            s = 0.0
            for t in q:
                f = tf.get(t)
                if not f:
                    continue
                denom = f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                s += self.idf.get(t, 0.0) * f * (self.k1 + 1) / denom
            out.append(s)
        return out

    def search(self, query: str, k: int = 3) -> list[int]:
        """返回 top-k 文档下标（按 BM25 分数降序，0 分不返回）。"""
        scored = [(s, i) for i, s in enumerate(self.scores(query)) if s > 0]
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [i for _, i in scored[:k]]


def rrf_fuse(rankings: Sequence[Sequence[int]], *, k: int = 60,
             top: int | None = None) -> list[int]:
    """Reciprocal Rank Fusion：把多路召回的排名融合成一个排名。

    score(d) = Σ 1/(k + rank_i(d))。只用排名不用分数，因此不同量纲的
    检索器（BM25 分数、余弦相似度）可以直接混，不需要调权重。
    """
    acc: dict[int, float] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking, 1):
            acc[doc] = acc.get(doc, 0.0) + 1.0 / (k + rank)
    fused = sorted(acc.items(), key=lambda x: (-x[1], x[0]))
    ids = [d for d, _ in fused]
    return ids[:top] if top else ids


class UCB1Selector:
    """UCB1 老虎机：在「已证明好用」和「还没试过」的工具/策略之间做选择。

    智能体有多个可选工具/提示版本时，用它在线选：每次选一个、拿到奖励后更新。
    与贪心（永远选当前均值最高）相比，UCB 会主动给冷门项机会，避免早期误判。
    """

    def __init__(self, arms: Sequence[str]) -> None:
        if not arms:
            raise ValueError("UCB1Selector 需要至少一个臂")
        self.arms = list(arms)
        self.n = {a: 0 for a in self.arms}
        self.total = {a: 0.0 for a in self.arms}
        self.t = 0

    def select(self) -> str:
        for a in self.arms:
            if self.n[a] == 0:
                return a
        log_t = math.log(max(2, self.t))
        return max(self.arms,
                   key=lambda a: self.total[a] / self.n[a]
                   + (2.0 * log_t / self.n[a]) ** 0.5)

    def update(self, arm: str, reward: float) -> None:
        if arm not in self.n:
            raise KeyError("未知臂 %r" % arm)
        self.n[arm] += 1
        self.total[arm] += float(reward)
        self.t += 1

    def stats(self) -> dict[str, dict[str, float]]:
        return {a: {"n": self.n[a],
                    "mean": round(self.total[a] / self.n[a], 4) if self.n[a] else 0.0}
                for a in self.arms}


@dataclass
class RetrievalRow:
    method: str
    recall: float
    mrr: float
    avg_context_chars: float
    mean_ms: float

    def to_dict(self) -> dict[str, object]:
        return {"method": self.method, "recall": self.recall, "mrr": self.mrr,
                "avg_context_chars": self.avg_context_chars, "mean_ms": self.mean_ms}


@dataclass
class RetrievalBenchmark:
    """一次检索算法横向对比的结果。"""
    corpus_chars: int
    n_queries: int
    k: int
    rows: list[RetrievalRow] = field(default_factory=list)

    def best(self, key: str = "recall") -> RetrievalRow | None:
        return max(self.rows, key=lambda r: getattr(r, key), default=None)

    def to_markdown(self) -> str:
        L = ["# 检索算法横向对比", "",
             "语料 %d 字 · %d 条查询 · top_k=%d" % (
                 self.corpus_chars, self.n_queries, self.k), "",
             "| 算法 | 召回率 | MRR | 平均上下文(字) | 平均耗时(ms) |",
             "|---|---|---|---|---|"]
        for r in sorted(self.rows, key=lambda x: (-x.recall, x.avg_context_chars)):
            L.append("| %s | %.1f%% | %.3f | %.0f | %.2f |" % (
                r.method, r.recall * 100, r.mrr, r.avg_context_chars, r.mean_ms))
        L += ["", "口径：召回 = gold 原文完整出现在 top_k 中的查询占比；"
                  "MRR = 首个命中排名的倒数和均值；上下文成本按返回字符数计。"]
        return "\n".join(L)


def compare_retrieval(corpus: Sequence[str] | None = None,
                      queries: Sequence[tuple[str, str]] | None = None,
                      *, k: int = 1) -> RetrievalBenchmark:
    """在同一语料/查询上比 4 种检索：bigram 词法、BM25、向量(bigram 向量)、RRF 混合。

    - 默认语料与 queries 取自 pipeline 的内置评测集（保持「算法对比」与
      「全流程评测」用同一把尺子）。
    - k 默认取 1：最严口径，只有把 gold 排到第一才算命中，最能区分算法强弱；
      想要宽松口径传 k=3。
    - 全部纯标准库、确定性，可重复跑出同一张表。
    """
    if corpus is None or queries is None:
        from .pipeline import KB_DOCS, KB_QUERIES
        corpus = list(corpus or KB_DOCS)
        queries = list(queries or KB_QUERIES)
    corpus = list(corpus)
    qs = list(queries)
    text = "\n".join(corpus)
    from .rag import chunk as _chunk
    from .rag import retrieve as _retrieve
    from .embedding import make_embedding

    chunks = _chunk(text, "recursive")
    texts = [c.text for c in chunks]
    bm25 = BM25Index(texts)
    emb = make_embedding("ngrams")
    rows: list[RetrievalRow] = []

    def run(method: str, pick) -> RetrievalRow:
        t0 = time.perf_counter()
        hits = 0
        rr = 0.0
        cost = 0
        for q, gold in qs:
            picked = pick(q)
            cost += sum(len(texts[i]) for i in picked)
            rank = next((r for r, i in enumerate(picked, 1) if gold in texts[i]), 0)
            if rank:
                hits += 1
                rr += 1.0 / rank
        elapsed = (time.perf_counter() - t0) * 1000 / max(1, len(qs))
        return RetrievalRow(method=method,
                            recall=round(hits / max(1, len(qs)), 4),
                            mrr=round(rr / max(1, len(qs)), 4),
                            avg_context_chars=round(cost / max(1, len(qs)), 1),
                            mean_ms=round(elapsed, 3))

    def by_bigram(q: str) -> list[int]:
        idx: list[tuple[float, int]] = []
        for i, t in enumerate(texts):
            idx.append((len(set(tokenize(q)) & set(tokenize(t))), i))
        idx.sort(key=lambda x: (-x[0], x[1]))
        return [i for s, i in idx if s > 0][:k]

    def by_bm25(q: str) -> list[int]:
        return bm25.search(q, k)

    def by_vector(q: str) -> list[int]:
        qv = emb(q)
        scored = [(sum(a * b for a, b in zip(qv, emb(t))), i)
                  for i, t in enumerate(texts)]
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [i for s, i in scored if s > 0][:k]

    def by_hybrid(q: str) -> list[int]:
        return rrf_fuse([by_bm25(q), by_vector(q)], top=k)

    rows.append(run("bigram 词法", by_bigram))
    rows.append(run("BM25", by_bm25))
    rows.append(run("向量(ngram)", by_vector))
    rows.append(run("RRF 混合(BM25+向量)", by_hybrid))
    return RetrievalBenchmark(corpus_chars=len(text), n_queries=len(qs), k=k, rows=rows)


# --------------------------------------------------------------------------
# 应用型算法介绍（Algorithm 元数据 + 注册表）
# --------------------------------------------------------------------------

#: 算法分类 → 智能体全流程环节（让用户知道「这个算法该在哪一段用」）
STAGE_OF_CATEGORY: dict[str, str] = {
    "切片": "知识",
    "检索": "知识",
    "检索加速": "知识",
    "降维": "知识",
    "聚类": "知识",
    "工具选择": "手脚",
    "通信": "协作",
    "优化": "自我优化",
    "微调": "模型",
    "评测": "度量",
}

@dataclass(frozen=True)
class Algorithm:
    name: str
    title: str
    category: str
    problem: str          # 解决什么问题（人话）
    benefit: str          # 带来什么提升（人话）
    how: str              # 一句话原理（人话）
    complexity: str
    tags: tuple[str, ...] = ()
    impl: str = "code"    # code=本包可直接跑；guide=方法论文档，需外部训练环境

    def summary(self) -> dict[str, str]:
        return {
            "name": self.name, "title": self.title, "category": self.category,
            "problem": self.problem, "benefit": self.benefit,
            "how": self.how, "complexity": self.complexity,
            "tags": ",".join(self.tags), "impl": self.impl,
            "stage": STAGE_OF_CATEGORY.get(self.category, "全局"),
        }


ALGORITHMS: dict[str, Algorithm] = {
    "rp": Algorithm(
        name="rp", title="随机投影降维（RP）", category="降维",
        problem="向量维度太高，存储大、检索慢",
        benefit="256 维压到 64 维，检索快 3~4 倍，距离结构几乎不变",
        how="用一个随机矩阵把高维向量「拍扁」到低维，数学上保证距离近似（JL 引理）",
        complexity="O(n·d·k)",
        tags=("降维", "加速", "embedding"),
    ),
    "pca": Algorithm(
        name="pca", title="主成分降维（PCA）", category="降维",
        problem="想少损失信息地降维，保留最重要的差异",
        benefit="丢掉噪声维度、保留主要方差，压缩后仍能较好区分语义",
        how="找出数据方差最大的几个方向，把向量投影到这些方向",
        complexity="O(n·d·k·iter)",
        tags=("降维", "去噪", "可视化"),
    ),
    "kmeans": Algorithm(
        name="kmeans", title="k-means 聚类", category="聚类",
        problem="海量向量/切片没有分组，难以概览或分桶",
        benefit="自动聚成 k 类，用于倒排分桶、码本构造、语义分组概览",
        how="反复「分到最近中心 → 重算中心」直到稳定（k-means++ 选好起点）",
        complexity="O(n·k·d·iter)",
        tags=("聚类", "分组", "无监督"),
    ),
    "ivf": Algorithm(
        name="ivf", title="倒排索引加速（IVF）", category="检索加速",
        problem="百万级向量暴力检索太慢，逐条比距离扛不住",
        benefit="把搜索范围从「全部」缩到「最近几个桶」，快一个数量级、召回几乎不降",
        how="先粗聚类分成桶，查询时只搜最近的 nprobe 个桶（倒排表）",
        complexity="O(√n + nprobe·avg_bucket·d)",
        tags=("检索", "加速", "近似最近邻"),
    ),
    "pq": Algorithm(
        name="pq", title="乘积量化（PQ）", category="检索加速",
        problem="向量太多内存吃紧，且逐维算距离太慢",
        benefit="浮点向量压成短码，内存省几十倍、距离查表极快，精度小幅下降",
        how="把向量切成 m 段各自量化成码，用「查表求和」近似整段距离（ADC）",
        complexity="建索引 O(n·m·ksub·d)，查询 O(n·m)",
        tags=("检索", "压缩", "量化"),
    ),
    # ---- 知识：切片策略 ----
    "sentence": Algorithm(
        name="sentence", title="按句切片", category="切片",
        problem="固定长度会把一句话从中间截断，语义被切碎",
        benefit="每个块语义完整，召回后可直接喂给模型，不用再补上下文",
        how="按中英文句末标点切句，再按每块 N 句打包",
        complexity="O(n)",
        tags=("切片", "语义完整", "rag")),
    "recursive": Algorithm(
        name="recursive", title="递归切片", category="切片",
        problem="段落长短差异大，一刀切要么块太大要么切碎",
        benefit="优先按段落切，装不下再降到句子，块大小与语义完整性兼顾",
        how="按分隔符优先级逐级降级切分，直到每块不超过上限",
        complexity="O(n·层数)",
        tags=("切片", "折中", "rag")),
    "semantic": Algorithm(
        name="semantic", title="语义切片", category="切片",
        problem="按字数/标点切与「意思是否连贯」无关，主题会被切散",
        benefit="同一主题的句子聚在一块，跨主题处才断开，检索命中更准",
        how="相邻句子算相似度，相似度骤降处断开（无 embedding 时降级为按句）",
        complexity="O(n·d)",
        tags=("切片", "语义", "rag")),
    "parent_child": Algorithm(
        name="parent_child", title="父子块切片", category="切片",
        problem="块太小检索准但上下文不足，块太大上下文够但检索糊",
        benefit="用小块检索、用父块做上下文，同时拿到精度与完整性",
        how="建两层：子块进索引，命中后回填它所属的父块",
        complexity="O(n)",
        tags=("切片", "双层", "rag")),
    "ontology": Algorithm(
        name="ontology", title="本体论感知切片", category="切片",
        problem="垂直领域的术语/实体被切散，知识图谱抽不出来",
        benefit="按领域术语边界切，块内实体关系完整，图谱覆盖度更高",
        how="先匹配领域术语表定位边界，再在边界处切分",
        complexity="O(n·术语数)",
        tags=("切片", "垂直领域", "知识图谱")),
    # ---- 知识：检索 ----
    "bm25": Algorithm(
        name="bm25", title="BM25 词法检索", category="检索",
        problem="向量检索对编号、型号、专有名词这类「必须字面命中」的查询偏弱",
        benefit="字面命中极稳、零训练成本、毫秒级，是 RAG 必备的第一路召回",
        how="按词频饱和 + 文档长度归一 + 逆文档频率给候选打分排序",
        complexity="O(查询词数 × 文档数)",
        tags=("检索", "词法", "基线")),
    "hybrid_rrf": Algorithm(
        name="hybrid_rrf", title="RRF 混合检索", category="检索",
        problem="词法召回准但不懂同义，向量懂语义但会漏字面，单路都有盲区",
        benefit="两路召回用排名融合，通常比任何单路更稳，且不用调权重",
        how="对每路排名按 1/(k+rank) 累加得分，再按总分重排（倒数排名融合）",
        complexity="O(路数 × 候选数)",
        tags=("检索", "融合", "生产常用")),
    # ---- 手脚：工具选择 ----
    "ucb1": Algorithm(
        name="ucb1", title="UCB1 工具选择", category="工具选择",
        problem="多个工具/提示版本，不知道哪个更好，贪心会过早锁死在次优项",
        benefit="在线学习：好用的多选、冷门的也给机会，避免早期误判",
        how="每次选「平均收益 + 探索项」最大的臂，拿到反馈后更新均值",
        complexity="O(臂数)",
        tags=("工具调用", "在线学习", "老虎机")),
    "greedy_tool": Algorithm(
        name="greedy_tool", title="贪心工具选择", category="工具选择",
        problem="需要最简单可控的工具选择基线",
        benefit="实现零成本、行为可预测，适合作为对比基线",
        how="永远选当前平均收益最高的工具",
        complexity="O(臂数)",
        tags=("工具调用", "基线")),
    # ---- 协作：通信拓扑 ----
    "star": Algorithm(
        name="star", title="星型协作", category="通信",
        problem="多智能体互相直连，消息数随节点数平方增长，难以排障",
        benefit="所有消息经中心节点转发，链路清晰、易审计、易限流",
        how="一个调度节点分发任务、汇总结果，其余节点只与它通信",
        complexity="O(节点数)",
        tags=("多智能体", "拓扑", "可观测")),
    "debate": Algorithm(
        name="debate", title="辩论式协作", category="通信",
        problem="单模型容易自信地答错，且没有交叉检验",
        benefit="多方独立作答再互评，能显著降低事实性错误（代价是 token 翻倍）",
        how="多节点先独立作答，再互相批评，最后收敛/投票出结论",
        complexity="O(轮数 × 节点数)",
        tags=("多智能体", "一致性", "降幻觉")),
    # ---- 自我优化 ----
    "rsi_ucb": Algorithm(
        name="rsi_ucb", title="RSI 参数自优化（UCB 搜索）", category="优化",
        problem="切片策略、top_k、并发、重试这些旋钮靠人拍，拍完就再也不动",
        benefit="每一轮按实测分数自动试参，把「哪套配置最好」变成可复现的结果",
        how="把配置当臂，用 UCB1 依次试，记录历史最优曲线判断是否还在提升",
        complexity="O(轮数 × 单次评测成本)",
        tags=("自我优化", "自动调参", "闭环")),
    "random_search": Algorithm(
        name="random_search", title="随机搜索调参", category="优化",
        problem="参数空间大、维度高，网格搜索代价爆炸",
        benefit="实现最简单、无偏覆盖，常作为调参基线",
        how="在空间内均匀随机采样若干组配置，取实测最优",
        complexity="O(采样数 × 单次评测成本)",
        tags=("优化", "基线", "调参")),
    # ---- 模型：微调方法（方法论条目，需外部训练环境）----
    "sft": Algorithm(
        name="sft", title="监督微调（SFT）", category="微调",
        problem="基座模型不懂业务话术与输出格式，prompt 越长越不稳",
        benefit="用几千条高质量样本把格式/风格/动作空间固化进权重，推理更省 token",
        how="(指令, 期望输出) 成对训练，只对输出段算损失",
        complexity="O(样本数 × 参数量)",
        tags=("微调", "格式对齐"), impl="guide"),
    "lora": Algorithm(
        name="lora", title="LoRA 低秩适配", category="微调",
        problem="全参微调显存吃不下，且一任务一份权重无法并存",
        benefit="只训低秩适配器，显存降一个量级，多任务可热插拔",
        how="在注意力/前馈层旁挂低秩矩阵 A·B，只更新它们，推理时可合并回基座",
        complexity="O(样本数 × 秩 × 维度)",
        tags=("微调", "省显存", "多任务"), impl="guide"),
    "qlora": Algorithm(
        name="qlora", title="QLoRA 量化微调", category="微调",
        problem="消费级显卡连 LoRA 都吃紧",
        benefit="4bit 量化基座 + LoRA，单卡可调 7B 级模型，效果接近全参",
        how="基座用 4bit 正态浮点量化冻结，只训练 LoRA 适配器",
        complexity="O(样本数 × 秩 × 维度)",
        tags=("微调", "4bit", "单卡"), impl="guide"),
    "dpo": Algorithm(
        name="dpo", title="DPO 偏好优化", category="微调",
        problem="SFT 只教「该怎么答」，没教「两个都不错时更该选哪个」",
        benefit="用偏好对直接优化，不需要奖励模型与强化学习采样，稳定性好",
        how="用 (prompt, chosen, rejected) 三元组提升 chosen 相对概率",
        complexity="O(样本数 × 参数量)",
        tags=("微调", "偏好对齐", "免RL"), impl="guide"),
    "distill": Algorithm(
        name="distill", title="蒸馏到小模型", category="微调",
        problem="大模型效果好用不起：延迟高、成本高、无法端侧部署",
        benefit="把大模型的能力压到 0.6B~1.5B，延迟降一个量级，可离线运行",
        how="用大模型产出标注/软标签，训练小模型拟合；或直接对小模型做任务微调",
        complexity="O(样本数 × 小模型参数量)",
        tags=("微调", "降本", "端侧"), impl="guide"),
}


def list_algorithms(category: str | None = None) -> list[dict[str, str]]:
    """列出所有算法（可按分类过滤），返回应用型摘要列表。"""
    out = []
    for a in ALGORITHMS.values():
        if category and a.category != category:
            continue
        out.append(a.summary())
    return out


def describe_algorithm(name: str) -> str:
    """返回某个算法的「应用型介绍」markdown —— 面向非计算机专业也能看懂。"""
    a = ALGORITHMS.get(name)
    if a is None:
        raise ValueError("未知算法 %r，可用：%s" % (name, ",".join(ALGORITHMS)))
    return "\n".join([
        "## %s（%s）" % (a.title, a.name),
        "",
        "- **分类**：%s" % a.category,
        "- **解决什么问题**：%s" % a.problem,
        "- **能带来什么提升**：%s" % a.benefit,
        "- **一句话原理**：%s" % a.how,
        "- **复杂度**：%s" % a.complexity,
        "- **所属环节**：%s" % STAGE_OF_CATEGORY.get(a.category, "全局"),
        "- **实现状态**：%s" % ("本包可直接运行（有代码与测试）"
                              if a.impl == "code" else "方法论条目（需外部训练环境，本包不含训练代码）"),
        "- **标签**：%s" % "、".join(a.tags),
    ])
