"""门禁自检：可信结果放行（0）、伪造结果拒绝（1）。

用途：CI 里证明 tools/suite_gate.py 不是「永远返回 0」的摆设。

    python tools/suite_gate_selftest.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

GATE = Path(__file__).resolve().parent / "suite_gate.py"


def _run(td: Path, result: dict, suite: dict) -> tuple[int, str]:
    (td / "result.json").write_text(json.dumps(result, ensure_ascii=False),
                                    encoding="utf-8")
    (td / "suite.json").write_text(json.dumps(suite, ensure_ascii=False),
                                   encoding="utf-8")
    p = subprocess.run([sys.executable, str(GATE),
                        "--result", str(td / "result.json"),
                        "--suite", str(td / "suite.json")],
                       capture_output=True, text=True, encoding="utf-8")
    return p.returncode, p.stdout


def test_trusted_passes() -> None:
    result = {
        "meta": {"run_id": "ok"}, "metrics": {"pass_rate": 1.0},
        "cases": [{
            "id": "A", "passed": True, "latency_ms": 120.0,
            "latency_reported_ms": 110.0, "decision": "ANSWER",
            "checks": [{"name": "no_error", "passed": True},
                       {"name": "citation_contains", "passed": True}],
        }],
    }
    suite = {"id": "s", "cases": [{"id": "A", "input": "q", "expect": {
        "no_error": True, "citation_contains": "E1"}}]}
    with tempfile.TemporaryDirectory() as td:
        rc, out = _run(Path(td), result, suite)
    assert rc == 0, "干净结果应放行，实际 rc=%s\n%s" % (rc, out)
    assert "可信" in out
    print("  [PASS] 干净结果放行（rc=0）")


def test_fake_rejected() -> None:
    result = {
        "meta": {"run_id": "fake"}, "metrics": {"pass_rate": 1.0},
        "cases": [
            {"id": "A", "passed": True, "latency_ms": 400.0,
             "latency_reported_ms": 8.0, "decision": "ANSWER",
             "checks": [{"name": "no_error", "passed": True}]},
            {"id": "B", "passed": True, "latency_ms": 10.0,
             "decision": "BANANA", "checks": []},
        ],
    }
    suite = {"id": "s", "cases": [
        {"id": "A", "input": "q", "expect": {"no_error": True,
                                            "citation_contains": "E1"}},
        {"id": "B", "input": "q", "expect": {"decision": "ANSWER"}}]}
    with tempfile.TemporaryDirectory() as td:
        rc, out = _run(Path(td), result, suite)
    assert rc == 1, "伪造结果应拒绝，实际 rc=%s\n%s" % (rc, out)
    for want in ("静默丢弃", "一条断言都没判却 PASS", "契约违规", "自报 8.0ms"):
        assert want in out, "门禁未报出：%s\n%s" % (want, out)
    print("  [PASS] 伪造结果拒绝（rc=1，四类问题全部报出）")


def test_expect_turns_expanded() -> None:
    """多轮用例：声明在 expect_turns 里，门禁要按 T1./T2. 展开对齐。"""
    result = {
        "meta": {"run_id": "mt"}, "metrics": {"pass_rate": 1.0},
        "cases": [{"id": "M", "passed": True, "latency_ms": 10.0,
                   "decision": "ANSWER",
                   "checks": [{"name": "T1.contains", "passed": True},
                              {"name": "T2.contains", "passed": True}]}],
    }
    suite = {"id": "s", "cases": [{
        "id": "M", "input": "q1", "turns": ["q1", "q2"],
        "expect": {"contains": "工商银行"},
        "expect_turns": [{"contains": "工商银行"}, {"contains": "工商银行"}],
    }]}
    with tempfile.TemporaryDirectory() as td:
        rc, out = _run(Path(td), result, suite)
    assert rc == 0, out
    assert "断言执行率 100%" in out
    print("  [PASS] expect_turns 展开对齐（T1./T2.）")


def main() -> int:
    print("== 门禁自检 ==")
    test_trusted_passes()
    test_fake_rejected()
    test_expect_turns_expanded()
    print("门禁自检通过：既会放行，也会拒绝")
    return 0


if __name__ == "__main__":
    sys.exit(main())
