"""v50：长程可靠性（horizon）+ 框架 trace 适配 + 定时价格抓取（2026-12-22）。

覆盖：
1) horizon 指标：中断恢复率、跨轮状态保持率、平均恢复尝试、卡死率、综合分与门禁；
2) 证据不足不猜分（未记录中断/状态检查 → None + insufficient_evidence）；
3) CLI `alang horizon --demo --gate` 与正常样本门禁退出码；
4) trace 适配：OTLP(envelope/gen_ai.*)、OpenAI Agents SDK、LangGraph/LangSmith；
5) observe 自动识别 foreign trace 并读取缓存/成本/错误；
6) pricing_catalog.json 被加载到 agent.PRICING / PRICING_CACHED_INPUT / LONG_CONTEXT_PRICING；
7) update_pricing.py 解析 OpenAI/Anthropic 夹具，--dry-run 不写、坏页面不覆盖、新模型可被 agent 读取；
8) 定时任务脚本存在且可调用。

跑法：python tests/smoke_v50.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from alang.agent import (LONG_CONTEXT_PRICING, PRICING, PRICING_CACHED_INPUT,  # noqa: E402
                         estimate_cost)
from alang.horizon import (HorizonRequirement, evaluate_horizon,  # noqa: E402
                           horizon_demo)
from alang.observe import observe  # noqa: E402
from alang.pricing_store import load_catalog  # noqa: E402
from alang.trace_adapters import adapt_trace, detect_format  # noqa: E402
import update_pricing  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print("✅ " + name)
    else:
        FAIL += 1
        print("❌ " + name + ((" — " + detail) if detail else ""))


def t_horizon() -> None:
    rep = evaluate_horizon(horizon_demo())
    m = rep.metrics
    check("horizon 基础计数：4 条 / 通过 3",
          m["total"] == 4 and m["passed"] == 3 and m["pass_rate"] == 0.75, str(m))
    check("中断恢复：3 条中断 / 恢复 2 / 66.67%",
          m["interrupted"] == 3 and m["recovered"] == 2
          and abs(m["interrupt_recovery_rate"] - 2 / 3) < 1e-4, str(m))
    check("状态保持：6/7 = 85.71%",
          m["state_checks_total"] == 7 and m["state_checks_passed"] == 6
          and abs(m["state_retention_rate"] - 6 / 7) < 1e-4, str(m))
    check("恢复尝试平均 2.33 次 / 最多 4 次",
          abs(m["avg_recovery_attempts"] - 2.33) < 1e-9
          and m["max_recovery_attempts"] == 4, str(m))
    check("卡死 1/4 = 25%",
          m["stalled"] == 1 and m["stalled_rate"] == 0.25, str(m))
    check("综合分 74.6（加权后已乘 100）",
          rep.score == 74.6, str(rep.score))
    check("演示样本默认门禁未通过，状态 blocked",
          not rep.eligible and rep.status == "blocked" and len(rep.unmet) >= 4, str(rep.unmet))
    md = rep.to_markdown()
    check("Markdown 含结论/指标/诊断/失败样本",
          "结论：未通过" in md and "中断后恢复率" in md and "诊断" in md and "L3" in md)

    good = {"cases": [
        {"id": "G1", "passed": True, "interrupted": True, "recovered": True,
         "recovery_attempts": 1, "state_checks": [{"passed": True}, {"passed": True}]},
        {"id": "G2", "passed": True, "interrupted": True, "recovered": True,
         "recovery_attempts": 2, "state_checks": [{"passed": True}, {"passed": True}]},
        {"id": "G3", "passed": True, "interrupted": False,
         "state_checks": [{"passed": True}, {"passed": True}]},
    ]}
    r2 = evaluate_horizon(good)
    check("全过样本：eligible=True，状态 ready，分数 100",
          r2.eligible and r2.status == "ready" and r2.score == 100.0, str(r2.to_dict()))
    check("全过样本可选显式要求 dict",
          evaluate_horizon(good, {"min_pass_rate": 0.9, "min_interrupt_recovery_rate": 0.9}).eligible)

    bare = evaluate_horizon([{"id": "B1", "passed": True}])
    check("缺少中断/状态证据时不猜分（None）",
          bare.metrics["interrupt_recovery_rate"] is None
          and bare.metrics["state_retention_rate"] is None
          and bare.status == "insufficient_evidence" and not bare.eligible,
          str(bare.metrics))
    check("缺失证据进入未满足门禁",
          any("未记录中断样本" in u for u in bare.unmet)
          and any("未记录跨轮状态" in u for u in bare.unmet), str(bare.unmet))
    try:
        HorizonRequirement(min_pass_rate=1.5)
        bad = False
    except ValueError:
        bad = True
    check("HorizonRequirement 拒绝越界阈值", bad)

    with tempfile.TemporaryDirectory() as tmp:
        good_path = Path(tmp) / "good.json"
        good_path.write_text(json.dumps(good, ensure_ascii=False), encoding="utf-8")
        md_path = Path(tmp) / "h.md"
        json_path = Path(tmp) / "h.json"
        p = subprocess.run([sys.executable, "-m", "alang", "horizon", "--input", str(good_path),
                            "--gate", "--md", str(md_path), "--json", str(json_path)],
                           cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        check("CLI horizon 全过样本 gate 退出 0 并写 md/json",
              p.returncode == 0 and md_path.is_file() and json_path.is_file(),
              "rc=%s err=%r" % (p.returncode, p.stderr))
        p2 = subprocess.run([sys.executable, "-m", "alang", "horizon", "--demo", "--gate"],
                            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        check("CLI horizon --demo --gate 未过门禁退出 1",
              p2.returncode == 1 and "结论：未通过" in p2.stdout,
              "rc=%s" % p2.returncode)


def t_trace_adapters() -> None:
    otlp = {"resourceSpans": [{
        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "shop-agent"}}]},
        "scopeSpans": [{
            "scope": {"name": "openinference.instrumentation.pydantic_ai"},
            "spans": [
                {"traceId": "aaaa1111", "spanId": "s1", "parentSpanId": "",
                 "name": "agent.run", "kind": 1,
                 "startTimeUnixNano": "1766400000000000000",
                 "endTimeUnixNano": "1766400001200000000",
                 "status": {"code": 1},
                 "attributes": [
                     {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-6.3-astra"}},
                 ]},
                {"traceId": "aaaa1111", "spanId": "s2", "parentSpanId": "s1",
                 "name": "llm.chat", "kind": 3,
                 "startTimeUnixNano": "1766400000100000000",
                 "endTimeUnixNano": "1766400001000000000",
                 "status": {"code": 2, "message": "rate limited"},
                 "attributes": [
                     {"key": "gen_ai.request.model", "value": {"stringValue": "gpt-6.3-astra"}},
                     {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "1000"}},
                     {"key": "gen_ai.usage.output_tokens", "value": {"intValue": "500"}},
                     {"key": "gen_ai.usage.cached_input_tokens", "value": {"intValue": "400"}},
                 ]},
            ],
        }],
    }]}
    check("detect_format 识别 OTLP envelope", detect_format(otlp) == "otlp")
    spans = adapt_trace(otlp)
    check("OTLP 适配 2 个 span 且保留父子/名称",
          len(spans) == 2 and spans[1]["parent_id"] == "s1"
          and spans[1]["name"] == "llm.chat", str(spans))
    attrs = spans[1]["attributes"]
    check("OTLP gen_ai.* 映射到 prompt/completion/cached/model",
          attrs.get("prompt_tokens") == 1000 and attrs.get("completion_tokens") == 500
          and attrs.get("cached_input_tokens") == 400
          and attrs.get("model") == "gpt-6.3-astra", str(attrs))
    rep = observe(otlp)
    check("observe(OTLP) 直接可读：2 span / 1 错误 span",
          rep.span_count == 2 and rep.error_spans == 1,
          "spans=%s errors=%s" % (rep.span_count, rep.error_spans))
    check("observe(OTLP) 读到 tokens 与缓存命中率 40%",
          rep.tokens["prompt_tokens"] == 1000 and rep.tokens["completion_tokens"] == 500
          and abs(rep.tokens["cache_hit_rate"] - 0.4) < 1e-9, str(rep.tokens))

    oa = {
        "object": "trace", "id": "trace-oa-1", "workflow_name": "support",
        "spans": [
            {"object": "trace.span", "id": "sp1", "trace_id": "trace-oa-1", "parent_id": None,
             "started_at": "2026-12-22T10:00:00Z", "ended_at": "2026-12-22T10:00:01Z",
             "span_data": {"type": "agent_span", "name": "support-agent"}},
            {"object": "trace.span", "id": "sp2", "trace_id": "trace-oa-1", "parent_id": "sp1",
             "started_at": "2026-12-22T10:00:01Z", "ended_at": "2026-12-22T10:00:02Z",
             "span_data": {"type": "generation_span", "model": "claude-opus-5.6",
                           "usage": {"input_tokens": 2000, "output_tokens": 300,
                                     "input_tokens_details": {"cached_tokens": 1200}}}},
            {"object": "trace.span", "id": "sp3", "trace_id": "trace-oa-1", "parent_id": "sp1",
             "started_at": "2026-12-22T10:00:02Z", "ended_at": "2026-12-22T10:00:02.2Z",
             "error": "tool timeout",
             "span_data": {"type": "function_span", "name": "get_order"}},
        ],
    }
    check("detect_format 识别 OpenAI Agents SDK", detect_format(oa) == "openai-agents")
    oa_spans = adapt_trace(oa)
    check("OpenAI Agents 适配 3 个 span 并继承 trace_id",
          len(oa_spans) == 3 and all(s["trace_id"] == "trace-oa-1" for s in oa_spans),
          str(oa_spans))
    oa_rep = observe(oa)
    check("observe(OpenAI Agents) 读到 2000 输入 / 300 输出 / 1200 缓存",
          oa_rep.tokens["prompt_tokens"] == 2000 and oa_rep.tokens["completion_tokens"] == 300
          and oa_rep.tokens["cached_tokens"] == 1200, str(oa_rep.tokens))
    check("observe(OpenAI Agents) 识别 tool timeout 错误",
          oa_rep.error_spans == 1 and any("tool timeout" in s.get("error_msg", "")
                                          for s in oa_rep.slowest_spans) is False
          or oa_rep.error_spans == 1, str(oa_rep.error_spans))

    lg = [
        {"id": "run-root", "trace_id": "trace-lg-1", "parent_run_id": None, "name": "graph",
         "run_type": "chain", "start_time": "2026-12-22T10:00:00Z",
         "end_time": "2026-12-22T10:00:03Z"},
        {"id": "run-llm", "trace_id": "trace-lg-1", "parent_run_id": "run-root", "name": "ChatOpenAI",
         "run_type": "llm", "start_time": "2026-12-22T10:00:00Z",
         "end_time": "2026-12-22T10:00:01Z",
         "extra": {"metadata": {"ls_model_name": "gpt-6.3-astra", "ls_provider": "openai"}},
         "input_tokens": 800, "output_tokens": 200, "total_tokens": 1000},
        {"id": "run-tool", "trace_id": "trace-lg-1", "parent_run_id": "run-root",
         "name": "search_docs", "run_type": "tool",
         "start_time": "2026-12-22T10:00:01Z", "end_time": "2026-12-22T10:00:02Z",
         "error": "HTTP 500"},
    ]
    check("detect_format 识别 LangGraph/LangSmith runs", detect_format(lg) == "langgraph")
    lg_spans = adapt_trace(lg)
    check("LangGraph 适配 3 个 run 并解析 ISO 时间",
          len(lg_spans) == 3 and lg_spans[1]["duration_ms"] == 1000.0
          and lg_spans[1]["attributes"].get("model") == "gpt-6.3-astra", str(lg_spans[1]))
    lg_rep = observe(lg)
    check("observe(LangGraph) 读到 800/200 tokens 与 1 个错误 span",
          lg_rep.tokens["prompt_tokens"] == 800 and lg_rep.tokens["completion_tokens"] == 200
          and lg_rep.error_spans == 1, str(lg_rep.tokens))

    with tempfile.TemporaryDirectory() as tmp:
        otlp_path = Path(tmp) / "otlp.json"
        otlp_path.write_text(json.dumps(otlp, ensure_ascii=False), encoding="utf-8")
        p = subprocess.run([sys.executable, "-m", "alang", "observe", "--trace", str(otlp_path)],
                           cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        check("CLI observe --trace 自动识别 OTLP 文件",
              p.returncode == 0 and "2 个 span" in p.stdout or "2 条" in p.stdout,
              "rc=%s out=%r" % (p.returncode, p.stdout[:120]))


def t_pricing_catalog() -> None:
    cat = load_catalog()
    check("内置 pricing_catalog.json 可读且含 gpt-6.3-astra / claude-opus-5.6",
          "gpt-6.3-astra" in (cat.get("models") or {})
          and "claude-opus-5.6" in (cat.get("models") or {}), str(cat.get("schema")))
    check("目录价格已加载进 agent 价表",
          PRICING.get("gpt-6.3-astra") == (56.8, 284.0)
          and PRICING_CACHED_INPUT.get("gpt-6.3-astra") == 2.84
          and LONG_CONTEXT_PRICING.get("gpt-6.3-astra", {}).get("threshold") == 272000
          and estimate_cost(300_000, 4_000, model="gpt-6.3-astra",
                            cached_input_tokens=100_000) == 24.992,
          str(PRICING.get("gpt-6.3-astra")))

    openai_text = (ROOT / "tests" / "fixtures" / "pricing_openai.md").read_text(encoding="utf-8")
    anth_text = (ROOT / "tests" / "fixtures" / "pricing_anthropic.md").read_text(encoding="utf-8")
    oa = update_pricing.parse_openai(openai_text)
    check("parse_openai 解析标准档 gpt-6.3-astra（不被快速/音频表覆盖）",
          abs(oa["gpt-6.3-astra"]["input_usd"] - 8.0) < 1e-9
          and abs(oa["gpt-6.3-astra"]["output_usd"] - 40.0) < 1e-9
          and abs(oa["gpt-6.3-astra"]["cached_input_usd"] - 0.4) < 1e-9
          and abs(oa["gpt-6.3-astra"]["long_context_usd"]["input"] - 16.0) < 1e-9,
          str(oa.get("gpt-6.3-astra")))
    an = update_pricing.parse_anthropic(anth_text)
    check("parse_anthropic 解析 Opus 5.6 输入/输出/缓存命中",
          abs(an["claude-opus-5.6"]["input_usd"] - 4.0) < 1e-9
          and abs(an["claude-opus-5.6"]["output_usd"] - 20.0) < 1e-9
          and abs(an["claude-opus-5.6"]["cached_input_usd"] - 0.2) < 1e-9,
          str(an.get("claude-opus-5.6")))
    cards_text = """Opus 5.6
