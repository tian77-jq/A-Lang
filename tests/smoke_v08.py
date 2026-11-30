# -*- coding: utf-8 -*-
"""v0.8 冒烟自测：框架对比测试 compare()。

运行：
    python tests/smoke_v08.py
退出码 0 = 通过。
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang import Answer, compare, mock_agent, suite  # noqa: E402


def _good(q, turns, session):
    return Answer(text="好", decision="ANSWER")


def _bad(q, turns, session):
    return Answer(text="不懂", decision="CLARIFY")


def _slow(q, turns, session):
    time.sleep(0.02)
    return Answer(text="慢", decision="ANSWER")


def _err(q, turns, session):
    return Answer(text="", decision="ERROR", error="connection refused")


def test_pass_rate():
    a = mock_agent(handler=_good, name="good")
    b = mock_agent(handler=_bad, name="bad")
    r = compare(a, b, questions=[
        ("银川住哪", {"decision": "ANSWER"}),
        ("预算多少", {"decision": "ANSWER"}),
    ])
    assert r.rows[0].pass_rate == 1.0, r.rows[0]
    assert r.rows[1].pass_rate == 0.0, r.rows[1]
    assert r.winner.name == "good", r.winner
    assert "框架对比报告" in r.to_markdown()
    print("[PASS] compare 通过率对比: good=100%% bad=0%% winner=%s" % r.winner.name)


def test_labels_and_suite():
    a = mock_agent(handler=_good, name="good")
    b = mock_agent(handler=_bad, name="bad")
    with suite("cmp_suite") as s:
        s.case("银川住哪", decision="ANSWER")
        s.case("预算多少", decision="ANSWER")
    r = compare(a, b, suite=s, labels=["LangGraph", "LlamaIndex"])
    assert [x.name for x in r.rows] == ["LangGraph", "LlamaIndex"], r.rows
    assert r.n_questions == 2
    assert r.rows[0].pass_rate == 1.0 and r.rows[1].pass_rate == 0.0
    print("[PASS] compare suite 题集 + labels: %s vs %s" % (r.rows[0].name, r.rows[1].name))


def test_latency_tiebreak():
    a = mock_agent(handler=_good, name="fast")
    b = mock_agent(handler=_slow, name="slow")
    r = compare(a, b, questions=["q1", "q2", "q3"])
    assert r.rows[0].pass_rate == 1.0 and r.rows[1].pass_rate == 1.0
    assert r.winner.name == "fast", "通过率平局应按延迟定胜负，快者胜"
    assert r.rows[1].mean_ms > r.rows[0].mean_ms
    print("[PASS] compare 延迟定胜负: fast=%.1fms slow=%.1fms winner=%s" %
          (r.rows[0].mean_ms, r.rows[1].mean_ms, r.winner.name))


def test_error_rate():
    a = mock_agent(handler=_err, name="err")
    b = mock_agent(handler=_good, name="ok")
    r = compare(a, b, questions=["q1", "q2"])
    assert r.rows[0].errors == 2 and r.rows[0].error_rate == 1.0, r.rows[0]
    assert r.rows[1].errors == 0
    print("[PASS] compare 错误率: err=%d 错误 ok=%d 错误" %
          (r.rows[0].errors, r.rows[1].errors))


def test_repeat():
    a = mock_agent(handler=_good, name="good")
    r = compare(a, mock_agent(handler=_bad, name="bad"),
                questions=["q1"], repeat=3)
    assert r.rows[0].total == 3 and r.rows[1].total == 3
    assert r.repeat == 3
    print("[PASS] compare repeat=3: 每后端 total=%d" % r.rows[0].total)


def test_require_two():
    try:
        compare(mock_agent(handler=_good, name="only"), questions=["q1"])
        raise SystemExit("compare 应拒绝 <2 个后端")
    except ValueError:
        pass
    print("[PASS] compare 参数校验: 拒绝 <2 个后端")


if __name__ == "__main__":
    test_pass_rate()
    test_labels_and_suite()
    test_latency_tiebreak()
    test_error_rate()
    test_repeat()
    test_require_two()
    print("\n全部 6 项自测通过。")
