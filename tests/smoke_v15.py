"""smoke_v15 —— 算法库（降维/聚类/检索加速）+ 本地工作台后端。

覆盖：reduce_dims / fit_reducer 变换可复用（查询与语料同空间）；kmeans；
IVF/PQ 索引检索返回合法下标；benchmark_search 吞吐/召回/加速比；算法介绍；
fast_retriever 降维+索引链路；api_agent 可构造；server 的 health/algorithms/
config/run(press) 端点。全程确定性（seed 固定），网络调用只用本地 mock。
"""
import os

for _k in ["DEEPSEEK_API_KEY", "OPENAI_API_KEY", "MOONSHOT_API_KEY",
           "ALANG_DIAGNOSE_API_KEY"]:
    os.environ.pop(_k, None)

from alang import (IVFIndex, PQIndex, api_agent, benchmark_search,
                   describe_algorithm, fast_retriever, fit_reducer, kmeans,
                   list_algorithms, reduce_dims)
from alang.embedding import bag_of_ngrams
from alang.rag import chunk

_fail = 0


def _raises(fn) -> bool:
    try:
        fn()
        return False
    except Exception:
        return True


def ok(name: str, cond: bool, detail: str = "") -> None:
    global _fail
    if not cond:
        _fail += 1
        print("❌ FAIL  %s  %s" % (name, detail))
    else:
        print("✅ PASS  %s  %s" % (name, detail))


import random as _r
_rng = _r.Random(7)
VECS = [[_rng.gauss(0, 1) for _ in range(64)] for _ in range(120)]
QS = [[_rng.gauss(0, 1) for _ in range(64)] for _ in range(12)]

# --------------------------------------------------------------------------
# 1. 降维：rp / pca + fit_reducer 变换复用
# --------------------------------------------------------------------------
rp = reduce_dims(VECS, 16, method="rp", seed=3)
pca = reduce_dims(VECS, 16, method="pca", seed=3)
ok("rp 降到 16 维", len(rp) == 120 and len(rp[0]) == 16)
ok("pca 降到 16 维", len(pca) == 120 and len(pca[0]) == 16)
ok("target_dim >= d 时原样返回", len(reduce_dims(VECS, 64, "rp", seed=1)[0]) == 64)

red = fit_reducer(VECS, 16, method="rp", seed=9)
corpus_r = [red.transform(v) for v in VECS]
q_r = red.transform(QS[0])
ok("fit_reducer 语料投影与 reduce_dims 一致",
   abs(corpus_r[0][0] - reduce_dims(VECS, 16, "rp", seed=9)[0][0]) < 1e-9)
ok("查询向量复用同一变换（同空间）", len(q_r) == 16)

# --------------------------------------------------------------------------
# 2. 聚类
# --------------------------------------------------------------------------
km = kmeans(VECS, 5, seed=1)
ok("kmeans 返回 5 个质心", len(km.centroids) == 5)
ok("kmeans labels 覆盖所有点", len(km.labels) == 120 and set(km.labels) <= set(range(5)))
ok("kmeans inertia > 0", km.inertia > 0)
ok("k>n 自动收敛到 n", len(kmeans(VECS, 999, seed=1).centroids) == 120)

# --------------------------------------------------------------------------
# 3. 检索加速：IVF / PQ 返回合法下标
# --------------------------------------------------------------------------
ivf = IVFIndex.build(VECS, n_clusters=10, seed=2)
pq = PQIndex.build(VECS, m=4, ksub=64, seed=2)
ok("IVF 检索返回 k 个合法下标", all(0 <= i < 120 for i in ivf.search(QS[0], 5, nprobe=3)))
ok("PQ 检索返回 k 个合法下标", all(0 <= i < 120 for i in pq.search(QS[0], 5)))

b = benchmark_search(VECS, QS, k=5, nprobe=3, seed=2)
methods = {x.method for x in b}
ok("基准含 flat/ivf/pq", methods == {"flat", "ivf", "pq"})
ok("基准 flat 召回 = 1.0", b[0].exact_recall == 1.0)
ok("基准各方法吞吐 > 0", all(x.qps > 0 for x in b))
ok("基准加速比已计算", all(x.speedup > 0 for x in b))

