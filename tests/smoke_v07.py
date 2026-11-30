"""故障注入冒烟自测 —— 借鉴 RateMyAgent 的 chaos 能力（v0.7）。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang import inject_faults, mock_agent, press  # noqa: E402
from alang.trace import tracer  # noqa: E402


def test_inject_error():
    agent = mock_agent()
    inj = inject_faults(agent, rate=1.0, faults=["timeout"], seed=1)
    ans = inj("问题")
    assert ans.error is not None and "timeout" in ans.error, ans.error
    assert ans.raw.get("injected") is True, ans.raw
    assert inj.stats()["injected"] == 1
    assert inj.stats()["fault_counts"] == {"timeout": 1}
    print("[PASS] inject_error: rate=1.0 注入 error 型故障 error=%s" % ans.error)


def test_inject_drop():
    agent = mock_agent()
    inj = inject_faults(agent, rate=1.0, faults=["drop"], seed=1)
    ans = inj("问题")
    # drop 抛 ConnectionError，被 Agent.ask 捕获为 error Answer（模拟后端断连→agent 报连接错误）
    assert ans.error is not None and "ConnectionError" in ans.error, ans.error
    assert "injected" in ans.error, ans.error
    assert inj.stats()["injected"] == 1
    print("[PASS] inject_drop: 断连被捕获为 error Answer，error=%s" % ans.error)


def test_rate_zero_no_inject():
    agent = mock_agent()
    inj = inject_faults(agent, rate=0.0, faults=["timeout"], seed=1)
    ans = inj("问题")
    assert ans.error is None, ans.error
    assert inj.stats()["injected"] == 0
    print("[PASS] rate_zero: 不注入")


def test_press_fault_rate():
    tracer.clear()
    agent = mock_agent()
    rep = press(agent, ["q"] * 200, qps=500, duration=0.4,
                fault_rate=0.5, faults=["timeout"], fault_seed=7)
    fs = rep.fault_stats
    assert fs is not None
    assert fs["injected"] > 0, fs
    assert fs["fault_counts"].get("timeout", 0) == fs["injected"], fs
    assert rep.errors >= fs["injected"], (rep.errors, fs["injected"])
    md = rep.to_markdown()
    assert "故障注入" in md and "真实错误率" in md, md
    print("[PASS] press_fault: 注入 %d 次，errors=%d，报告含故障段" %
          (fs["injected"], rep.errors))


def test_unknown_fault():
    try:
        inject_faults(mock_agent(), faults=["bogus"])
        raise AssertionError("未知故障类型应报错")
    except ValueError:
        pass
    print("[PASS] unknown_fault: 拒绝未知故障类型")


if __name__ == "__main__":
    tracer.clear()
    test_inject_error()
    test_inject_drop()
    test_rate_zero_no_inject()
    test_press_fault_rate()
    test_unknown_fault()
    print("\n全部 5 项故障注入自测通过。")
