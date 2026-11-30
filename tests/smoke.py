"""A语言 冒烟自测（纯标准库，零依赖，任何解释器都能跑）。

运行：
    python tests/smoke.py
退出码 0 = 通过，非 0 = 失败。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alang import load, press, tracer, virtual_env  # noqa: E402


def main() -> int:
    # 1) 导入 mock agent
    agent = load("mock")
    assert agent.name == "mock", agent.name

    # 2) 提问 + 归一化结果
    ans = agent("hello")
    assert ans.decision == "ANSWER", ans.decision
    assert ans.error is None, ans.error

    # 3) 断言：正例通过、反例不通过、expect 会抛
    assert ans.verify(decision="ANSWER", no_error=True)["passed"] is True
    assert ans.verify(decision="CLARIFY")["passed"] is False
    try:
        ans.expect(decision="CLARIFY")
        raise AssertionError("expect 应当抛 AssertionError")
    except AssertionError:
        pass

    # 4) 压测
    rep = press(agent, ["a", "b", "c", "d"], qps=1000, expect={"no_error": True})
    assert rep.total == 4, rep.total
    assert rep.errors == 0, rep.errors
    assert len(rep.latencies_ms) == 4, rep.latencies_ms
    assert rep.pass_rate == 1.0, rep.pass_rate

    # 5) 虚拟环境部署 + 采样 + 二维码
    env = virtual_env(agent, out_dir="tests/_smoke_deploy")
    env.deploy()
    assert "manifest.json" in [p.name for p in env.out_dir.iterdir()]
    recs = env.probe(["x", "y"])
    assert len(recs) == 2, len(recs)
    assert env.qr()

    # 6) trace 导出
    p = tracer.flush("tests/_smoke_trace.jsonl")
    spans = tracer.export()
    assert spans and Path(p).exists()

    print("smoke OK: spans=%d, qps=%.1f, p50=%.1fms, p95=%.1fms" % (
        len(spans), rep.actual_qps, rep.p50_ms, rep.p95_ms))
    return 0


if __name__ == "__main__":
    sys.exit(main())
