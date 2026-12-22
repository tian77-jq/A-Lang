"""smoke_v52 —— A2P 智能体运行状态上报协议（a2p/1）。

覆盖（纯标准库）：
- JSON Schema 基本约束与文件同步
- build_state_report / validate_state_report / validate_reports
- A2P → horizon 字段映射（恢复率、状态保持率、尝试次数、卡死）
- JSON 单条 / reports 容器 / JSONL 三种输入，horizon 自动识别
- 错误与警告分级；非法 A2P 被 horizon 拒收；非 A2P 旧输入仍走原路径
- CLI：a2p spec / schema / demo / validate + horizon --input A2P JSONL --gate
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import alang  # noqa: E402
from alang import a2p  # noqa: E402
from alang.horizon import evaluate_horizon  # noqa: E402

PASS = 0


def ok(name, cond, detail=""):
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def _run(args):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    return subprocess.run([sys.executable, "-m", "alang"] + args, cwd=str(ROOT),
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, timeout=120)


def test_schema_and_docs():
    schema = a2p.state_report_schema()
    req = schema["required"]
    ok("schema 必填字段齐全",
       set(req) == {"protocol", "run_id", "status", "outcome", "lifecycle", "state_checks"})
    ok("schema protocol 固定 a2p/1", schema["properties"]["protocol"]["const"] == "a2p/1")
    ok("schema 状态枚举与代码一致",
       schema["properties"]["status"]["enum"] == list(a2p.ALLOWED_STATUS))
    doc_schema = json.loads((ROOT / "docs" / "A2P_STATE.schema.json").read_text(encoding="utf-8"))
    pkg_schema = json.loads((ROOT / "alang" / "specs" / "A2P_STATE.schema.json").read_text(encoding="utf-8"))
    ok("schema 文件与代码生成一致",
       doc_schema == schema and pkg_schema == schema and doc_schema == pkg_schema)
    doc_spec = (ROOT / "docs" / "A2P_SPEC.md").read_text(encoding="utf-8")
    pkg_spec = (ROOT / "alang" / "specs" / "A2P_SPEC.md").read_text(encoding="utf-8")
    ok("A2P_SPEC docs 与包内副本一致", doc_spec == pkg_spec and "a2p/1" in doc_spec)
    ok("规范包含关键边界说明",
       "不控制" in doc_spec and "ALP" in doc_spec and "horizon" in doc_spec)
    doc_bounds = (ROOT / "docs" / "PROTOCOL_BOUNDARIES.md").read_text(encoding="utf-8")
    pkg_bounds = (ROOT / "alang" / "specs" / "PROTOCOL_BOUNDARIES.md").read_text(encoding="utf-8")
    ok("三协议边界文档 docs 与包内副本一致",
       doc_bounds == pkg_bounds and all(x in doc_bounds for x in ("ALP", "A2P", "AER")))
    ok("A2P 规范不再把测试编号当发布版本",
       "在 v52" not in doc_spec and "alang/specs/PROTOCOL_BOUNDARIES.md" in doc_spec)


def test_build_and_validate():
    demo = a2p.a2p_demo()
    rep = a2p.validate_state_report(demo)
    ok("demo 报告合规且无警告", rep["ok"] and not rep["warnings"], rep)
    ok("alang 包导出 A2P 符号",
       alang.A2P_VERSION == "a2p/1" and alang.build_state_report is a2p.build_state_report)
    # 非 A2P / 类型错误
    bad = dict(demo)
    bad["protocol"] = "alp/1"
    ok("错误 protocol 被拒", not a2p.validate_state_report(bad)["ok"])
    bad = json.loads(json.dumps(demo))
    bad["outcome"]["passed"] = "yes"
    ok("outcome.passed 字符串被拒", not a2p.validate_state_report(bad)["ok"])
    bad = json.loads(json.dumps(demo))
    bad["lifecycle"]["steps"] = -1
    ok("负步数被拒", not a2p.validate_state_report(bad)["ok"])
    bad = json.loads(json.dumps(demo))
    bad["state_checks"][0]["passed"] = 1
    ok("state_checks.passed 非布尔被拒", not a2p.validate_state_report(bad)["ok"])
    bad = json.loads(json.dumps(demo))
    del bad["state_checks"]
    ok("缺少 state_checks 被拒", not a2p.validate_state_report(bad)["ok"])
    # 警告而不是错误
    warned = a2p.build_state_report("w-1", status="failed", passed=False,
                                    steps=3, interrupted=True, recovered=None,
                                    state_checks=[])
    v = a2p.validate_state_report(warned)
    ok("证据缺失是警告不是错误", v["ok"] and len(v["warnings"]) >= 2, v)
    ok("警告包含恢复与状态检查提示",
       any("recovered" in w for w in v["warnings"])
       and any("state_checks=[]" in w for w in v["warnings"]))
    stalled = a2p.build_state_report("s-1", status="stalled", passed=False, steps=8,
                                     step_budget_exceeded=False, state_checks=[])
    ok("stalled 与预算字段不一致给警告",
       any("step_budget_exceeded=false" in w for w in a2p.validate_state_report(stalled)["warnings"]))


def test_mapping():
    r1 = a2p.build_state_report("r1", case_id="C1", status="recovered", passed=True, steps=10,
                                interrupted=True, recovered=True, recovery_attempts=2,
                                state_checks=[{"name": "a", "passed": True},
                                              {"name": "b", "passed": True}])
    r2 = a2p.build_state_report("r2", case_id="C2", status="failed", passed=False, steps=6,
                                interrupted=True, recovered=False, recovery_attempts=1,
                                state_checks=[{"name": "a", "passed": True},
                                              {"name": "b", "passed": False}],
                                failure_reason="状态丢失")
    r3 = a2p.build_state_report("r3", case_id="C3", status="completed", passed=True, steps=4,
                                interrupted=False, state_checks=[{"name": "a", "passed": True}])
    rep = evaluate_horizon([r1, r2, r3])
    m = rep.metrics
    ok("A2P 映射：样本数 3", m["total"] == 3)
    ok("A2P 映射：完成率 2/3", m["passed"] == 2 and abs(m["pass_rate"] - 0.6667) < 1e-4, m)
    ok("A2P 映射：中断样本 2、恢复 1",
       m["interrupted"] == 2 and m["recovered"] == 1
       and abs(m["interrupt_recovery_rate"] - 0.5) < 1e-4, m)
    ok("A2P 映射：状态保持 4/5",
       m["state_checks_total"] == 5 and m["state_checks_passed"] == 4
       and abs(m["state_retention_rate"] - 0.8) < 1e-4, m)
    ok("A2P 映射：平均恢复尝试 1.5",
       m["avg_recovery_attempts"] == 1.5 and m["max_recovery_attempts"] == 2, m)
    ok("A2P 映射：卡死 0", m["stalled"] == 0 and m["stalled_rate"] == 0.0)
    ok("A2P 失败原因保留", rep.cases[1]["failure_reason"] == "状态丢失", rep.cases[1])
    # 缺少证据不猜分：无中断样本 → 恢复率 None；无状态检查 → 保持率 None
    r4 = a2p.build_state_report("r4", status="completed", passed=True, steps=2,
                                interrupted=False, state_checks=[])
    m2 = evaluate_horizon([r4]).metrics
    ok("无中断/无状态检查不猜分",
       m2["interrupt_recovery_rate"] is None and m2["state_retention_rate"] is None, m2)
    # 从 events 推导恢复尝试次数
    ev_report = a2p.build_state_report(
        "r5", status="recovered", passed=True, steps=5, interrupted=True,
        recovered=True, recovery_attempts=None, state_checks=[],
        events=[{"seq": 1, "type": "recovery.attempt"},
                {"seq": 2, "type": "recovery.attempt"},
                {"seq": 3, "type": "run.resumed"}])
    case = a2p.to_horizon_case(ev_report)
    ok("恢复尝试次数可从 events 推导", case["recovery_attempts"] == 3, case)
    # status=stalled 映射为卡死
    st = a2p.build_state_report("r6", status="stalled", passed=False, steps=8,
                                step_budget_exceeded=False, state_checks=[])
    ok("status=stalled → 卡死", a2p.to_horizon_case(st)["step_budget_exceeded"] is True)


def test_recorder():
    rec = a2p.A2PRecorder("rec-1", case_id="R1", agent={"name": "demo-agent"},
                          step_budget=3).start()
    rec.step().step().step().step()  # 4 步 >= 预算 3 → 预算耗尽
    rec.interrupt("process_restart", at_step=4)
    n1 = rec.recovery_attempt(ok=False)
    n2 = rec.recovery_attempt(ok=True)
    rec.resume()
    rec.state_check("上下文", True, observed="A-1002", expected="A-1002")
    rep = rec.finish(passed=True)
    v = a2p.validate_state_report(rep)
    ok("A2PRecorder 产出报告合规", v["ok"], v)
    ok("A2PRecorder 自动累计步数与预算",
       rep["lifecycle"]["steps"] == 4 and rep["lifecycle"]["step_budget_exceeded"] is True)
    ok("A2PRecorder 中断/恢复/尝试次数",
       rep["lifecycle"]["interrupted"] is True and rep["lifecycle"]["recovered"] is True
       and rep["lifecycle"]["recovery_attempts"] == 2 and n1 == 1 and n2 == 2)
    ok("A2PRecorder 事件序号连续递增",
       [e["seq"] for e in rep["events"]] == list(range(1, len(rep["events"]) + 1))
       and rep["events"][0]["type"] == "run.started"
       and rep["events"][-1]["type"] in ("run.completed", "run.stalled", "run.failed"))
    ok("A2PRecorder 预算耗尽默认推断 stalled",
       rep["status"] == "stalled"
       and a2p.to_horizon_case(rep)["step_budget_exceeded"] is True)
    ok("A2PRecorder 状态检查带观测/预期",
       rep["state_checks"][0]["observed"] == "A-1002"
       and rep["state_checks"][0]["expected"] == "A-1002")
    rep2 = a2p.A2PRecorder("rec-2", step_budget=10).start()
    rep2.step(); rep2.state_check("目标", True)
    out2 = rep2.finish(passed=True)
    ok("A2PRecorder 无中断完成默认 completed",
       out2["status"] == "completed" and out2["outcome"]["passed"] is True
       and a2p.validate_state_report(out2)["ok"])


def test_formats_and_cli():
    r1 = a2p.build_state_report("run-a", case_id="A", status="recovered", passed=True, steps=12,
                                interrupted=True, recovered=True, recovery_attempts=2,
                                state_checks=[{"name": "目标", "passed": True},
                                              {"name": "上下文", "passed": True}])
    r2 = a2p.build_state_report("run-b", case_id="B", status="completed", passed=True, steps=8,
                                interrupted=False, state_checks=[{"name": "目标", "passed": True}])
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        single = td / "single.a2p.json"
        single.write_text(json.dumps(r1, ensure_ascii=False), encoding="utf-8")
        ok("单条 JSON 自动识别",
           len(a2p.load_reports(single)) == 1
           and evaluate_horizon(str(single)).metrics["total"] == 1)
        # 容器：protocol 放在外层，子报告省略 protocol
        inner = json.loads(json.dumps(r1))
        inner.pop("protocol")
        container = td / "container.a2p.json"
        container.write_text(json.dumps({"protocol": "a2p/1", "reports": [inner]},
                                        ensure_ascii=False), encoding="utf-8")
        loaded = a2p.load_reports(container)
        ok("容器外层 protocol 补齐子报告",
           loaded[0]["protocol"] == "a2p/1"
           and evaluate_horizon(str(container)).metrics["total"] == 1)
        # JSONL
        jsonl = td / "runs.a2p.jsonl"
        jsonl.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in (r1, r2)) + "\n",
                         encoding="utf-8")
        ok("JSONL 自动识别 2 条", len(a2p.load_reports(jsonl)) == 2)
        rep = evaluate_horizon(str(jsonl))
        ok("horizon 直接评估 A2P JSONL",
           rep.metrics["total"] == 2 and rep.metrics["passed"] == 2
           and rep.metrics["interrupt_recovery_rate"] == 1.0
           and abs(rep.metrics["state_retention_rate"] - 1.0) < 1e-9
           and rep.metrics["avg_recovery_attempts"] == 2.0)
        # 非 A2P 旧输入仍可工作
        legacy = td / "legacy.json"
        legacy.write_text(json.dumps({"cases": [{"id": "old", "passed": True}]}), encoding="utf-8")
        ok("旧 horizon 输入不回归",
           evaluate_horizon(str(legacy)).metrics["total"] == 1
           and a2p.try_cases_from_text(legacy.read_text(encoding="utf-8")) is None)

        # CLI: spec / schema / demo / validate / horizon
        p = _run(["a2p", "spec"])
        ok("CLI a2p spec", p.returncode == 0 and "a2p/1" in p.stdout, p.stderr)
        p = _run(["a2p", "schema"])
        ok("CLI a2p schema 可解析", p.returncode == 0
           and json.loads(p.stdout)["properties"]["protocol"]["const"] == "a2p/1")
        demo_path = td / "demo.a2p.json"
        p = _run(["a2p", "demo", "--out", str(demo_path)])
        ok("CLI a2p demo 落盘", p.returncode == 0 and a2p.validate_state_report(
            json.loads(demo_path.read_text(encoding="utf-8")))["ok"])
        p = _run(["a2p", "validate", "--input", str(jsonl), "--json", str(td / "v.json")])
        ok("CLI a2p validate 通过", p.returncode == 0
           and "合规：2" in p.stdout and (td / "v.json").is_file(), p.stdout + p.stderr)
        hz_json = td / "hz.json"
        p = _run(["horizon", "--input", str(jsonl), "--gate", "--json", str(hz_json)])
        ok("CLI horizon 吃 A2P JSONL 并过门禁", p.returncode == 0 and hz_json.is_file(),
           p.stdout + p.stderr)
        h = json.loads(hz_json.read_text(encoding="utf-8"))
        ok("CLI horizon 输出指标正确",
           h["summary"]["eligible"] is True and h["metrics"]["total"] == 2
           and h["metrics"]["interrupt_recovery_rate"] == 1.0, h["summary"])

        # 非法 A2P：validate 退出 1；horizon 明确报错退出 2（不静默当旧格式）
        bad = json.loads(json.dumps(r1))
        bad["protocol"] = "a2p/1"
        bad["lifecycle"]["steps"] = "十步"
        bad_path = td / "bad.a2p.json"
        bad_path.write_text(json.dumps({"reports": [bad]}, ensure_ascii=False), encoding="utf-8")
        p = _run(["a2p", "validate", "--input", str(bad_path)])
        ok("CLI validate 非法报告退出 1", p.returncode == 1 and "[错误]" in p.stdout,
           p.stdout + p.stderr)
        p = _run(["horizon", "--input", str(bad_path)])
        ok("CLI horizon 明确拒收非法 A2P", p.returncode == 2 and "A2P 状态报告不合规" in p.stdout,
           p.stdout + p.stderr)
        try:
            a2p.try_cases_from_obj({"reports": [bad]})
            raised = False
        except ValueError as exc:
            raised = "A2P 状态报告不合规" in str(exc)
        ok("对象路径也拒收非法 A2P", raised)
        p = _run(["a2p", "validate", "--input", str(td / "missing.json")])
        ok("CLI validate 缺文件退出 2", p.returncode == 2)


def main():
    test_schema_and_docs()
    test_build_and_validate()
    test_mapping()
    test_recorder()
    test_formats_and_cli()
    print("smoke_v52: PASS (%d 项：A2P 规范/Schema、构造与校验、horizon 映射、JSON/JSONL/CLI 全链路)" % PASS)


if __name__ == "__main__":
    main()