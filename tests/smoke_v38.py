"""tune 调参扫描回归（v0.19.10 增补，2026-12-18）。

「评测只是手段，建议才是交付物」——这份脚本钉住把评测翻译成可执行建议的能力：

1. `sweep_chunking`：切片策略 × 块大小 × 重叠 网格扫描，字段完整、可复现。
2. `sweep_vector_dims`：向量维度扫描，内存随维度线性、推荐维满足 tolerance。
3. `advise` / `tune_kb`：低召回必须产出 P0 建议；高召回不得误报 P0；
   Markdown 报告含四节；to_dict 可 JSON 序列化。
4. CLI：`python -m alang tune --k 1 ...` 退出 0，--md / --json 落盘。
5. NL：`nl.parse_intent("帮我做知识库调优")` → action == "tune"；`nl.run(...)` 返回 TuneReport。

跑法：python tests/smoke_v38.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import alang  # noqa: E402
from alang import nl  # noqa: E402
from alang.tune import (TuneReport, recommend_chunking, recommend_dim,  # noqa: E402
                        sweep_chunking, sweep_vector_dims, tune_kb)

FAILS: list[str] = []
DOC = ("银川是宁夏回族自治区首府。西夏陵位于银川西郊，是西夏王朝的皇家陵寝。"
       "贺兰山横亘在银川西侧。沙湖在石嘴山与银川之间。宁夏枸杞主产于中卫。")
QUERIES = [("宁夏首府是哪座城市", "银川是宁夏回族自治区首府"),
           ("西夏陵在哪里", "西夏陵位于银川西郊"),
           ("宁夏枸杞产地", "宁夏枸杞主产于中卫")]


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def t_sweep_chunking() -> None:
    rows = sweep_chunking(DOC, QUERIES, strategies=("fixed", "recursive", "sentence"),
                          sizes=(32, 64), overlaps=(0, 8), sentence_counts=(1, 2), k=2)
    check("sweep_chunking 产出多行配置", len(rows) >= 8, str(len(rows)))
    check("sweep_chunking 覆盖三种策略",
          {r.strategy for r in rows} == {"fixed", "recursive", "sentence"},
          repr({r.strategy for r in rows}))
    ok_field = all(r.n_chunks >= 1 and 0.0 <= r.recall <= 1.0 and 0.0 <= r.mrr <= 1.0
                   and r.avg_context_chars >= 0 and r.mean_ms >= 0 for r in rows)
    check("sweep_chunking 字段范围合法", ok_field)
    again = sweep_chunking(DOC, QUERIES, strategies=("fixed",), sizes=(64,), overlaps=(0,),
                           k=2)
    base = [r for r in rows if r.label == again[0].label][0]
    check("sweep_chunking 召回确定可复现", base.recall == again[0].recall and base.n_chunks == again[0].n_chunks,
          "%r vs %r" % (base.recall, again[0].recall))
    rec = recommend_chunking(rows)
    best = max(r.recall for r in rows)
    check("recommend_chunking 召回不偏离最优（容差 0.01）",
          rec is not None and rec.recall >= best - 0.01, repr(rec))
    check("recommend_chunking 空输入返回 None", recommend_chunking([]) is None)
    try:
        sweep_chunking(DOC, QUERIES, strategies=("no_such_strategy",))
        check("未知切片策略应抛 ValueError", False)
    except ValueError:
        check("未知切片策略应抛 ValueError", True)


def t_sweep_dims() -> None:
    rows = sweep_vector_dims(DOC, QUERIES, dims=(16, 32, 64, 128), chunk_size=64, k=2,
                             repeats=2)
    check("sweep_vector_dims 每个维度一行", [r.dim for r in rows] == [16, 32, 64, 128],
          repr([r.dim for r in rows]))
    kb = {r.dim: r.est_vector_kb for r in rows}
    linear = all(abs(kb[d] * 2 - kb[d * 2]) < 0.011 for d in (16, 32, 64))
    check("向量内存估算随维度线性（float32）", linear, repr(kb))
    check("维度扫描 p95 >= 平均耗时 >= 0",
          all(r.p95_ms >= r.mean_ms >= 0 and r.index_build_ms >= 0 for r in rows))
    rec = recommend_dim(rows, tolerance=0.02)
    best_r = max(r.recall for r in rows)
    best_m = max(r.mrr for r in rows)
    check("recommend_dim 满足召回/MRR 容差且取低维",
          rec is not None and rec.recall >= best_r - 0.02 and rec.mrr >= best_m - 0.02
          and rec.dim == min(r.dim for r in rows
                             if r.recall >= best_r - 0.02 and r.mrr >= best_m - 0.02),
          repr(rec))
    check("不传 queries 时维度扫描为空表", sweep_vector_dims(DOC, []) == [])


def t_advice_and_report() -> None:
    bad_docs = "今天天气不错。我们中午吃了面条。周末打算去公园散步。"
    bad = tune_kb(bad_docs, QUERIES, strategies=("fixed",), sizes=(32, 64), dims=(16, 32),
                  k=1, repeats=1)
    check("低召回场景产出 P0 建议", any(a.priority == "P0" and a.area == "检索召回"
                                    for a in bad.advice), repr([a.to_dict() for a in bad.advice]))
    good = tune_kb(DOC, QUERIES, strategies=("sentence",), sizes=(64,), dims=(16, 32, 64),
                   k=2, repeats=2)
    check("高召回场景不误报 P0", not any(a.priority == "P0" for a in good.advice),
          repr([a.to_dict() for a in good.advice]))
    check("tune_kb 返回 TuneReport 且统计字段齐全",
          isinstance(good, TuneReport) and good.n_queries == 3 and good.corpus_chars == len(DOC)
          and good.recommended_chunking is not None and good.recommended_dim is not None)
    md = good.to_markdown()
    for sec in ("# 知识库调参扫描与优化建议", "## 一、切片方式扫描", "## 二、向量维度扫描",
                "## 推荐配置"):
        check("markdown 含节：%s" % sec, sec in md)
    data = good.to_dict()
    check("to_dict 可 JSON 序列化",
          isinstance(json.dumps(data, ensure_ascii=False), str)
          and len(data["chunk_rows"]) == len(good.chunk_rows)
          and len(data["dim_rows"]) == len(good.dim_rows))
    check("默认向量基线附备注", any("ngram" in n for n in good.notes))
    empty = tune_kb("", [], strategies=("fixed",), sizes=(32,), dims=(16,), repeats=1)
    check("空查询不崩溃且指出无推荐", "没有可推荐的配置" in empty.to_markdown())


def t_cli() -> None:
    py = sys.executable
    with tempfile.TemporaryDirectory() as td:
        md_path = Path(td) / "tune.md"
        js_path = Path(td) / "tune.json"
        q_path = Path(td) / "q.tsv"
        q_path.write_text("\n".join("%s\t%s" % (q, g) for q, g in QUERIES), encoding="utf-8")
        cmd = [py, "-X", "utf8", "-m", "alang", "tune", "--queries", str(q_path),
               "--strategies", "fixed,sentence", "--sizes", "64", "--dims", "16,32",
               "--k", "2", "--repeats", "1", "--md", str(md_path), "--json", str(js_path)]
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        check("CLI `alang tune` 退出 0", r.returncode == 0, r.stderr[-400:])
        check("CLI 标准输出即 Markdown", "## 推荐配置" in r.stdout)
        md_text = md_path.read_text(encoding="utf-8") if md_path.exists() else ""
        check("CLI --md 落盘", "## 推荐配置" in md_text and "# 知识库调参扫描" in md_text)
        ok_json = False
        if js_path.exists():
            data = json.loads(js_path.read_text(encoding="utf-8"))
            ok_json = data.get("n_queries") == 3 and len(data.get("chunk_rows", [])) >= 2
        check("CLI --json 落盘且结构正确", ok_json)


def t_nl() -> None:
    it = nl.parse_intent("帮我做知识库调优并给出优化建议", use_cloud=False)
    check("NL 意图「知识库调优」→ tune", it.action == "tune", repr(it))
    it2 = nl.parse_intent("压测一下 mock", use_cloud=False)
    check("NL 原动作不受影响：压测 → press", it2.action == "press", repr(it2))
    rep = nl.run("知识库调优扫描一下", use_cloud=False, strategies=("fixed",), sizes=(64,),
                 dims=(16, 32), repeats=1, k=2)
    check("NL run 返回 TuneReport", isinstance(rep, TuneReport) and len(rep.chunk_rows) >= 1,
          repr(rep))
    exported = all(hasattr(alang, n) for n in ("tune_kb", "sweep_chunking", "sweep_vector_dims",
                                               "TuneReport", "SweepRow", "DimRow", "Advice"))
    check("alang 顶层导出 tune 接口", exported)


def main() -> int:
    t_sweep_chunking()
    t_sweep_dims()
    t_advice_and_report()
    t_cli()
    t_nl()
    if FAILS:
        print("\nsmoke_v38: FAIL %d 项" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("smoke_v38: PASS（tune 切片扫描/维度扫描/建议/CLI/NL）")
    return 0


if __name__ == "__main__":
    sys.exit(main())