# --------------------------------------------------------------------------
# 4. 算法介绍（应用型元数据）
# --------------------------------------------------------------------------
al = list_algorithms()
ok("算法库覆盖全流程（切片/检索/工具/优化等）", len(al) >= 20)
ok("算法介绍含问题/提升", "解决什么问题" in describe_algorithm("ivf")
   and "带来什么提升" in describe_algorithm("ivf"))
ok("未知算法抛异常", _raises(lambda: describe_algorithm("nope")))
ok("按分类过滤", all(a["category"] == "降维" for a in list_algorithms("降维")))

# --------------------------------------------------------------------------
# 5. fast_retriever：降维 + 索引 检索链路
# --------------------------------------------------------------------------
doc = ("银川是宁夏首府，位于贺兰山东麓。贺兰山岩画是重点文物。"
       "中宁枸杞是特产。西夏王陵是皇家陵墓。沙坡头是沙漠景区。") * 6
chunks = chunk(doc, "sentence")
sr = fast_retriever(chunks, bag_of_ngrams, dim=64, method="rp", kind="ivf",
                    nprobe=2, seed=1)
top = sr("银川是首府吗", 3)
ok("fast_retriever 返回 chunk", len(top) > 0 and all(hasattr(c, "text") for c in top))
ok("fast_retriever 命中相关块", any("银川是宁夏首府" in c.text for c in top))

# --------------------------------------------------------------------------
# 6. api_agent 可构造（不实际联网）
# --------------------------------------------------------------------------
a = api_agent(base_url="https://api.deepseek.com", api_key="sk-x", model="deepseek-chat")
ok("api_agent 构造为 Agent", a.name == "deepseek-chat")

# --------------------------------------------------------------------------
# 7. 工作台后端：health / algorithms / config / run
# --------------------------------------------------------------------------
import json
import threading
import urllib.request
from alang.server import serve

srv = serve("127.0.0.1", 0, open_browser=False)
port = srv.server_address[1]
base = "http://127.0.0.1:%d" % port
_th = threading.Thread(target=srv.serve_forever, daemon=True)
_th.start()


def _get(path):
    with urllib.request.urlopen(base + path, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(path, obj):
    req = urllib.request.Request(base + path, data=json.dumps(obj).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode("utf-8"))


try:
    h = _get("/api/health")
    ok("server health ok", h.get("ok") is True)

    al2 = _get("/api/algorithms")
    ok("server algorithms 端点", len(al2["algorithms"]) >= 20
   and all("stage" in a for a in al2["algorithms"]))

    cfg = _get("/api/config")
    ok("server config 端点（key 脱敏）", "api_key_masked" in cfg)

    run = _post("/api/run", {"paradigm": "press",
                             "params": {"agent": "mock", "questions": ["a", "b"],
                                        "qps": 100}})
    ok("server run press 成功", run.get("ok") is True and run["report"]["total"] == 2)

    bad = _post("/api/run", {"paradigm": "nope", "params": {}})
    ok("server 未知范式报 400", bad.get("error") is not None)

    bench = _post("/api/run", {"paradigm": "benchmark",
                               "params": {"docs": ["银川是首府", "贺兰山岩画",
                                                   "中宁枸杞", "西夏王陵", "沙坡头"],
                                          "embed_dim": 64, "reduce_dim": 16,
                                          "nprobe": 2}})
    ok("server benchmark 含 3 方法", bench.get("ok") is True
       and len(bench["report"]) == 3)

    intent = _post("/api/run", {"paradigm": "intent",
                                "params": {"text": "帮我比较 langgraph 和 llamaindex"}})
    ok("server intent 端点识别动作", intent.get("ok") is True
       and intent["report"]["action"] == "compare"
       and "source" in intent["report"])
finally:
    srv.shutdown()
    srv.server_close()

print("")
if _fail:
    print("smoke_v15 失败 %d 项" % _fail)
    raise SystemExit(1)
print("smoke_v15 全部通过 ✅")
