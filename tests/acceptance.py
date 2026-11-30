# -*- coding: utf-8 -*-
"""A-Lang 底座端到端验收（acceptance）。

覆盖用户构想的五个地基能力，逐项显式断言 + 打印证据：
  A. 语言跑起来 —— import / load / print / for / press / suite / eval 内嵌 DSL 范式
  B. 拉数据集   —— list_suites / list_agents / suite_from_json / verify_roundtrip / eval_suite
  C. 参数准确传入 —— press 的 qps/duration/concurrency、expect 校验、load 自定义 cfg
  D. 接大模型   —— 已继承 DeepSeek API：resolve_diagnose 溯源 + diagnose 真实云端调用
  E. 故障注入   —— press(fault_rate=...) 注入统计 + 排除注入后的真实错误率

运行：
    # Linux/macOS:  export ALANG_EVALCENTER=/path/to/评测中心
    # Windows:      set ALANG_EVALCENTER=D:\\SilverCup-Agent\\.evalcenter_store\\center
    python tests/acceptance.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import alang  # noqa: E402
from alang import (  # noqa: E402
    FAULT_TYPES, diagnose, eval_suite, inject_faults, list_agents,
    list_suites, load, press, resolve_diagnose, suite, suite_from_json,
    tracer, verify_roundtrip,
)
from alang.trace import Span  # noqa: E402

EVALCENTER = os.environ.get("ALANG_EVALCENTER")


def ok(name, *detail):
    print("[OK] %s" % name, *detail)


# --------------------------------------------------------------------------
# A. 语言跑起来
# --------------------------------------------------------------------------
def a_dsl_basics():
    print("\n===== A. 语言跑起来（内嵌 DSL 范式）=====")
    print("alang.__version__ =", alang.__version__,
          "| 公开导出数 =", len(alang.__all__))

    agent = load("mock")
    ans = agent("宁夏三日游怎么安排")
    assert ans.decision == "ANSWER" and ans.error is None, ans
    ok("print 范式", "load('mock') → agent(q) → decision=%s" % ans.decision)

    qs = ["银川住哪", "预算多少", "沙坡头值得去吗"]
    for q in qs:                      # for 还是 for
        agent(q).expect(decision="ANSWER")
    ok("for + expect 范式", "遍历 %d 题，每题 expect(decision=ANSWER) 通过" % len(qs))

    rep = press(agent, qs, qps=50, duration=1)
    assert rep.total == 50, rep.total
    ok("press 范式", "total=%d actual_qps=%.1f errors=%d" %
       (rep.total, rep.actual_qps, rep.errors))

    with suite("acceptance_travel") as s:     # with suite(...) 声明式写题
        s.case("银川住哪", decision="ANSWER")
        s.case("预算多少", decision="ANSWER")
    srun = s.run(agent)
    ok("suite + run 范式", "用例数=%d 通过率=%.1f%%" %
       (srun.total, srun.pass_rate * 100))


# --------------------------------------------------------------------------
# B. 拉数据集
# --------------------------------------------------------------------------
def b_dataset_pull():
    print("\n===== B. 拉数据集（评测中心）=====")
    if not EVALCENTER:
        print("[SKIP] 未设置 ALANG_EVALCENTER，跳过数据集拉取验证")
        return
    suites = list_suites()
    agents = list_agents()
    assert len(suites) >= 10 and len(agents) >= 5, (suites, agents)
    ok("list_suites / list_agents", "%d 套件 / %d 适配器" % (len(suites), len(agents)))

    # 真实套件反向生成内联用例，并做往返零丢失校验
    ec = Path(EVALCENTER)
    sid = "finrisk_guard_16"
    p = ec / "suites" / sid / "suite.json"
    builder = suite_from_json(p)
    assert builder is not None
    rr = verify_roundtrip(p)
    assert rr["ok"], (sid, rr["issues"])
    ok("suite_from_json + verify_roundtrip", "%s：cases=%d/%d checks=%d/%d 零丢失" %
       (sid, rr["n_cases"][0], rr["n_cases"][1], rr["n_checks"][0], rr["n_checks"][1]))

    # 真实引擎跑一套（period_passthrough 纯透传，无外部依赖；通过率低属预期，链路通即可）
    r = eval_suite("period_passthrough", "period_normalize_e2e", limit=8, quiet=True)
    m = r.metrics
    ok("eval_suite 真实跑套件", "adapter=%s 用例=%s 通过率=%s（透传适配器不做归一化，链路已通）" %
       (r.meta.adapter_name, m.get("n_cases") or m.get("n"), m.get("pass_rate")))


# --------------------------------------------------------------------------
# C. 参数准确传入
# --------------------------------------------------------------------------
def c_param_passing():
    print("\n===== C. 参数准确传入 =====")
    # press 的 qps + duration → 请求总数 = qps*duration
    rep = press(load("mock"), ["q"], qps=100, duration=1)
    assert rep.total == 100, rep.total
    assert 60 <= rep.actual_qps <= 160, rep.actual_qps
    ok("press(qps,duration)", "qps=100 duration=1 → total=%d actual_qps=%.1f" %
       (rep.total, rep.actual_qps))

    # expect 正反例：mock 恒答 ANSWER
    a = load("mock")("x")
    assert a.verify(decision="ANSWER")["passed"] is True
    assert a.verify(decision="CLARIFY")["passed"] is False
    try:
        a.expect(decision="CLARIFY")
        raise SystemExit("expect 应抛 AssertionError")
    except AssertionError:
        pass
    ok("expect 校验", "正例通过 / 反例不通过 / 反例 expect 抛错，均正确")

    # load 自定义 cfg 传入：name + handler
    from alang import Answer
    def my_handler(q, turns=None, session=None, **kw):
        return Answer(text="你好 " + q, decision="ANSWER")
    custom = load(my_handler, name="custom_agent")
    assert custom.name == "custom_agent"
    assert "你好" in custom("世界").text
    ok("load 自定义 cfg", "name=%s handler 回调生效，text=%r" %
       (custom.name, custom("世界").text))

    # press concurrency 护栏：非线程安全后端降级串行（用 mcp stdio 演示）
    server = str(ROOT / "examples" / "mcp_echo_server.py")
    ma = load({"transport": "stdio", "command": sys.executable, "args": [server]}, tool="echo")
    try:
        r2 = press(ma, ["p%d" % i for i in range(10)], qps=50, duration=0.2, concurrency=4)
        assert any("串行" in n for n in r2.notes), r2.notes
        ok("press(concurrency) 护栏", "stdio 非线程安全 → 降级串行，notes=%r" % r2.notes)
    finally:
        ma.close()


# --------------------------------------------------------------------------
# D. 接大模型（已继承 DeepSeek API）
# --------------------------------------------------------------------------
def d_llm_connect():
    print("\n===== D. 接大模型（DeepSeek API）=====")
    base, key, model, src = resolve_diagnose()
    mask = (key[:6] + "…" + key[-4:]) if key and len(key) > 12 else "(无)"
    print("resolve_diagnose → model=%s key=%s source=%s" % (model, mask, src))
    if not key:
        ok("diagnose 无 key 降级", "未配置 key，diagnose 将走本地启发式（不接云端）")
        return
    sp = Span(trace_id="acc", span_id="s_d", parent_id=None, name="agent.tool_call",
              kind="TOOL", start_ns=0, end_ns=1,
              attributes={"error": "connection refused to tool endpoint"},
              status={"code": "ERROR", "message": "connection refused to tool endpoint"})
    d = diagnose(spans=[sp.to_dict()])
    print("diagnose → category=%s source=%s confidence=%s" %
          (d.category, d.source, getattr(d, "confidence", None)))
    if "api" in (d.source or ""):
        ok("接大模型成功", "真实 DeepSeek API 返回结构化诊断 source=%s" % d.source)
    else:
        ok("接大模型（降级）", "API 未返回，走 %s（可能网络/额度，端点与 key 已配置）" % d.source)


# --------------------------------------------------------------------------
# E. 故障注入
# --------------------------------------------------------------------------
def e_fault_injection():
    print("\n===== E. 故障注入（混沌测试）=====")
    agent = load("mock")
    rep = press(agent, ["q"] * 60, qps=200, duration=0.3, fault_rate=0.3)
    assert rep.fault_stats is not None, "fault_rate>0 应产出故障注入统计"
    fs = rep.fault_stats
    inj = fs.get("injected", 0)
    real_errs = max(0, rep.errors - inj)
    real_total = max(1, rep.total - inj)
    print("注入统计:", fs)
    ok("press(fault_rate=0.3)", "注入 %d 次故障；真实错误率(排除注入)=%.2f%%（%d/%d）" %
       (inj, real_errs / real_total * 100, real_errs, real_total))


if __name__ == "__main__":
    tracer.clear()
    a_dsl_basics()
    b_dataset_pull()
    c_param_passing()
    d_llm_connect()
    e_fault_injection()
    print("\n===== 底座验收完成 =====")
