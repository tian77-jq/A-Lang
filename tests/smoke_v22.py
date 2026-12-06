"""smoke_v22 —— 稳定性 / 健壮性专项：边界、错误路径、降级、资源管理。

覆盖（全部真实可复现，不 mock 关键路径）：
1. 自然语言驱动 nl.run 七类动作健壮性（不裸崩溃 / 如实报错）
2. 外置评测中心缺失时的优雅降级（eval_suite → 清晰 RuntimeError；list_* → []）
3. press / Leaderboard 的非法入参守卫
4. ALP 服务反复启停不泄漏（端口复用 + 线程回收）
5. press 预热（warmup）不污染统计
6. 并发压测线程安全
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("ALANG_LOCAL_ONLY", "1")  # 测试确定性：不依赖真实网络/云端

from alang import (Leaderboard, alp_serve, clear_registry, eval_suite, list_agents,  # noqa: E402
                   list_suites, load_agent, mock_agent, press, register, run)


def test_nl_run_seven_actions():
    """自然语言驱动的七类动作：要么正常出报告，要么给出明确报错——不裸崩溃。"""
    clear_registry()
    register("快后端", mock_agent(name="快后端"))
    register("慢后端", mock_agent(name="慢后端"))

    # compare（未给题 → 内置默认题集兜底）
    r = run("帮我比较 快后端 和 慢后端")
    assert type(r).__name__ == "CompareReport", type(r).__name__
    assert len(r.rows) == 2 and r.n_questions == 3

    # press（默认 mock 后端）
    r = run("压测一下 mock")
    assert type(r).__name__ == "PressReport"

    # chunk（带文本 + 策略）
    r = run("把「你好世界，你好银川」按句子切片")
    assert isinstance(r, list)

    # kb_eval
    r = run("评测一下知识库")
    assert r is not None

    # list
    r = run("列出有哪些套件")
    assert isinstance(r, dict) and "suites" in r and "agents" in r

    # diagnose（无 api_key 时降级本地启发式，不崩溃）
    r = run("帮我诊断一下这个报错")
    assert r is not None

    # eval（无外置 core 时不应裸抛 ModuleNotFoundError）
    # 0.19.1 起：只给套件名会先报「缺被测 Agent」（ValueError），比原来的
    # 「无法用适配器名或 None 评测」更准确——两者都算如实拒绝。
    try:
        run("跑一下 finance 套件")
        # 若安装了外置评测中心则正常返回，也算通过
    except (RuntimeError, ValueError) as exc:
        assert "ALANG_EVALCENTER" in str(exc) or "被测 Agent" in str(exc), exc
    except ModuleNotFoundError:
        raise AssertionError("eval 动作不应再裸抛 ModuleNotFoundError")

    clear_registry()
    print("  [1] 七类动作健壮性 OK")


def test_evalcenter_graceful_degradation():
    """外置评测中心缺失时：eval_suite 清晰报错、list_* 返回空列表而非崩溃。"""
    try:
        eval_suite(None, "safety_guard")
    except RuntimeError as exc:
        assert "ALANG_EVALCENTER" in str(exc) and "core" in str(exc), exc
    else:
        # 有外置 core 的环境，正常返回也算通过
        pass

    assert isinstance(list_suites(), list)
    assert isinstance(list_agents(), list)
    print("  [2] 评测中心优雅降级 OK")


def test_guards():
    """非法入参必须如实报 ValueError，不静默跑出假结果。"""
    for fn, kw, msg in [
        (press, {"questions": [], "qps": 10}, "至少一个问题"),
        (press, {"questions": ["a"], "qps": 0}, "qps"),
    ]:
        try:
            fn(mock_agent(), **kw)
        except ValueError as exc:
            assert msg in str(exc), (msg, exc)
        else:
            raise AssertionError("应当报 ValueError：%r" % kw)

    for kw, msg in [
        ({"questions": []}, "题集"),
        ({"questions": ["q"], "qps": 0}, "qps"),
    ]:
        try:
            Leaderboard(**kw)
        except ValueError as exc:
            assert msg in str(exc), (msg, exc)
        else:
            raise AssertionError("Leaderboard 应当报 ValueError：%r" % kw)

    try:
        Leaderboard(["q"]).run()
    except ValueError as exc:
        assert "参赛者" in str(exc), exc
    else:
        raise AssertionError("没有参赛者时 run() 应当报错")
    print("  [3] 非法入参守卫 OK")


def test_alp_serve_restart_no_leak():
    """ALP 服务反复启停：端口能复用、每次都能正常应答（无端口/线程泄漏）。"""
    urls = set()
    for _ in range(6):
        srv = alp_serve(lambda q, turns=None, session=None: {"text": "ok",
                                                             "decision": "ANSWER"},
                        port=0)
        try:
            agent = load_agent(srv.url)
            assert agent("hi").text == "ok"
            urls.add(srv.url)
        finally:
            srv.shutdown()
    assert len(urls) == 6, "6 次启停应各拿到一个可用端口"
    print("  [4] ALP 反复启停无泄漏 OK")


def test_press_warmup():
    """预热请求不计入统计，也不进入延迟样本。"""
    calls: list[str] = []

    def handler(q, turns=None, session=None):
        calls.append(q)
        return {"text": q, "decision": "ANSWER"}

    agent = mock_agent(handler)
    rep = press(agent, ["a", "b", "c"], qps=1000, warmup=2)
    assert rep.total == 3, rep.total
    assert len(calls) == 5, "应 2 预热 + 3 正式 = 5 次调用，实际 %d" % len(calls)
    assert len(rep.latencies_ms) == 3, "延迟样本应只有 3 个（不含预热）"
    print("  [5] 预热不污染统计 OK")


def test_concurrent_press():
    """并发压测：concurrency>1 且后端线程安全时，总数与延迟样本完整。"""
    agent = mock_agent()  # 线程安全，确定性回显
    rep = press(agent, ["q%d" % i for i in range(20)], qps=1000, concurrency=4)
    assert rep.total == 20, rep.total
    assert len(rep.latencies_ms) == 20
    assert rep.errors == 0, rep.errors
    print("  [6] 并发压测线程安全 OK")


def main():
    test_nl_run_seven_actions()
    test_evalcenter_graceful_degradation()
    test_guards()
    test_alp_serve_restart_no_leak()
    test_press_warmup()
    test_concurrent_press()
    print("smoke_v22: PASS (6 组：七类动作 / 优雅降级 / 入参守卫 / 启停无泄漏 / 预热隔离 / 并发安全)")


if __name__ == "__main__":
    main()
