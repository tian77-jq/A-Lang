"""smoke_v18 —— A语言 评测中心（bench）：数据集 / 标注 / 指标 / 可信度 / 代码可执行验证。

覆盖（纯标准库，不依赖 torch）：
- Dataset 加载/保存/统计/分层切分
- label_intents（monkeypatch 掉云端调用，验证标注结果与错误路径）
- evaluate_intent 指标计算（monkeypatch local_intent，验证准确率/P/R/F1/混淆）
- trust_report 可信度（准确率 + ECE + 置信度缺口）
- verify_code / verify_across_environments 可执行性验证
- latency_stats 统一延迟指标
"""
import alang
from alang.bench import (Dataset, IntentEvalReport, evaluate_intent, label_intents,
                         latency_stats, trust_report, verify_code,
                         verify_across_environments)


def test_dataset():
    texts = ["x%d" % i for i in range(20)] + ["y%d" % i for i in range(20)]
    labels = ["x"] * 20 + ["y"] * 20
    ds = Dataset.from_texts(texts, labels=labels, source="test")
    st = ds.stats()
    assert st["n"] == 40
    assert st["labels"] == {"x": 20, "y": 20}

    tr, dv, te = ds.split(train=0.5, dev=0.25, test=0.25, seed=42)
    assert len(tr) == 20 and len(dv) == 10 and len(te) == 10
    # 分层：每类在各切分中保持 50/50
    for part in (tr, dv, te):
        assert part.labels().count("x") == part.labels().count("y")

    # 保存/加载回环
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td) / "d.jsonl"
        ds.save(p)
        assert Dataset.load(p).stats()["n"] == 40


def test_label_intents():
    import alang.nl as nl
    orig = nl._api_intent
    # monkeypatch 云端调用：返回固定 NLIntent
    def fake(text, b, k, m, timeout):
        from alang.nl import NLIntent
        return NLIntent(action="press", targets=["mock"], params={},
                        confidence=0.9, source="api")
    nl._api_intent = fake
    try:
        out = label_intents(["压测一下", "跑个并发"], base_url="http://x",
                            api_key="k", model="m")
        assert [r["label"] for r in out] == ["press", "press"]
        assert all(r["source"] == "llm" for r in out)
    finally:
        nl._api_intent = orig


def test_label_intents_error():
    import alang.nl as nl
    orig = nl._api_intent
    def fake_err(text, b, k, m, timeout):
        raise RuntimeError("无网络")
    nl._api_intent = fake_err
    try:
        out = label_intents(["压测一下"], base_url="http://x", api_key="k")
        assert out[0]["label"] is None
        assert out[0]["source"] == "error"
        assert "无网络" in out[0]["error"]
    finally:
        nl._api_intent = orig


def test_evaluate_intent():
    import alang.bench as bench
    ds = Dataset.from_texts(
        ["a", "b", "c", "d", "e", "f"],
        labels=["compare", "compare", "press", "press", "chunk", "chunk"])
    # monkeypatch local_intent：前 5 条对，最后 1 条 chunk 误判成 eval
    preds = ["compare", "compare", "press", "press", "chunk", "eval"]
    orig = bench.local_intent if hasattr(bench, "local_intent") else None
    def fake(text, **kw):
        from alang.nl import NLIntent
        return NLIntent(action=preds.pop(0), targets=[], params={}, source="local_model")
    import alang.intent_model as im
    orig2 = im.local_intent
    im.local_intent = fake
    try:
        rep = evaluate_intent(ds, model_path="x", adapter_path=None)
        assert rep.n == 6
        assert rep.accuracy == round(5 / 6, 4)
        assert rep.per_class["compare"]["f1"] == 1.0
        assert rep.per_class["press"]["recall"] == 1.0
        assert rep.per_class["chunk"]["recall"] == 0.5
        assert rep.per_class["chunk"]["precision"] == 1.0
        assert "chunk->eval" in rep.confusion, rep.confusion
    finally:
        im.local_intent = orig2


def test_trust_report():
    # 完全校准：置信度 0.8 的 4 条全对 → ECE 应接近 0
    r = trust_report(["a", "b", "c", "d"], ["a", "b", "c", "d"],
                     confidences=[0.8, 0.8, 0.8, 0.8])
    assert r["accuracy"] == 1.0
    assert abs(r["confidence_gap"] - (-0.2)) < 0.01  # 0.8 - 1.0
    # 过度自信：全错但置信度 1.0 → confidence_gap = +1.0
    r2 = trust_report(["x", "y"], ["a", "b"], confidences=[1.0, 1.0])
    assert r2["accuracy"] == 0.0
    assert abs(r2["confidence_gap"] - 1.0) < 0.01


def test_verify_code():
    ok = verify_code("print(1 + 1)")
    assert ok.ran and ok.exit_code == 0, ok
    assert "2" in ok.stdout

    bad = verify_code("def foo(:\n    pass")
    assert not bad.ran and bad.exit_code != 0

    exit3 = verify_code("import sys; sys.exit(3)")
    assert not exit3.ran and exit3.exit_code == 3

    many = verify_across_environments("print('ok')")
    assert len(many) >= 1
    assert all(r.ran for r in many)


def test_latency_stats():
    s = latency_stats([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    assert s["n"] == 10
    assert s["p50"] == 5.5
    assert s["p95"] == 9.55
    assert s["p99"] == 9.91


def main():
    test_dataset()
    test_label_intents()
    test_label_intents_error()
    test_evaluate_intent()
    test_trust_report()
    test_verify_code()
    test_latency_stats()
    print("smoke_v18: PASS (7 组：数据集/标注/意图指标/可信度/可执行验证/延迟指标)")


if __name__ == "__main__":
    main()
