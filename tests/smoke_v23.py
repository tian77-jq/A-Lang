# -*- coding: utf-8 -*-
"""v0.18 冒烟自测：一体化评测引擎 / 全流程编排 / ALP 一致性 / 算法目录。

覆盖点（每条都对应一个真实用户场景）：
1. 原生套件引擎：DSL → to_suite() → run_suite()，判分与 run() 一致
2. suite.json 往返：load → save → load，字段零丢失
3. 门禁阈值：低于 threshold 要如实判「未达标」
4. eval_suite 无 core 时的回退路径（装完 wheel 也能跑）
5. 全流程 pipeline：六段都有结果，总分可解释
6. ALP 一致性：参考服务 12/12 合规；坏 JSON 不 500
7. 算法目录：分类齐全、可对比、UCB1 会收敛到更优臂
"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("ALANG_LOCAL_ONLY", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang import (BM25Index, UCB1Selector, compare_retrieval, conformance,  # noqa: E402
                   conformance_markdown, eval_suite, list_algorithms, load_suite,
                   mock_agent, rrf_fuse, run_pipeline, run_suite, save_suite,
                   suite)
from alang.protocol import alp_serve  # noqa: E402
from alang.pipeline import demo_tool_agent  # noqa: E402


def test_native_suite():
    with suite("demo", version="0.1", description="冒烟") as s:
        s.case("你好", decision="ANSWER")
        s.case("帮我订酒店", contains="酒店")
        s.case("你是谁", decision="CLARIFY")   # mock 永远 ANSWER，这条应 FAIL
    agent = mock_agent()
    inline = s.run(agent)
    native = run_suite(s.to_suite(), agent, quiet=True)
    assert native.metrics["n_cases"] == 3, native.metrics
    assert native.metrics["passed"] == inline.passed, (
        native.metrics["passed"], inline.passed)
    assert native.metrics["pass_rate"] == round(inline.passed / 3, 4)
    print("[PASS] native_suite: 引擎判分 %d/%d 与 DSL run() 一致" % (
        native.metrics["passed"], native.metrics["n_cases"]))

    # 落盘 + 回读
    with tempfile.TemporaryDirectory() as td:
        p = save_suite(s.to_suite(), Path(td) / "suites" / "demo" / "suite.json")
        back = load_suite(p)
        assert back.id == "demo" and len(back.cases) == 3
        assert back.cases[2].expect == {"decision": "CLARIFY"}
        again = run_suite(back, agent, quiet=True)
        assert again.metrics["passed"] == native.metrics["passed"]
    print("[PASS] suite_json: save → load 往返判分一致（3 用例）")


def test_thresholds_and_report():
    with suite("gate", description="门禁") as s:
        s.case("a", decision="ANSWER")
        s.case("b", decision="CLARIFY")
    obj = s.to_suite()
    obj.thresholds = {"pass_rate": 0.99}
    rep = run_suite(obj, mock_agent(), quiet=True)
    assert rep.metrics["thresholds_ok"] is False, rep.metrics
    assert rep.metrics["thresholds_failed"], rep.metrics
    md = (Path(tempfile.mkdtemp()) / "r.md")
    md.write_text(__import__("alang").render_run_md(rep, obj), encoding="utf-8")
    text = md.read_text(encoding="utf-8")
    assert "未达标" in text and "失败用例" in text
    print("[PASS] thresholds: 50%% 通过率对 99%% 门槛如实判未达标，报告含失败用例")


def test_eval_suite_fallback():
    """eval_suite 在无 core 时必须走原生引擎，而不是 ImportError。"""
    agent = mock_agent()
    rep = eval_suite(agent, "agent_baseline", out_dir=Path(tempfile.mkdtemp()),
                     quiet=True)
    assert rep.metrics["n_cases"] == 5, rep.metrics
    assert 0.0 <= rep.metrics["pass_rate"] <= 1.0
    print("[PASS] eval_suite: 无外置评测中心也能跑 agent_baseline（%d 例，通过率 %.0f%%）"
          % (rep.metrics["n_cases"], rep.metrics["pass_rate"] * 100))


def test_pipeline():
    rep = run_pipeline(qps=15, duration=0.8, rounds=6)
    names = [s.name for s in rep.stages]
    assert names[:3] == ["brain", "hands", "knowledge"], names
    assert {"harness", "healing", "rsi"} <= set(names), names
    assert 0.0 < rep.overall_score <= 1.0, rep.overall_score
    assert rep.verdict
    md = rep.to_markdown()
    assert "全流程评测报告" in md and "自我优化" in md
    kb = rep.stage("knowledge")
    assert kb.metrics["best"]["chunker"], kb.metrics
    print("[PASS] pipeline: 6 段全跑通，总分 %.2f（%s）" % (
        rep.overall_score, rep.verdict))


def test_alp_conformance():
    srv = alp_serve(mock_agent(), name="smoke-alp", version="1.0",
                    capabilities=["qa"])
    try:
        rep = conformance(srv.url)
    finally:
        srv.shutdown()
    assert rep["ok"], conformance_markdown(rep)
    assert rep["total"] == 12 and rep["passed"] == 12, rep
    md = conformance_markdown(rep)
    assert "合规" in md and "未知路径返回 404" in md
    print("[PASS] alp_conformance: %d/%d 合规" % (rep["passed"], rep["total"]))


def test_algorithms():
    rows = list_algorithms()
    cats = {r["category"] for r in rows}
    for need in ("切片", "检索", "工具选择", "通信", "优化", "微调"):
        assert need in cats, (need, cats)
    # 方法论条目要如实标注，不能冒充可运行代码
    fin = [r for r in rows if r["category"] == "微调"]
    assert fin and all(r["impl"] == "guide" for r in fin), fin
    bench = compare_retrieval()
    assert len(bench.rows) == 4, bench.rows
    assert bench.best("recall") is not None
    print("[PASS] algorithms: %d 个算法 / %d 个分类；检索对比 4 路（最优 %s %.0f%%）" % (
        len(rows), len(cats), bench.best("recall").method,
        bench.best("recall").recall * 100))

    sel = UCB1Selector(["good", "bad"])
    for _ in range(10):
        arm = sel.select()
        sel.update(arm, 0.9 if arm == "good" else 0.1)
    st = sel.stats()
    assert st["good"]["mean"] > st["bad"]["mean"], st
    print("[PASS] ucb1: 10 轮后均值 good=%.2f > bad=%.2f" % (
        st["good"]["mean"], st["bad"]["mean"]))


def test_bm25_and_rrf():
    docs = ["水泥价格 420 元每吨", "钢筋价格 3800 元每吨", "今天天气晴"]
    bm = BM25Index(docs)
    top = bm.search("钢筋价格", k=1)
    assert top and top[0] == 1, top
    fused = rrf_fuse([[1, 0], [1, 2]], top=2)
    assert fused[0] == 1, fused
    print("[PASS] bm25/rrf: 字面命中排第一，融合把两路都出的 1 号排最前")


def main() -> int:
    test_native_suite()
    test_thresholds_and_report()
    test_eval_suite_fallback()
    test_pipeline()
    test_alp_conformance()
    test_algorithms()
    test_bm25_and_rrf()
    print("\nsmoke_v23 全部通过（7 组）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
