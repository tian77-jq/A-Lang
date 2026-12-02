"""smoke_v20 —— 评测报告导出 HTML（report）：五类报告都能渲染成自包含单页。

覆盖：
- press / compare / intent / trust / exec 五种报告 → HTML
- 分派器 report_html 自动识别类型；带 to_html 的对象走它自己的
- 落盘 write_html（父目录自动创建、UTF-8 回读一致）
- 安全：后端名里的 <script> 必须被转义（报告是要发给别人看的）
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import alang
from alang import (CompareReport, compare, press, report_html, verify_code,
                   write_html)
from alang.bench import IntentEvalReport, trust_report
from alang.compare import CompareRow


def _fast(q, turns=None, session=None):
    return {"text": "快：" + q, "decision": "ANSWER"}


def _slow(q, turns=None, session=None):
    import time
    time.sleep(0.004)
    return {"text": "慢：" + q, "decision": "ANSWER"}


def test_press_html():
    agent = alang.wrap(_fast, name="demo-agent")
    rep = press(agent, ["q1", "q2", "q3"], qps=1000)
    html = report_html(rep)
    assert html.startswith("<!DOCTYPE html>"), html[:40]
    assert "压测报告" in html and "demo-agent" in html
    assert "<script>" not in html.lower(), "报告里不该有内联脚本"
    assert "P95" in html and "指标明细" in html


def test_compare_html():
    a = alang.wrap(_fast, name="快后端")
    b = alang.wrap(_slow, name="慢后端")
    cmp = compare(a, b, questions=["q1", "q2"], labels=["快后端", "慢后端"])
    html = report_html(cmp)
    assert "框架对比报告" in html
    assert "快后端" in html and "慢后端" in html
    assert "胜出" in html
    assert "P95 延迟对照" in html


def test_intent_html():
    rep = IntentEvalReport(
        accuracy=0.75, n=4,
        per_class={"compare": {"precision": 1.0, "recall": 1.0, "f1": 1.0, "n": 2},
                   "press": {"precision": 0.5, "recall": 0.5, "f1": 0.5, "n": 2}},
        confusion={"press->eval": 1},
        model_path="/models/Qwen3-0.6B", adapter_path="/out/adapter")
    html = report_html(rep)
    assert "意图识别评测报告" in html
    assert "75.0" in html          # 准确率卡片（百分比）
    assert "0.500" in html         # press 类的 P/R/F1
    assert "press-&gt;eval" in html   # 箭头被转义（安全渲染）
    assert "混淆矩阵" in html


def test_trust_and_exec_html():
    t = trust_report(["a", "b", "a", "a"], ["a", "b", "b", "a"],
                     confidences=[0.9, 0.8, 0.7, 0.95])
    h1 = report_html(t)
    assert "评测可信度报告" in h1 and "ECE" in h1

    rep = verify_code("print('hello-alang')")
    h2 = report_html(rep)
    assert "代码可执行性验证" in h2
    assert "hello-alang" in h2
    assert "是否跑通" in h2


def test_dispatch_and_escaping():
    # 带 to_html 的对象走它自己
    class Custom:
        def to_html(self):
            return "<html>custom</html>"

    assert report_html(Custom()) == "<html>custom</html>"

    # XSS：后端名里的标签必须转义
    evil = CompareReport(rows=[CompareRow(name="<script>alert(1)</script>",
                                          version="1.0", total=1, passed=1,
                                          latencies_ms=[1.0])],
                         n_questions=1, repeat=1)
    html = report_html(evil)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html

    # 不认识的类型要如实报错，不能静默返回空报告
    try:
        report_html(object())
    except TypeError as exc:
        assert "不认识" in str(exc)
    else:
        raise AssertionError("未知类型应当抛 TypeError")


def test_write_html():
    agent = alang.wrap(_fast, name="写盘测试")
    rep = press(agent, ["q1"], qps=1000)
    with tempfile.TemporaryDirectory() as td:
        p = write_html(rep, Path(td) / "sub" / "r.html", title="自定义标题")
        assert p.exists() and p.stat().st_size > 800
        text = p.read_text(encoding="utf-8")
        assert "自定义标题" in text and "写盘测试" in text


def main():
    test_press_html()
    test_compare_html()
    test_intent_html()
    test_trust_and_exec_html()
    test_dispatch_and_escaping()
    test_write_html()
    print("smoke_v20: PASS (6 组：压测/对比/意图/可信度+可执行/分派与转义/落盘)")


if __name__ == "__main__":
    main()
