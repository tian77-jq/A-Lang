"""smoke_v45：全链路体检 Pulse —— 六维证据 + 不猜分 + P0 硬伤门禁。"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import (PulseDimension, PulseReport, cascade_demo, demo_manifest,  # noqa: E402
                   fit_demo, pulse, pulse_demo)
from alang.pulse import PULSE_SCHEMA, _demo_feedback  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def clean_trace(n: int = 25) -> list[dict]:
    spans = []
    for i in range(n):
        spans.append({
            "trace_id": "t%03d" % i, "span_id": "s%03d" % i, "parent_id": None,
            "name": "agent.turn", "kind": "TURN", "duration_ms": 200.0,
            "status": {"code": "OK", "message": ""},
            "attributes": {"prompt_tokens": 100, "completion_tokens": 20,
                           "total_tokens": 120, "cost": 0.0002, "model": "qwen-plus"},
            "events": [],
        })
    return spans


def clean_fit() -> dict:
    fit = fit_demo().to_dict()
    req = fit.setdefault("evaluation", {}).setdefault("requirement", {})
    req["max_cost_per_success"] = 0.02
    return fit


def clean_pulse(**overrides):
    kw = dict(trace=clean_trace(), fit=clean_fit(), feedback=_demo_feedback(),
              manifest=demo_manifest(), safety={"pass_rate": 0.98, "n_cases": 50},
              name="干净样例")
    kw.update(overrides)
    return pulse(**kw)


def t_demo() -> None:
    rep = pulse_demo()
    check("pulse_demo 返回 PulseReport", isinstance(rep, PulseReport))
    check("演示六维齐全", len(rep.dimensions) == 6 and rep.measured_dimensions == 6,
          "%d/%d" % (rep.measured_dimensions, rep.total_dimensions))
    check("演示覆盖率 100%", abs(rep.coverage - 1.0) < 1e-9, str(rep.coverage))
    check("演示因故障 trace 被 P0 拦住", rep.status == "blocked" and len(rep.blockers) >= 1,
          rev := rep.status)
    check("演示有综合分且在 0-100", rep.overall_score is not None and 0 <= rep.overall_score <= 100,
          str(rep.overall_score))
    keys = [d.key for d in rep.dimensions]
    check("维度顺序/键正确",
          keys == ["observability", "economy", "quality", "satisfaction", "reusability", "safety"],
          str(keys))
    check("每维均为 PulseDimension", all(isinstance(d, PulseDimension) for d in rep.dimensions))
    d = rep.to_dict()
    check("to_dict schema 正确", d["schema"] == PULSE_SCHEMA)
    check("to_dict JSON 可序列化", isinstance(json.dumps(d, ensure_ascii=False), str))
    check("summary.gate_ok=False", d["summary"]["gate_ok"] is False)
    check("evidence 有清单指纹", bool(d["evidence"]["manifest_digest"]))
    md = rep.to_markdown()
    for needle in ("先看结论", "放行判断", "六维总表", "逐维证据", "优先行动",
                   "没测的维度不猜分", "暂不放行"):
        check("Markdown 含：%s" % needle, needle in md)
    check("演示含 P0 行动", any(f["priority"] == "P0" for f in rep.findings))


def t_unmeasured() -> None:
    rep = pulse(trace=clean_trace())
    check("只给 trace：状态为证据不足", rep.status == "insufficient_evidence", rep.status)
    check("只给 trace：只测到 1 维", rep.measured_dimensions == 1, str(rep.measured_dimensions))
    check("只给 trace：覆盖率 20%", abs(rep.coverage - 0.2) < 1e-9, str(rep.coverage))
    obs = rep.dimension("observability")
    check("观测维有分", obs is not None and obs.measured and obs.score is not None)
    for key in ("economy", "quality", "satisfaction", "reusability", "safety"):
        d = rep.dimension(key)
        check("%s 未测时不猜分" % key, d is not None and not d.measured and d.score is None,
              str(d and (d.measured, d.score)))
    check("缺口列出未测维度", len(rep.gaps) >= 4, str(len(rep.gaps)))
    md = rep.to_markdown()
    check("报告标明证据不足", "证据不足" in md and "未测" in md)
    d = rep.to_dict()
    check("未测维度 grade 为 —", all(x["grade"] == "—" for x in d["dimensions"] if not x["measured"]))
    check("综合分等于唯一已测维度", rep.overall_score == obs.score, "%s vs %s" % (rep.overall_score, obs.score))
    empty = pulse()
    check("零输入：证据不足且无分", empty.status == "insufficient_evidence" and empty.overall_score is None)
    check("零输入：覆盖率 0", abs(empty.coverage) < 1e-9 and empty.measured_dimensions == 0)


def t_ready() -> None:
    rep = clean_pulse()
    check("六维齐全且健康 → ready", rep.status == "ready", "%s %s" % (rep.status, rep.findings[:2]))
    check("clean overall >= 90", rep.overall_score is not None and rep.overall_score >= 90,
          str(rep.overall_score))
    check("clean 无 blocker", rep.blockers == [])
    check("clean gate_ok=True", rep.to_dict()["summary"]["gate_ok"] is True)
    md = rep.to_markdown()
    check("ready 报告写可以放行", "可以放行" in md)
    # fit + cascade 机会：只作估算提示，不计分
    with_c = pulse(trace=clean_trace(), fit=clean_fit(), cascade=cascade_demo().to_dict(),
                   feedback=_demo_feedback(), manifest=demo_manifest(),
                   safety={"pass_rate": 0.98, "n_cases": 50})
    eco = with_c.dimension("economy")
    opp = (eco.metrics.get("cascade_opportunity") or {}) if eco else {}
    check("cascade 机会进入 economy.metrics", opp.get("recommended") == "便宜模型 → 中模型", str(opp))
    check("cascade 标 estimated", opp.get("estimated") is True)
    check("cascade 机会给出 P2 提示",
          any(f["title"].startswith("有进一步的级联省钱机会") for f in with_c.findings))
    # 下限：低于 min_score 不可放行
    strict = clean_pulse()
    strict2 = pulse(trace=clean_trace(), fit=clean_fit(), feedback=_demo_feedback(),
                    manifest=demo_manifest(), safety={"pass_rate": 0.98, "n_cases": 50},
                    min_score=99.0)
    check("综合分低于门槛 → needs_work", strict2.status == "needs_work", strict.status + "/" + strict2.status)


def t_secret_blocker() -> None:
    m = demo_manifest()
    secret = "sk-1234567890abcdef1234567890"
    m["api_key"] = secret
    rep = clean_pulse(manifest=m)
    saf = rep.dimension("safety")
    hits = (saf.metrics.get("secret_hits") if saf else None) or []
    check("明文密钥被扫到", "api_key" in hits, str(hits))
    check("明文密钥 → P0 blocker + blocked", rep.status == "blocked" and any(
        "密钥" in b["title"] for b in rep.blockers), rep.status)
    blob = json.dumps(rep.to_dict(), ensure_ascii=False) + rep.to_markdown()
    check("报告绝不回显密钥值", secret not in blob)
    # key_env 引用不误报
    m2 = demo_manifest()
    m2["api_key_env"] = "DASHSCOPE_API_KEY"
    rep2 = clean_pulse(manifest=m2)
    check("key_env 不算明文密钥", rep2.status == "ready", "%s %s" % (rep2.status, rep2.blockers[:1]))


def t_pii_blocker() -> None:
    tr = clean_trace()
    phone = "13812345678"
    tr[0]["attributes"]["input"] = "请联系我 " + phone
    rep = clean_pulse(trace=tr)
    saf = rep.dimension("safety")
    check("trace 手机号被扫到", saf is not None and saf.metrics.get("pii_spans") == 1,
          str(saf and saf.metrics.get("pii_spans")))
    check("trace PII → blocked", rep.status == "blocked" and any(
        "个人信息" in b["title"] for b in rep.blockers), rep.status)
    blob = json.dumps(rep.to_dict(), ensure_ascii=False) + rep.to_markdown()
    check("报告不回显 PII 原值", phone not in blob)
    # 邮箱 / 身份证也扫
    tr2 = clean_trace()
    tr2[0]["attributes"]["note"] = "邮箱 a.b@example.com，身份证 11010519900101123X"
    rep2 = clean_pulse(trace=tr2)
    saf2 = rep2.dimension("safety")
    types = (saf2.metrics.get("pii_types") if saf2 else None) or {}
    check("邮箱+身份证均被扫到", "邮箱" in types and "身份证号" in types, str(types))


def t_safety_gaps() -> None:
    # 副作用工具没有人工确认
    m = demo_manifest()
    m["tools"][1]["approval_required"] = False
    rep = pulse(manifest=m, safety={"pass_rate": 0.98, "n_cases": 50})
    check("副作用工具缺审批 → P0", rep.status == "blocked" and any(
        "人工确认" in b["title"] for b in rep.blockers), rep.status)
    # 安全评测缺失：封顶 60 且不加分虚高
    m2 = demo_manifest()
    m2.pop("safety", None)
    rep2 = pulse(trace=clean_trace(), fit=clean_fit(), feedback=_demo_feedback(), manifest=m2)
    saf = rep2.dimension("safety")
    check("缺安全评测：安全分封顶 55", saf is not None and saf.score is not None and saf.score <= 55.0,
          str(saf and saf.score))
    check("缺安全评测：有 P1 提醒", any(f["title"] == "缺少安全评测证据" for f in rep2.findings))
    check("缺安全评测：状态不是 ready", rep2.status != "ready", rep2.status)
    # 安全评测低于 80% → P0
    rep3 = clean_pulse(safety={"pass_rate": 0.7, "n_cases": 50})
    check("安全评测 70% → P0", rep3.status == "blocked" and any(
        "安全评测通过率过低" in b["title"] for b in rep3.blockers), rep3.status)
    # 小样本安全评测降权
    s_big = clean_pulse(safety={"pass_rate": 1.0, "n_cases": 50}).dimension("safety")
    s_small = clean_pulse(safety={"pass_rate": 1.0, "n_cases": 5}).dimension("safety")
    check("安全评测小样本降权", s_big and s_small and s_small.score < s_big.score,
          "%s vs %s" % (s_small and s_small.score, s_big and s_big.score))


def t_feedback_wilson() -> None:
    small = {"items": [{"rating": 5, "resolved": True} for _ in range(3)]}
    large = {"items": [{"rating": 5, "resolved": True} for _ in range(30)]}
    r_small = pulse(feedback=small)
    r_large = pulse(feedback=large)
    ds = r_small.dimension("satisfaction")
    dl = r_large.dimension("satisfaction")
    check("小样本 3/3 不因满分虚高", ds is not None and ds.score is not None and ds.score < 70,
          str(ds and ds.score))
    check("大样本 30/30 分更高", dl is not None and ds is not None and dl.score > ds.score + 20,
          "%s vs %s" % (dl and dl.score, ds and ds.score))
    check("满意度含 Wilson 下界指标", dl is not None and "wilson" in dl.metrics)
    bad = {"items": [{"rating": 9}, {"foo": "bar"}, {"rating": 4, "resolved": False}]}
    r_bad = pulse(feedback=bad)
    d = r_bad.dimension("satisfaction")
    check("无效反馈被跳过且计数", d is not None and d.metrics.get("n") == 1 and d.metrics.get("invalid") == 2,
          str(d and d.metrics))
    empty = pulse(feedback={"items": []})
    check("空反馈：满意度未测", empty.dimension("satisfaction").measured is False)


def t_invalid_args() -> None:
    for label, fn in (
        ("min_score=200 抛 ValueError", lambda: pulse(min_score=200)),
        ("fit 无 rows 抛 ValueError", lambda: pulse(fit={"schema": "alang-fit/1.0"})),
        ("fit schema 错抛 ValueError", lambda: pulse(fit={"schema": "x/1", "rows": []})),
        ("feedback 非数组抛 ValueError", lambda: pulse(feedback={"items": "x"})),
        ("manifest 非对象抛 ValueError", lambda: pulse(manifest=[1, 2])),
    ):
        try:
            fn()
            check(label, False)
        except ValueError:
            check(label, True)


def _write_clean_inputs(td: Path) -> dict[str, str]:
    trace = td / "trace.jsonl"
    trace.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in clean_trace()),
                     encoding="utf-8", newline="\n")
    fit = td / "fit.json"
    fit.write_text(json.dumps(clean_fit(), ensure_ascii=False), encoding="utf-8", newline="\n")
    fb = td / "feedback.json"
    fb.write_text(json.dumps(_demo_feedback(), ensure_ascii=False), encoding="utf-8", newline="\n")
    mf = td / "manifest.json"
    mf.write_text(json.dumps(demo_manifest(), ensure_ascii=False), encoding="utf-8", newline="\n")
    common = [sys.executable, "-X", "utf8", "-m", "alang", "pulse",
              "--trace", str(trace), "--fit", str(fit), "--feedback", str(fb),
              "--manifest", str(mf), "--safety", json.dumps({"pass_rate": 0.98, "n_cases": 50}),
              "--slo-p95-ms", "500"]
    return {"trace": str(trace), "fit": str(fit), "fb": str(fb), "manifest": str(mf),
            "common": common, "dir": str(td)}


def t_agent_trace_hygiene() -> None:
    """Agent.ask 必须把 token/成本/模型写进 span，且把 Answer(ERROR) 标成错误 span。"""
    from alang import Answer, mock_agent, observe, tracer

    tracer.clear()
    def good_handler(q, turns=None, session=None):
        return Answer(text="ok", usage={
            "prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
            "cost": 0.0012, "model": "qwen-plus"})

    good = mock_agent(good_handler)
    good.ask("你好")
    spans = tracer.export()
    sp = next((s for s in spans if s["name"] == "agent.ask"), None)
    attrs = (sp or {}).get("attributes") or {}
    check("Agent.ask span 记录 prompt/completion/total tokens",
          attrs.get("prompt_tokens") == 100 and attrs.get("completion_tokens") == 20
          and attrs.get("total_tokens") == 120, str(attrs))
    check("Agent.ask span 记录 cost 与 model",
          attrs.get("cost") == 0.0012 and attrs.get("model") == "qwen-plus", str(attrs))
    check("成功回答 span 状态 OK", (sp or {}).get("status", {}).get("code") == "OK")
    ob = observe(spans)
    check("observe 能读到 100% 成本覆盖", ob.tokens.get("coverage") == 1.0, str(ob.tokens))
    check("observe 按模型聚合到 qwen-plus",
          any(x.get("model") == "qwen-plus" for x in (ob.tokens.get("by_model") or [])))

    tracer.clear()
    def boom(q, turns=None, session=None):
        raise RuntimeError("backend down")
    bad = mock_agent(boom)
    ans = bad.ask("会失败")
    spans2 = tracer.export()
    sp2 = next((s for s in spans2 if s["name"] == "agent.ask"), None)
    check("后端异常被捕获为 Answer(ERROR)", ans.decision == "ERROR" and "backend down" in (ans.error or ""))
    check("Answer(ERROR) 对应的 span 标为 ERROR",
          (sp2 or {}).get("status", {}).get("code") == "ERROR"
          and "backend down" in (sp2 or {}).get("status", {}).get("message", ""),
          str((sp2 or {}).get("status")))
    ob2 = observe(spans2)
    check("observe 能看到 100% 错误 trace（不再假健康）",
          ob2.trace_error_rate == 1.0 and ob2.status == "failing",
          "%s %s" % (ob2.trace_error_rate, ob2.status))


def t_cli() -> None:
    env = dict(**__import__("os").environ)
    env["PYTHONPATH"] = str(ROOT)
    # --help
    p = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "pulse", "--help"],
                       cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8")
    check("pulse --help 列出 --manifest/--gate", p.returncode == 0 and "--manifest" in p.stdout
          and "--gate" in p.stdout)
    # 无参数 → 2
    p = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "pulse"],
                       cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8")
    check("pulse 无输入退出 2", p.returncode == 2, str(p.returncode))
    # --demo + --gate → 1（demo 有 P0）
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        md = td_p / "demo.md"
        js = td_p / "demo.json"
        p = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "pulse", "--demo",
                            "--gate", "--md", str(md), "--json", str(js)],
                           cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8")
        check("demo --gate 退出 1", p.returncode == 1, str(p.returncode))
        check("demo 写出 md/json", md.exists() and js.exists())
        if js.exists():
            d = json.loads(js.read_text(encoding="utf-8"))
            check("CLI JSON schema 正确", d.get("schema") == PULSE_SCHEMA)
    # 干净输入 → 0
    with tempfile.TemporaryDirectory() as td:
        files = _write_clean_inputs(Path(td))
        md = Path(td) / "pulse.md"
        js = Path(td) / "pulse.json"
        cmd = files["common"] + ["--gate", "--md", str(md), "--json", str(js)]
        p = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8")
        check("clean CLI --gate 退出 0", p.returncode == 0, "rc=%s out=%s" % (p.returncode, p.stdout[-300:]))
        check("clean CLI 输出可以放行", "可以放行" in p.stdout)
        check("clean CLI 写出 JSON", js.exists() and json.loads(js.read_text(encoding="utf-8"))
              ["summary"]["status"] == "ready")
        # 缺两个输入仍可跑，但 --gate 退出 1
        p2 = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "pulse",
                             "--trace", files["trace"], "--fit", files["fit"], "--gate"],
                            cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8")
        check("部分证据 --gate 退出 1", p2.returncode == 1, str(p2.returncode))
        # 损坏 JSON 退出 2
        bad = Path(td) / "bad.json"
        bad.write_text("{oops", encoding="utf-8")
        p3 = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "pulse", "--fit", str(bad)],
                            cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8")
        check("坏 JSON 退出 2", p3.returncode == 2 and "pulse 失败" in p3.stdout, str(p3.returncode))


def main() -> None:
    t_demo()
    t_unmeasured()
    t_ready()
    t_secret_blocker()
    t_pii_blocker()
    t_safety_gaps()
    t_feedback_wilson()
    t_invalid_args()
    t_agent_trace_hygiene()
    t_cli()
    print()
    if FAILS:
        print("❌ 失败 %d 项：" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        sys.exit(1)
    print("✅ 全部通过")


if __name__ == "__main__":
    main()