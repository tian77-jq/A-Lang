"""够用线（Model Fit）回归：中上等模型的过线、成功成本与 pass^k。

锁定六件事：

1. 指标口径：单次通过率、全次通过率 pass^k、抖动率、错误率、P95、单次成功成本。
2. 推荐逻辑：先过硬门槛，再在过线配置里选「成功成本最低」，不是单价最低、不是最强模型。
3. 成本诚实：缺少 cost 不算 0，不能参与成本门禁；完整成本才可推荐省钱。
4. 断言门禁：没有明确断言 / 断言太弱时拒绝当质量通过线；未知断言名报错。
5. 路由预览：仅当两边成本完整时估算「便宜先走、失败升级」上限；无成本不硬算。
6. CLI / 导出 / 踩坑库：fit --demo、--json、--md、--gate、合成演示口径、4 条新 lesson。

跑法：python tests/smoke_v43.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import Answer, api_agent, mock_agent  # noqa: E402
from alang.fit import (FIT_SCHEMA, FitRequirement, fit_demo, fit_models)  # noqa: E402
from alang.lessons import LESSONS, get_lesson  # noqa: E402
from alang.suite import Case, Suite  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def _agent(name: str, pass_fn, cost: float | None, latency: float = 100.0):
    calls: dict[int, int] = {}

    def handler(q, turns=None, session=None):
        i = int(q.replace("Q", ""))
        n = calls.get(i, 0)
        calls[i] = n + 1
        ok = bool(pass_fn(i, n))
        usage = {"input_tokens": 10, "output_tokens": 2}
        if cost is not None:
            usage["cost"] = cost
        return Answer(text="OK" if ok else "BAD", decision="ANSWER", latency_ms=latency, usage=usage)

    return mock_agent(handler, name=name)


def _cases(n: int = 4):
    return [("Q%d" % i, {"contains": "OK"}) for i in range(n)]


def t_core_and_fit() -> None:
    # 4 题 × 3 次：cheap 前 3 题全过，第 4 题只过第 1 次 → 10/12，3 题全过，1 题抖动
    cheap = _agent("小模型+技能", lambda i, n: i < 3 or n == 0, 0.002)
    mid = _agent("中模型", lambda i, n: True, 0.01, latency=250)
    big = _agent("旗舰", lambda i, n: True, 0.06, latency=800)
    req = FitRequirement(min_pass_rate=0.80, min_pass_all_rate=0.70,
                         max_error_rate=0.05, max_cost_per_success=0.02)
    rep = fit_models({"小模型+技能": cheap, "中模型": mid, "旗舰": big},
                     questions=_cases(), repeat=3, requirement=req,
                     volume=1000, baseline="旗舰")
    rows = {r.name: r for r in rep.rows}
    c, m, b = rows["小模型+技能"], rows["中模型"], rows["旗舰"]
    check("cheap 单次通过率 10/12", c.pass_rate == round(10 / 12, 4), str(c.pass_rate))
    check("cheap 全次通过率 pass^3 = 3/4", c.pass_all_rate == 0.75, str(c.pass_all_rate))
    check("cheap 抖动率 1/4", c.flaky_rate == 0.25, str(c.flaky_rate))
    check("cheap 总成本 = 12 × 0.002", abs(c.total_cost - 0.024) < 1e-9, str(c.total_cost))
    check("cheap 单次成功成本 = 总成本 / 通过次数", abs(c.cost_per_success - 0.0024) < 1e-9,
          str(c.cost_per_success))
    check("成本完整标记正确", c.cost_complete and m.cost_complete and b.cost_complete)
    check("低成本配置与中模型过线", c.eligible and m.eligible)
    check("旗舰因成功成本超线被拒", (not b.eligible) and any("单次成功成本" in x for x in b.unmet))
    check("推荐过线配置里成功成本最低者", rep.recommended == "小模型+技能", str(rep.recommended))
    check("参考配置可显式指定", rep.reference == "旗舰")
    check("判定依据是成功成本", rep.decision_basis == "lowest_cost_per_success")
    check("相对旗舰省 96% 成本", abs((rep.savings_pct or 0) - 0.96) < 1e-9, str(rep.savings_pct))
    check("通过率差为 -16.67pp", abs((rep.quality_delta_pp or 0) + 16.67) < 0.02,
          str(rep.quality_delta_pp))
    check("月成本 1000 次：cheap=2 / 旗舰=60",
          abs(c.projected_monthly_cost(1000) - 2.0) < 1e-9
          and abs(b.projected_monthly_cost(1000) - 60.0) < 1e-9)
    check("月节省 = 58", abs((rep.monthly_savings or 0) - 58.0) < 1e-6, str(rep.monthly_savings))
    rp = rep.routing_preview or {}
    check("路由预览生成且通过率升到 100%", rp.get("pass_rate") == 1.0 and rp.get("pass_all_rate") == 1.0,
          str(rp))
    check("路由预览成本 = (0.024 + 2×0.06)/12 = 0.012",
          abs((rp.get("cost_per_success") or 0) - 0.012) < 1e-9, str(rp.get("cost_per_success")))
    check("路由预览相对旗舰省 80%", abs((rp.get("savings_pct_vs_reference") or 0) - 0.8) < 1e-9,
          str(rp.get("savings_pct_vs_reference")))
    md = rep.to_markdown()
    for phrase in ("结论：推荐", "全次通过率(pass^k)", "单次成功成本", "升级路由预览", "P1", "不是通用模型榜单"):
        check("Markdown 含：%s" % phrase, phrase in md)
    check("结论含月成本与月节省", "月成本 ¥2.00" in md and "较参考省 ¥58.00" in md)
    check("抖动被列为 P1 建议", any("抖动率" in a["text"] for a in rep.advice))
    check("Markdown 表含 95%CI", "通过率 [95%CI]" in md)
    cheap_row = next(x for x in rep.rows if x.name == "小模型+技能")
    ci = cheap_row.pass_rate_ci
    check("FitRow 带 Wilson 区间", ci["low"] < cheap_row.pass_rate <= ci["high"])
    check("Markdown 含失败题定位", "失败题定位" in md and "Q4" in md)
    check("失败题记录含抖动标记", bool(cheap_row.failed_cases)
          and cheap_row.failed_cases[0]["id"] == "Q4"
          and cheap_row.failed_cases[0]["flaky"] is True
          and cheap_row.failed_cases[0]["passed_attempts"] == 1)
    check("样本量提醒进入 warnings", any("样本量提醒" in w for w in rep.warnings))
    d = rep.to_dict()
    check("to_dict schema 正确", d.get("schema") == FIT_SCHEMA)
    check("to_dict JSON 可序列化", isinstance(json.dumps(d, ensure_ascii=False), str))
    check("to_dict 保留门槛与断言档位",
          d["evaluation"]["requirement"]["min_pass_rate"] == 0.8
          and d["evaluation"]["assertion_tier"] == "medium")
    check("medium 断言不冒充强质量结论", rep.quality_claimed is False)


def t_gates_and_errors() -> None:
    try:
        FitRequirement(min_pass_rate=1.2)
        ok = False
    except ValueError:
        ok = True
    check("非法通过率门槛抛 ValueError", ok)
    try:
        FitRequirement(max_error_rate=-0.1)
        ok = False
    except ValueError:
        ok = True
    check("非法错误率门槛抛 ValueError", ok)

    a = _agent("A", lambda i, n: True, 0.01)
    try:
        fit_models({"A": a}, questions=["Q0"], repeat=1,
                   requirement=FitRequirement(min_pass_rate=0.5), volume=None,
                   expect={"no_error": True})
        ok = False
    except ValueError as exc:
        ok = "断言档位" in str(exc)
    check("弱断言（no_error）低于 medium 门禁时拒绝", ok)

    try:
        fit_models({"A": a}, questions=[("Q0", {"not_a_real_check": 1})], repeat=1,
                   requirement=FitRequirement(min_pass_rate=0.1))
        ok = False
    except ValueError as exc:
        ok = "未知断言" in str(exc)
    check("未知断言名直接报错", ok)

    try:
        fit_models({"A": a}, questions=_cases(), repeat=1,
                   requirement=FitRequirement(min_pass_rate=0.5, max_monthly_cost=10))
        ok = False
    except ValueError as exc:
        ok = "volume" in str(exc)
    check("max_monthly_cost 缺 volume 报错", ok)

    mt = Suite(id="mt", cases=[Case(id="C1", input="Q0", turns=["Q0", "Q1"],
                                   expect={"contains": "OK"})])
    try:
        fit_models({"A": a}, suite=mt, repeat=1, requirement=FitRequirement(min_pass_rate=0.1))
        ok = False
    except ValueError as exc:
        ok = "多轮" in str(exc)
    check("多轮 Suite 被明确拒绝（而不是误按单轮算）", ok)

    fail = _agent("全错", lambda i, n: False, 0.01)
    rep = fit_models({"全错": fail}, questions=_cases(), repeat=2,
                     requirement=FitRequirement(min_pass_rate=0.9))
    check("无配置过线时 recommended=None", rep.recommended is None and rep.decision_basis == "no_fit")
    check("无配置过线给出 P0 建议", any(x["priority"] == "P0" for x in rep.advice))
    check("无配置过线不生成路由预览", rep.routing_preview is None)


def t_missing_cost() -> None:
    no_cost = _agent("无成本", lambda i, n: True, None)
    rep = fit_models({"无成本": no_cost}, questions=_cases(), repeat=1,
                     requirement=FitRequirement(min_pass_rate=0.5))
    row = rep.rows[0]
    check("缺 cost 时 total_cost=None, cost_complete=False", row.total_cost is None and not row.cost_complete)
    check("缺 cost 时成功成本不可算", row.cost_per_success is None)
    check("缺成本时只按质量推荐并警告",
          rep.recommended == "无成本" and rep.decision_basis == "quality_only_cost_missing"
          and any("成本数据" in w for w in rep.warnings))

    rep2 = fit_models({"无成本": no_cost}, questions=_cases(), repeat=1,
                      requirement=FitRequirement(min_pass_rate=0.5, max_cost_per_success=0.01))
    check("要求成本门槛但缺 cost → 不过线、无推荐",
          (not rep2.rows[0].eligible) and rep2.recommended is None)
    check("未过线原因说明成本不完整", any("成本数据不完整" in x for x in rep2.rows[0].unmet))


def t_api_agent_transport_and_cost() -> None:
    """本地假 OpenAI 端点：锁住 api_agent 的真实 HTTP 调用、延迟、成本与 JSON raw。"""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            self.server.seen.append({
                "path": self.path,
                "auth": self.headers.get("Authorization"),
                "body": body,
            })
            payload = json.dumps({
                "choices": [{"message": {"content": "{\"answer\": 2}"}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.seen = []
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    try:
        base = "http://127.0.0.1:%d/v1" % server.server_address[1]
        a = api_agent(base_url=base, api_key="test-key", model="deepseek-flash",
                      name="本地假端点", system="只输出 JSON", max_tokens=50, timeout=5)
        ans = a("1+1 等于几")
        check("api_agent 能真正走通 HTTP（旧实现 .request.Request 必报错）",
              ans.decision == "ANSWER" and ans.error is None and ans.text == '{"answer": 2}',
              repr(ans))
        check("api_agent 记录真实往返延迟", ans.latency_ms is not None and ans.latency_ms > 0,
              str(ans.latency_ms))
        check("api_agent 按 PRICING 自动计成本：1000×1 + 500×4 / 1e6 = 0.003",
              abs((ans.cost or -1) - 0.003) < 1e-9, str(ans.cost))
        check("api_agent 自动解析 JSON 对象到 raw 供 json_field 使用",
              ans.raw == {"answer": 2}
              and ans.verify(json_field={"path": "answer", "equals": 2})["passed"])
        seen = server.seen[0] if server.seen else {}
        body = seen.get("body", {})
        check("api_agent 请求路径 /v1/chat/completions 与 Bearer 头",
              seen.get("path") == "/v1/chat/completions" and seen.get("auth") == "Bearer test-key",
              repr(seen))
        check("api_agent 透传 system/max_tokens/model",
              body.get("max_tokens") == 50 and body.get("model") == "deepseek-flash"
              and [m.get("role") for m in body.get("messages", [])] == ["system", "user"])

        b = api_agent(base_url=base, api_key="k", model="unknown-model")
        ans2 = b("hi")
        check("api_agent 未知模型且未给 price 时不猜成本（cost=None）",
              ans2.decision == "ANSWER" and ans2.cost is None)
        c = api_agent(base_url=base, api_key="k", model="unknown-model", price=(2.0, 4.0))
        ans3 = c("hi")
        check("api_agent 显式 price 可按自定义价计成本",
              abs((ans3.cost or -1) - 0.004) < 1e-9, str(ans3.cost))
    finally:
        server.shutdown()
        server.server_close()


def t_demo_lessons_cli() -> None:
    rep = fit_demo()
    check("演示推荐小模型+技能包", rep.recommended == "小模型 + 技能包", str(rep.recommended))
    check("演示 pass^k=91.7%", abs(rep.rows[0].pass_all_rate - 0.9167) < 1e-4)
    check("演示相对旗舰省 >95%", (rep.savings_pct or 0) > 0.95, str(rep.savings_pct))
    check("演示路由预览存在且省钱 >90%",
          bool(rep.routing_preview) and (rep.routing_preview.get("savings_pct_vs_reference") or 0) > 0.9)

    for key in ("pass_at_1_illusion", "cheap_unit_price_not_cost_per_success",
                "skills_and_scaffold_missing", "router_without_validator"):
        try:
            les = get_lesson(key)
            ok = bool(les.fix and len(les.fix) >= 3 and les.verify and les.trap)
        except KeyError:
            ok = False
        check("lessons 含新案例：%s" % key, ok)
    check("lessons 总数 ≥ 19", len(LESSONS) >= 19, str(len(LESSONS)))

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        md = tdp / "fit.md"
        js = tdp / "fit.json"
        r = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "fit", "--demo",
                            "--md", str(md), "--json", str(js)],
                           cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        check("CLI fit --demo 退出 0", r.returncode == 0, r.stderr[-300:])
        check("CLI 输出含结论与表格", "够用线选型报告" in r.stdout and "单次成功成本" in r.stdout)
        check("CLI 写出 Markdown/JSON", md.is_file() and js.is_file())
        data = json.loads(js.read_text(encoding="utf-8")) if js.is_file() else {}
        check("CLI JSON recommended 正确", data.get("summary", {}).get("recommended") == "小模型 + 技能包")

        hp = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "fit", "--help"],
                            cwd=str(ROOT), capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
        check("fit --help 展示 --min-pass-all-rate", "--min-pass-all-rate" in hp.stdout)

        suite = tdp / "tiny.json"
        suite.write_text(json.dumps({
            "id": "tiny", "version": "1", "kind": "generic",
            "cases": [{"id": "C1", "input": "Q0", "expect": {"contains": "OK"}}],
        }, ensure_ascii=False), encoding="utf-8")
        gate = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "fit",
                               "--target", "mock", "--suite", str(suite), "--repeat", "1",
                               "--gate"], cwd=str(ROOT), capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        check("无配置过线 + --gate → 退出码 1", gate.returncode == 1,
              "rc=%s stderr=%s" % (gate.returncode, gate.stderr[-200:]))
        check("gate 报告给出 P0 建议", "**P0**" in gate.stdout)


def main() -> int:
    t_core_and_fit()
    t_gates_and_errors()
    t_missing_cost()
    t_api_agent_transport_and_cost()
    t_demo_lessons_cli()
    t_config_and_diagnostics()
    print("\n" + ("✅ 全部通过" if not FAILS else "❌ 失败 %d 项：%s" % (len(FAILS), FAILS)))
    return 0 if not FAILS else 1


def t_config_and_diagnostics() -> None:
    """多模型 --config：本地假端点验证批量配置、CI/失败题定位字段与明文密钥拒绝。"""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(n)
            out = json.dumps({"choices": [{"message": {"content": "{\"answer\": 2}"}}],
                              "usage": {"prompt_tokens": 100, "completion_tokens": 20}},
                             ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    old_key = os.environ.get("ALANG_TEST_FIT_KEY")
    os.environ["ALANG_TEST_FIT_KEY"] = "test-key"
    try:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            base = "http://127.0.0.1:%d/v1" % server.server_address[1]
            cfg = tdp / "models.json"
            cfg.write_text(json.dumps({
                "base_url": base, "key_env": "ALANG_TEST_FIT_KEY",
                "volume": 1000, "baseline": "贵配置",
                "targets": [
                    {"label": "贵配置", "model": "fake-a", "price": [10.0, 20.0], "max_tokens": 50},
                    {"label": "便宜配置", "model": "fake-b", "price": [1.0, 2.0], "max_tokens": 50},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            suite = tdp / "tiny.json"
            suite.write_text(json.dumps({
                "id": "tiny", "version": "1", "kind": "generic",
                "cases": [{"id": "C1", "input": "Q0", "tags": ["math"],
                           "expect": {"json_field": {"path": "answer", "equals": 2}}}],
            }, ensure_ascii=False), encoding="utf-8")
            out_json = tdp / "out.json"
            r = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "fit",
                                "--config", str(cfg), "--suite", str(suite), "--repeat", "2",
                                "--min-pass-all-rate", "0.9", "--max-cost-per-success", "1",
                                "--json", str(out_json), "--gate"],
                               cwd=str(ROOT), capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            check("fit --config 多模型跑通并退出 0", r.returncode == 0,
                  "rc=%s stderr=%s" % (r.returncode, r.stderr[-300:]))
            data = json.loads(out_json.read_text(encoding="utf-8")) if out_json.is_file() else {}
            check("fit --config 读出配置 baseline 并推荐便宜配置",
                  data.get("summary", {}).get("recommended") == "便宜配置")
            row = next((x for x in data.get("rows", []) if x.get("name") == "便宜配置"), {})
            check("fit JSON 行带 pass_rate_ci", isinstance(row.get("pass_rate_ci"), dict)
                  and row["pass_rate_ci"].get("low", 0) <= row["pass_rate_ci"].get("high", 1))
            check("fit JSON 行带 failed_cases（全过为空）", row.get("failed_cases") == [])
            check("fit Markdown 表头带 95%CI", "通过率 [95%CI]" in r.stdout)
            bad = tdp / "bad.json"
            bad.write_text(json.dumps({
                "base_url": base, "key_env": "ALANG_TEST_FIT_KEY",
                "targets": [{"label": "x", "model": "fake-a", "api_key": "secret"}],
            }, ensure_ascii=False), encoding="utf-8")
            rb = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "fit",
                                 "--config", str(bad), "--suite", str(suite), "--repeat", "1"],
                                cwd=str(ROOT), capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
            check("fit --config 拒绝明文 api_key", rb.returncode == 2 and "安全限制" in (rb.stdout + rb.stderr))
    finally:
        server.shutdown()
        server.server_close()
        if old_key is None:
            os.environ.pop("ALANG_TEST_FIT_KEY", None)
        else:
            os.environ["ALANG_TEST_FIT_KEY"] = old_key


if __name__ == "__main__":
    raise SystemExit(main())
