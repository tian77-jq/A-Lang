"""smoke_v58 —— Google ADK Event/Session JSON 离线 trace 适配。

背景：google/adk-python#8923 的 Eval 会话重播只读 parts[0]，会丢弃并行工具调用，
并把 thought 文本当 response；#8924 新增的「工具前思考」用例在 main 与分支均失败。
本 smoke 验证 A-Lang 适配器：
1) 遍历全部 parts：并行 function_call 全部成为 TOOL span，不丢第二个；
2) thought 与可见 text 分开计量；纯 thought 事件不会覆盖最终答案；
3) pre_tool_thought / thought_before_text / parallel_tool_calls / unparsed_parts 审计字段；
4) 缺起止耗时不伪造 duration；token 与 model 只取事件已有字段；
5) auto 识别、显式 google-adk、包装/JSONL 形状与 CLI 打通；夹具明确标注不是实机抓取。
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.observe import observe, _parse_text  # noqa: E402
from alang.trace_adapters import (  # noqa: E402
    TRACE_FORMATS, adapt_google_adk, adapt_trace, detect_format,
)

PASS = 0
FIXTURE = ROOT / "tests" / "fixtures" / "trace_adapters" / "google_adk_events.json"
THOUGHT_PRE_TOOL = "I will read both ledgers in parallel."
THOUGHT_PRE_ANSWER = "420 minus 300 is 120."
THOUGHT_ONLY = "Double-check the wording before finalizing."
FINAL_TEXT = "Revenue exceeded costs by 120."


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def _load():
    ok("Google ADK 夹具存在", FIXTURE.is_file())
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    ok("夹具标注 google-adk 且诚实声明非实机抓取",
       data.get("framework") == "google-adk"
       and "not captured" in str(data.get("fixture_kind", "")),
       str(data.get("fixture_kind")))
    ok("夹具标注上游来源 #8923/#8924", any("8923" in x for x in data.get("modeled_after", []))
       and any("8924" in x for x in data.get("modeled_after", [])), str(data.get("modeled_after")))
    return data


def test_detect_and_adapt(data) -> None:
    ok("TRACE_FORMATS 包含 google-adk", "google-adk" in TRACE_FORMATS)
    ok("包装格式自动识别", detect_format(data) == "google-adk", detect_format(data))
    ok("sessions 数组自动识别", detect_format(data["sessions"]) == "google-adk")
    ok("单 session 自动识别", detect_format(data["sessions"][0]) == "google-adk")
    ok("单 session.events 自动识别", detect_format(data["sessions"][0]["events"]) == "google-adk")
    ok("单 event 自动识别", detect_format(data["sessions"][0]["events"][0]) == "google-adk")

    before = copy.deepcopy(data)
    spans = adapt_trace(data, "auto")
    ok("适配不修改原输入", data == before)
    ok("两个 session 共 10 个 span", len(spans) == 10, str(len(spans)))
    ok("每个 span 都有 id/name/adapter", all(
        s.get("span_id") and s.get("name") and s.get("_adapter") == "google-adk" for s in spans))
    ok("两个 session 分成两个 trace_id",
       {s["trace_id"] for s in spans} == {"adk-8923-multipart", "adk-single-part-control"},
       str({s["trace_id"] for s in spans}))

    s1 = [s for s in spans if s["trace_id"] == "adk-8923-multipart"]
    by_name = {s["name"]: s for s in s1}
    ok("session1 span 名称齐全",
       set(by_name) == {"adk.task", "adk.llm.1", "adk.llm.2", "adk.llm.3",
                        "read_sales", "read_costs", "adk.final_answer"},
       str(sorted(by_name)))

    llm1 = by_name["adk.llm.1"]
    a1 = llm1["attributes"]
    ok("并行工具调用：两个 call 都被解析（不是 parts[0]）",
       a1.get("adk.function_call_count") == 2 and a1.get("adk.tool_names") == ["read_sales", "read_costs"],
       str(a1))
    ok("工具前 thought 被识别但不计入可见文本",
       a1.get("adk.pre_tool_thought") is True
       and a1.get("adk.thought_chars") == len(THOUGHT_PRE_TOOL)
       and a1.get("adk.visible_text_chars") == 0, str(a1))
    ok("并行/part 审计字段完整",
       a1.get("adk.part_count") == 3 and a1.get("adk.parallel_tool_calls") is True
       and a1.get("adk.unparsed_parts") == 0, str(a1))
    ok("token 与 model 保留",
       a1.get("prompt_tokens") == 120 and a1.get("completion_tokens") == 18
       and a1.get("total_tokens") == 138 and a1.get("cached_input_tokens") == 20
       and a1.get("model") == "stub-gemini-3", str(a1))
    ok("ADK 事件不伪造起止耗时",
       "duration_ms" not in llm1 and "start_ns" not in llm1 and "end_ns" not in llm1, str(llm1))

    tools = [s for s in s1 if s["kind"] == "TOOL"]
    tmap = {t["attributes"].get("tool_call_id"): t for t in tools}
    ok("两个 TOOL span 都是 LLM 子 span",
       len(tools) == 2 and all(t["parent_id"] == llm1["span_id"] for t in tools), str(tools))
    ok("TOOL span 保留调用顺序、参数长度与工具返回字符数",
       tmap["call_1"]["attributes"].get("adk.call_order") == 0
       and tmap["call_2"]["attributes"].get("adk.call_order") == 1
       and tmap["call_1"]["attributes"].get("adk.args_chars", 0) > 0
       and tmap["call_1"]["attributes"].get("adk.tool_response_chars", 0) > 0
       and tmap["call_2"]["attributes"].get("adk.tool_response_chars", 0) > 0,
       str([t["attributes"] for t in tools]))
    ok("工具参数与返回值不泄漏进 span",
       "Q4" not in json.dumps(tools, ensure_ascii=False)
       and "420" not in json.dumps(tools, ensure_ascii=False),
       json.dumps(tools, ensure_ascii=False))

    llm2 = by_name["adk.llm.2"]
    a2 = llm2["attributes"]
    ok("文本前 thought 被识别，可见文本单独计数",
       a2.get("adk.thought_before_text") is True
       and a2.get("adk.thought_chars") == len(THOUGHT_PRE_ANSWER)
       and a2.get("adk.visible_text_chars") == len(FINAL_TEXT)
       and a2.get("adk.text_parts") == 1 and a2.get("adk.thought_parts") == 1, str(a2))
    ok("第二轮 LLM token 保留", a2.get("total_tokens") == 102, str(a2))

    llm3 = by_name["adk.llm.3"]
    ok("纯 thought 事件不记成可见文本",
       llm3["attributes"].get("adk.thought_chars") == len(THOUGHT_ONLY)
       and llm3["attributes"].get("adk.visible_text_chars") == 0, str(llm3["attributes"]))

    final = by_name["adk.final_answer"]
    ok("最终答案只取可见 text，不被后续纯 thought 覆盖",
       final["kind"] == "FINAL_ANSWER"
       and final["attributes"].get("final_answer_chars") == len(FINAL_TEXT)
       and final["attributes"].get("adk.final_event_index") == 4
       and FINAL_TEXT not in json.dumps(final, ensure_ascii=False), str(final))

    s2 = [s for s in spans if s["trace_id"] == "adk-single-part-control"]
    ok("单 part 对照：3 span、无 tool、final=Hello.",
       len(s2) == 3 and {s["name"] for s in s2} == {"adk.task", "adk.llm.1", "adk.final_answer"}
       and [s for s in s2 if s["name"] == "adk.final_answer"][0]["attributes"].get(
           "final_answer_chars") == len("Hello."),
       str([(s["name"], s.get("attributes")) for s in s2]))


def test_wrappers_and_jsonl(data) -> None:
    session = data["sessions"][0]
    ok("单 session 适配 7 span", len(adapt_google_adk(session)) == 7)
    wrapped = {"trace_id": "nightly-adk", "events": session["events"]}
    w_spans = adapt_google_adk(wrapped)
    ok("events 包装沿用 trace_id",
       len(w_spans) == 7 and all(s["trace_id"] == "nightly-adk" for s in w_spans))
    ok("空输入不崩溃",
       adapt_google_adk({}) == [] and adapt_google_adk([]) == [] and adapt_google_adk(None) == [])

    # JSONL：每行一个 session 包装对象
    lines = "\n".join(json.dumps(s, ensure_ascii=False) for s in data["sessions"]) + "\n"
    parsed, bad, warnings = _parse_text(lines)
    ok("JSONL 两个 session 适配 10 span",
       len(parsed) == 10 and bad == 0 and not warnings, str((len(parsed), bad, warnings)))
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "google_adk_sessions.jsonl"
        p.write_text(lines, encoding="utf-8")
        rep = observe(p, trace_format="auto")
        ok("JSONL observe 10 span / 0 error / 250 token",
           rep.span_count == 10 and rep.error_spans == 0
           and rep.tokens["total_tokens"] == 250,
           str((rep.span_count, rep.error_spans, rep.tokens)))


def test_observe_and_regression(data) -> None:
    rep_auto = observe(FIXTURE, trace_format="auto")
    rep_explicit = observe(FIXTURE, trace_format="google-adk")
    ok("auto 体检：10 span / 0 错误 / 250 token",
       rep_auto.span_count == 10 and rep_auto.error_spans == 0
       and rep_auto.tokens["total_tokens"] == 250,
       str((rep_auto.span_count, rep_auto.error_spans, rep_auto.tokens)))
    ok("auto 与显式 google-adk 分数一致",
       rep_auto.observability_score == rep_explicit.observability_score
       and rep_auto.grade == rep_explicit.grade,
       str((rep_auto.observability_score, rep_auto.grade,
            rep_explicit.observability_score, rep_explicit.grade)))
    ok("缺失事件起止耗时如实扣分（未刷满分）",
       rep_auto.observability_score < 90, str(rep_auto.observability_score))
    ok("无 warning", not rep_auto.warnings, str(rep_auto.warnings))

    # 不抢占既有格式识别
    ok("普通 span 数组仍识别为 alang",
       detect_format([{"name": "x", "kind": "LLM"}]) == "alang")
    ok("空 events 不误判 google-adk", detect_format({"events": []}) == "alang")
    ok("非 ADK events 不误判 google-adk",
       detect_format({"events": [{"name": "x", "kind": "LLM"}]}) == "alang")

    proc = subprocess.run(
        [sys.executable, "-m", "alang", "observe", "--trace", str(FIXTURE), "--trace-format", "auto"],
        cwd=str(ROOT), env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    ok("CLI observe 能读取 Google ADK trace 并退出 0", proc.returncode == 0, proc.stderr[-300:])
    ok("CLI --help 列出 google-adk", "google-adk" in subprocess.run(
        [sys.executable, "-m", "alang", "observe", "--help"], cwd=str(ROOT),
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30).stdout)


def main() -> int:
    data = _load()
    test_detect_and_adapt(data)
    test_wrappers_and_jsonl(data)
    test_observe_and_regression(data)
    print("smoke_v58 OK: %d checks" % PASS)
    return 0


if __name__ == "__main__":
    sys.exit(main())