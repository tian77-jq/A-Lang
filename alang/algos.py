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
import time
from dataclasses import dataclass, field
from typing import Callable, Sequence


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
    ground = [flat.search(q, k) for q in queries]
    nq = len(queries)

    # flat 精确基准（加速比 / 召回都相对它）
    t0 = time.perf_counter()
    for q in queries:
        flat.search(q, k)
    flat_elapsed = time.perf_counter() - t0
    flat_qps = nq / flat_elapsed if flat_elapsed > 0 else 0.0

    indexes = {
        "flat": flat,
        "ivf": IVFIndex.build(vecs, n_clusters=n_clusters, seed=seed),
        "pq": PQIndex.build(vecs, m=m, ksub=ksub, seed=seed),
    }
    out: list[SearchBenchmark] = []
    for method in methods:
        if method not in indexes:
            continue
        idx = indexes[method]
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
# 应用型算法介绍（Algorithm 元数据 + 注册表）
# --------------------------------------------------------------------------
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

    def summary(self) -> dict[str, str]:
        return {
            "name": self.name, "title": self.title, "category": self.category,
            "problem": self.problem, "benefit": self.benefit,
            "how": self.how, "complexity": self.complexity,
            "tags": ",".join(self.tags),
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
        "- **标签**：%s" % "、".join(a.tags),
    ])