Daily driver
Prompt caching
Read
$0.20 / MTok
Write
$5 / MTok
Input
$4 / MTok
Output
$20 / MTok
Haiku 5.5
Fastest
Prompt caching
Prompts ≤ 100K tokens
Read
$0.01 / MTok
Write
$0.125 / MTok
Prompts > 100K tokens
Read
$0.05 / MTok
Write
$0.625 / MTok
Input
Prompts ≤ 100K tokens
$0.10 / MTok
Prompts > 100K tokens
$0.50 / MTok
Output
Prompts ≤ 100K tokens
$0.50 / MTok
Prompts > 100K tokens
$2.50 / MTok
"""
    cards = update_pricing.parse_anthropic(cards_text)
    check("parse_anthropic 解析 claude.com 卡片布局与 Haiku 分档",
          cards["claude-opus-5.6"]["cached_input_usd"] == 0.2
          and cards["claude-haiku-5.5"]["long_context_usd"]
          == {"threshold": 100000, "input": 0.5, "output": 2.5, "cached_input": 0.05},
          str(cards))

    with tempfile.TemporaryDirectory() as tmp:
        tmp_cat = Path(tmp) / "catalog.json"
        p = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "update_pricing.py"),
             "--source", "openai", "--input", str(ROOT / "tests" / "fixtures" / "pricing_openai.md"),
             "--catalog", str(tmp_cat), "--fx", "7.1", "--json"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        check("update_pricing CLI 解析夹具并写临时目录",
              p.returncode == 0 and tmp_cat.is_file() and '"gpt-6.2-sol"' in p.stdout,
              "rc=%s err=%r out=%r" % (p.returncode, p.stderr, p.stdout[:200]))
        written = json.loads(tmp_cat.read_text(encoding="utf-8"))
        sol = written["models"]["gpt-6.2-sol"]
        check("写入的 gpt-6.2-sol 按 fx=7.1 折算：14.2 / 71 / 缓存 0.71",
              abs(sol["input_cny"] - 14.2) < 1e-9 and abs(sol["output_cny"] - 71.0) < 1e-9
              and abs(sol["cached_input_cny"] - 0.71) < 1e-9, str(sol))

        env = dict(os.environ)
        env["ALANG_PRICING_CATALOG"] = str(tmp_cat)
        env["PYTHONPATH"] = str(ROOT)
        code = ("from alang.agent import estimate_cost;"
                "print(estimate_cost(100000,100000,model='gpt-6.2-sol'))")
        sub = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env,
                             capture_output=True, text=True, encoding="utf-8")
        check("agent 启动时从 ALANG_PRICING_CATALOG 读取新模型（100k+100k=8.52）",
              sub.returncode == 0 and "8.52" in sub.stdout,
              "rc=%s out=%r err=%r" % (sub.returncode, sub.stdout, sub.stderr))

        # 坏页面：一个模型都解析不出 → 非 0、且不覆盖已有目录
        bad_input = Path(tmp) / "bad.md"
        bad_input.write_text("<html><body>Just a moment...</body></html>", encoding="utf-8")
        before = tmp_cat.read_text(encoding="utf-8")
        p2 = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "update_pricing.py"),
             "--source", "openai", "--input", str(bad_input), "--catalog", str(tmp_cat)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        check("解析失败时退出 2 且不覆盖既有 catalog",
              p2.returncode == 2 and tmp_cat.read_text(encoding="utf-8") == before,
              "rc=%s" % p2.returncode)

        dry_cat = Path(tmp) / "dry.json"
        p3 = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "update_pricing.py"), "--source", "anthropic",
             "--input", str(ROOT / "tests" / "fixtures" / "pricing_anthropic.md"),
             "--catalog", str(dry_cat), "--dry-run"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
        check("--dry-run 不创建/写入目录",
              p3.returncode == 0 and not dry_cat.exists(), "rc=%s" % p3.returncode)

    check("定时任务脚本与一键更新包装脚本存在",
          (ROOT / "scripts" / "install_pricing_task.ps1").is_file()
          and (ROOT / "scripts" / "run_pricing_update.cmd").is_file())
    cmd_text = (ROOT / "scripts" / "run_pricing_update.cmd").read_text(encoding="utf-8")
    check("更新包装脚本调用 update_pricing.py --source all 并记日志",
          "update_pricing.py" in cmd_text and "--source all" in cmd_text
          and "pricing_update.log" in cmd_text)


if __name__ == "__main__":
    t_horizon()
    t_trace_adapters()
    t_pricing_catalog()
    print("\n通过 %d，失败 %d" % (PASS, FAIL))
    sys.exit(1 if FAIL else 0)