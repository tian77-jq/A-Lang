"""smoke_v73 —— probe_agent：离线探针子进程 → A-Lang Agent，白名单环境 + fail-closed。

对应上游复盘（openai/openai-agents-python #7050）：每个离线复现案例都要把
probe.py 包成后端，过去每个案例手写一遍 subprocess；且 os.environ.copy() 会把
外层 shell 的 OPENAI_API_KEY / OPENAI_AGENTS_DISABLE_TRACING 继承给子进程，
曾实测一个 tracing 开关让上游 6 条 pytest 静默报错。

本 smoke 验证：
1) build_probe_env 默认只透传白名单系统变量，不继承 API key / 框架开关 / PYTHONPATH；
2) probe_agent 通过 input_env 传用例输入、解析结果行、支持显式 env 与自定义前缀；
3) 非零退出、无结果行、非法 JSON、超时、命令不存在全部 ERROR（fail-closed）；
4) cmd 传字符串/空列表直接拒绝（不经 shell）；
5) 与 run_suite / eval_suite + json_field + by_tag 门槛端到端兼容。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import probe_agent  # noqa: E402
from alang.probe import build_probe_env  # noqa: E402
from alang.suite import Case, Suite, run_suite  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


CHILD = r'''
import json, os, sys, time
scenario = os.environ.get("SCENARIO")
if scenario == "boom":
    print("stderr detail", file=sys.stderr)
    sys.exit(3)
if scenario == "noline":
    print("no result here")
    sys.exit(0)
if scenario == "badjson":
    print("ALANG_RESULT={not-json")
    sys.exit(0)
if scenario == "sleep":
    time.sleep(5)
payload = {
    "scenario": scenario,
    "cwd": os.getcwd().replace("\\", "/"),
    "has_api_key": "OPENAI_API_KEY" in os.environ,
    "has_trace": "OPENAI_AGENTS_DISABLE_TRACING" in os.environ,
    "has_pythonpath": "PYTHONPATH" in os.environ,
    "has_path": bool(os.environ.get("PATH")),
    "extra": os.environ.get("EXTRA"),
    "calls": [1, 2],
}
print("noise before")
print(os.environ.get("OUT_PREFIX", "ALANG_RESULT=") + json.dumps(payload))
'''


def main() -> int:
    td = tempfile.mkdtemp(prefix="alang_probe_")
    child = Path(td) / "child.py"
    child.write_text(CHILD, encoding="utf-8")
    saved = {k: os.environ.get(k) for k in (
        "OPENAI_API_KEY", "OPENAI_AGENTS_DISABLE_TRACING", "PYTHONPATH", "EXTRA")}
    os.environ["OPENAI_API_KEY"] = "sk-should-not-leak"
    os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "1"
    os.environ["PYTHONPATH"] = str(ROOT)
    os.environ.pop("EXTRA", None)
    try:
        print("== 1. build_probe_env 白名单与显式环境 ==")
        env = build_probe_env(env={"OPENAI_AGENTS_DISABLE_TRACING": "1"},
                              input_env="SCENARIO", input_value="ok")
        ok("不继承 OPENAI_API_KEY", "OPENAI_API_KEY" not in env)
        ok("不继承 PYTHONPATH", "PYTHONPATH" not in env)
        ok("显式 env 会进入子进程", env.get("OPENAI_AGENTS_DISABLE_TRACING") == "1")
        ok("用例输入写入 input_env", env.get("SCENARIO") == "ok")
        ok("继承 PATH（存在时）", ("PATH" in env) == ("PATH" in os.environ))
        narrow = build_probe_env(inherit=["PATH"], env={"ONLY": "x"})
        ok("inherit 可收窄白名单",
           "ONLY" in narrow and "TEMP" not in narrow and "TMP" not in narrow,
           str(sorted(narrow)))
        ok("不传 input_env 时不写输入变量",
           "ALANG_INPUT" not in build_probe_env(input_env=None, input_value="x"))

        print("== 2. probe_agent 正常路径 ==")
        agent = probe_agent([sys.executable, str(child)], name="child-probe",
                            version="v1", input_env="SCENARIO", cwd=td,
                            env={"EXTRA": "yes"}, timeout_s=20)
        ans = agent("ok")
        ok("decision 为 ANSWER", ans.decision == "ANSWER", str(ans.error))
        ok("raw 即探针 JSON", ans.raw.get("scenario") == "ok" and ans.raw.get("calls") == [1, 2],
           str(ans.raw))
        ok("text 是观测 JSON", json.loads(ans.text)["scenario"] == "ok")
        ok("默认不透传 OPENAI_API_KEY", ans.raw.get("has_api_key") is False)
        ok("默认不透传框架开关", ans.raw.get("has_trace") is False)
        ok("默认不透传 PYTHONPATH", ans.raw.get("has_pythonpath") is False)
        ok("显式 env 已传入", ans.raw.get("extra") == "yes")
        ok("cwd 生效", Path(ans.raw["cwd"]).resolve() == Path(td).resolve(),
           ans.raw.get("cwd"))
        ok("记录墙钟延迟", isinstance(ans.latency_ms, float) and ans.latency_ms >= 0)
        ok("Agent 元信息保留", agent.name == "child-probe" and agent.version == "v1")

        print("== 3. 显式 env 开关 / 自定义前缀 / 无输入变量 ==")
        agent2 = probe_agent([sys.executable, str(child)], input_env=None,
                             result_prefix="RESULT=", cwd=td,
                             env={"SCENARIO": "direct", "OUT_PREFIX": "RESULT=",
                                  "OPENAI_AGENTS_DISABLE_TRACING": "1"},
                             timeout_s=20)
        a2 = agent2("ignored")
        ok("自定义 result_prefix 生效", a2.decision == "ANSWER" and a2.raw.get("scenario") == "direct",
           str(a2.error))
        ok("显式开启的开关能传入", a2.raw.get("has_trace") is True)

        print("== 4. 失败路径全部 fail-closed ==")
        def run_case(scenario: str, *, timeout_s: float = 20):
            a = probe_agent([sys.executable, str(child)], input_env="SCENARIO",
                            cwd=td, timeout_s=timeout_s)
            return a(scenario)

        r_boom = run_case("boom")
        ok("非零退出 → ERROR", r_boom.decision == "ERROR" and r_boom.error.startswith("probe_exit_3"),
           str(r_boom.error))
        ok("非零退出附带 stderr 摘要", "stderr detail" in (r_boom.error or ""), str(r_boom.error))
        r_noline = run_case("noline")
        ok("无结果行 → ERROR", r_noline.decision == "ERROR"
           and r_noline.error.startswith("probe_no_result"), str(r_noline.error))
        r_bad = run_case("badjson")
        ok("非法 JSON → ERROR", r_bad.decision == "ERROR"
           and r_bad.error.startswith("probe_invalid_json"), str(r_bad.error))
        r_sleep = run_case("sleep", timeout_s=0.3)
        ok("超时 → ERROR", r_sleep.decision == "ERROR"
           and r_sleep.error.startswith("probe_timeout"), str(r_sleep.error))
        a_missing = probe_agent(["alang-no-such-binary-xyz"], timeout_s=5)
        r_missing = a_missing("x")
        ok("命令不存在 → ERROR", r_missing.decision == "ERROR"
           and r_missing.error.startswith("probe_spawn_failed"), str(r_missing.error))

        print("== 5. 参数校验 ==")
        try:
            probe_agent("python child.py")
            bad_str = False
        except TypeError:
            bad_str = True
        ok("cmd 为字符串直接拒绝", bad_str)
        try:
            probe_agent([])
            bad_empty = False
        except ValueError:
            bad_empty = True
        ok("cmd 为空列表直接拒绝", bad_empty)

        print("== 6. run_suite / by_tag / eval_suite 端到端 ==")
        suite = Suite(
            id="probe_agent_suite",
            thresholds={"pass_rate": 1.0, "by_tag.bug.pass_rate": 1.0,
                        "by_tag.control.pass_rate": 1.0},
            cases=[
                Case(id="BUG_OK", input="ok", tags=["bug"], expect={
                    "json_field": {"path": "scenario", "equals": "ok"}}),
                Case(id="BUG_LIST", input="ok", tags=["bug"], expect={
                    "json_field": {"path": "calls.1", "equals": 2}}),
                Case(id="CTRL_BOOM", input="boom", tags=["control"], expect={
                    "json_field": {"path": "scenario", "equals": "boom"}}),
            ],
        )
        res = run_suite(suite, agent)
        ok("执行错误判失败且带 execution_error 标记",
           res.metrics["passed"] == 2 and res.metrics["failed"] == 1,
           str(res.metrics.get("passed")))
        ok("by_tag 分组指标可用",
           res.metrics["by_tag"]["bug"]["pass_rate"] == 1.0
           and res.metrics["by_tag"]["control"]["pass_rate"] == 0.0,
           str(res.metrics.get("by_tag")))
        met, reasons = suite.meets_thresholds(res.metrics)
        ok("by_tag 门槛拦截 control 全败", met is False
           and any("by_tag.control" in r for r in reasons), str(reasons))

        with tempfile.TemporaryDirectory() as out:
            sp = Path(td) / "suite.json"
            sp.write_text(json.dumps({
                "schema": "suite/1", "id": "probe_agent_e2e", "version": "1.0",
                "description": "probe_agent e2e",
                "thresholds": {"pass_rate": 1.0, "by_tag.bug.pass_rate": 1.0,
                               "by_tag.control.pass_rate": 1.0},
                "cases": [
                    {"id": "B1", "input": "ok", "tags": ["bug"], "expect": {
                        "json_field": {"path": "scenario", "equals": "ok"}}},
                    {"id": "C1", "input": "ok", "tags": ["control"], "expect": {
                        "json_field": {"path": "has_api_key", "equals": False}}},
                ],
            }), encoding="utf-8")
            from alang import eval_suite
            r = eval_suite(agent, str(sp), out_dir=out, quiet=True)
            ok("eval_suite 端到端通过", r.metrics["passed"] == 2 and r.metrics["failed"] == 0,
               str(r.metrics))
            clean = Suite(id="clean_gate", thresholds={"pass_rate": 1.0})
            met_ok, reasons_ok = clean.meets_thresholds(
                {"failed": 0, "n_cases": 2, "pass_rate": 1.0})
            ok("全过且达到门槛时放行", met_ok is True and reasons_ok == [], str(reasons_ok))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    print(f"smoke_v73: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())