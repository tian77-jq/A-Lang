"""smoke_v57 —— smolagents AgentMemory.get_full_steps() 离线 trace 适配。

覆盖：
1) 真实 smolagents 1.26.2 API 生成的 get_full_steps 夹具（Task/Action/Planning/
   FinalAnswer，含 tool_calls、TokenUsage、Timing、AgentParsingError）；
2) 包装 {"runs": [...]}、单 run 列表、trace_id 包装、JSONL 每行一个步骤数组；
3) auto 与显式 smolagents 一致；错误只落在出错 ActionStep，不重复计数；
4) 缺失计时/Token 不伪造；原始输入不被修改；普通 JSONL 回归不误判；
5) CLI choices 接受 smolagents。
"""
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

from alang.observe import observe, _parse_text  # noqa: E402
from alang.trace_adapters import (  # noqa: E402
    TRACE_FORMATS, adapt_smolagents, adapt_trace, detect_format,
)

PASS = 0
FIXTURE = ROOT / "tests" / "fixtures" / "trace_adapters" / "smolagents_full_steps.json"


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def _load():
    ok("smolagents 夹具存在", FIXTURE.is_file())
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    ok("夹具来自真实 smolagents 版本", str(data.get("smolagents_version", "")).startswith("1.26."),
       str(data.get("smolagents_version")))
    return data


def test_fixture_adapt(data) -> None:
    ok("TRACE_FORMATS 包含 smolagents", "smolagents" in TRACE_FORMATS)
    ok("包装格式自动识别", detect_format(data) == "smolagents", detect_format(data))
    runs = data["runs"]
    ok("多 run 列表自动识别", detect_format(runs) == "smolagents", detect_format(runs))
    ok("单 run 列表自动识别", detect_format(runs[0]) == "smolagents", detect_format(runs[0]))

    before = copy.deepcopy(data)
    spans = adapt_trace(data, "auto")
    ok("适配不修改原输入", data == before)
    ok("两个 run 共 9 个 span", len(spans) == 9, str(len(spans)))
    ok("每个 span 都有 id/name/adapter", all(
        s.get("span_id") and s.get("name") and s.get("_adapter") == "smolagents" for s in spans))
    by_key = {(s["trace_id"], s["name"]): s for s in spans}
    ok("每个 run 的步骤类型齐全", all(key in by_key for key in [
        ("smolagents-run-1", "smolagents.task"),
        ("smolagents-run-1", "smolagents.action.1"),
        ("smolagents-run-1", "smolagents.action.2"),
        ("smolagents-run-1", "smolagents.final_answer"),
        ("smolagents-run-1", "web_search"),
        ("smolagents-run-2", "smolagents.task"),
        ("smolagents-run-2", "smolagents.planning.2"),
        ("smolagents-run-2", "smolagents.action.1"),
        ("smolagents-run-2", "smolagents.final_answer"),
    ]), str(sorted(by_key)))

    a1 = by_key[("smolagents-run-1", "smolagents.action.1")]
    ok("ActionStep 1 是 LLM span，耗时 2500ms",
       a1["kind"] == "LLM" and a1["duration_ms"] == 2500.0, str(a1))
    ok("ActionStep 1 token 与模型被保留",
       a1["attributes"].get("prompt_tokens") == 100
       and a1["attributes"].get("completion_tokens") == 20
       and a1["attributes"].get("total_tokens") == 120
       and a1["attributes"].get("model") == "Qwen/Qwen3-8B",
       str(a1["attributes"]))
    ok("ActionStep 工具名被记录",
       a1["attributes"].get("smolagents.tool_names") == ["web_search"], str(a1["attributes"]))

    tool = by_key[("smolagents-run-1", "web_search")]
    ok("tool_calls 成为子 TOOL span 且不伪造耗时",
       tool["kind"] == "TOOL" and tool["parent_id"] == a1["span_id"]
       and tool.get("duration_ms") is None and "start_ns" not in tool, str(tool))
    ok("工具参数没有泄露进 span", "银川" not in json.dumps(tool, ensure_ascii=False))

    a2 = by_key[("smolagents-run-1", "smolagents.action.2")]
    ok("ActionStep 2 标 ERROR 且保留错误类型",
       a2["status"]["code"] == "ERROR"
       and "AgentParsingError" in a2["status"].get("message", ""), str(a2["status"]))
    ok("ActionStep 2 耗时 1500ms、token 90",
       a2["duration_ms"] == 1500.0 and a2["attributes"].get("total_tokens") == 90, str(a2))

    plan = by_key[("smolagents-run-2", "smolagents.planning.2")]
    ok("PlanningStep 是 LLM span，耗时 1000ms、token 58",
       plan["kind"] == "LLM" and plan["duration_ms"] == 1000.0
       and plan["attributes"].get("total_tokens") == 58, str(plan))

    task = by_key[("smolagents-run-1", "smolagents.task")]
    final = by_key[("smolagents-run-1", "smolagents.final_answer")]
    ok("Task/FinalAnswer 不计时、不伪造",
       task["kind"] == "TASK" and final["kind"] == "FINAL_ANSWER"
       and "duration_ms" not in task and "duration_ms" not in final
       and "start_ns" not in task and "start_ns" not in final)
    ok("FinalAnswer 只保留长度，不泄露正文",
       final["attributes"].get("final_answer_chars", 0) > 0
       and "适合" not in json.dumps(final, ensure_ascii=False))

    trace_ids = {s["trace_id"] for s in spans}
    ok("两个 run 分成两个 trace_id", trace_ids == {"smolagents-run-1", "smolagents-run-2"},
       str(trace_ids))

    wrapped = {"trace_id": "nightly-2026-12-25", "steps": runs[0]}
    w_spans = adapt_smolagents(wrapped)
    ok("包装 trace_id 被沿用", len(w_spans) == 5 and all(
        s["trace_id"] == "nightly-2026-12-25" for s in w_spans))
    ok("空输入不崩溃", adapt_smolagents({}) == [] and adapt_smolagents([]) == [] and adapt_smolagents(None) == [])


def test_observe_and_jsonl(data) -> None:
    rep_auto = observe(FIXTURE, trace_format="auto")
    rep_explicit = observe(FIXTURE, trace_format="smolagents")
    ok("auto 体检：9 span / 1 错误 / 348 token",
       rep_auto.span_count == 9 and rep_auto.error_spans == 1
       and rep_auto.tokens["total_tokens"] == 348, str((rep_auto.span_count, rep_auto.error_spans, rep_auto.tokens)))
    ok("auto 与显式 smolagents 分数一致",
       rep_auto.observability_score == rep_explicit.observability_score
       and rep_auto.grade == rep_explicit.grade,
       str((rep_auto.observability_score, rep_auto.grade, rep_explicit.observability_score)))
    ok("缺失计时的步骤如实扣分（未给满分）",
       rep_auto.observability_score < 90 and rep_auto.grade == "B",
       str((rep_auto.observability_score, rep_auto.grade)))
    ok("无 warning", not rep_auto.warnings, str(rep_auto.warnings))

    # smolagents 原生 JSONL：每行不是对象，而是一个完整的 steps 数组
    lines = "\n".join(json.dumps(run, ensure_ascii=False) for run in data["runs"]) + "\n"
    parsed, bad, warnings = _parse_text(lines)
    ok("JSONL 多行数组可解析为 9 个 span（合法输入不报 skipped）",
       len(parsed) == 9 and bad == 0 and not warnings, str((len(parsed), bad, warnings)))
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "smolagents_steps.jsonl"
        p.write_text(lines, encoding="utf-8")
        rep_auto = observe(p, trace_format="auto")
        rep_explicit = observe(p, trace_format="smolagents")
        ok("JSONL auto/显式 均 9 span / 1 错误 / 348 token",
           rep_auto.span_count == 9 and rep_auto.error_spans == 1
           and rep_auto.tokens["total_tokens"] == 348
           and rep_explicit.span_count == 9 and rep_explicit.error_spans == 1,
           str((rep_auto.span_count, rep_auto.error_spans, rep_explicit.span_count)))
        ok("JSONL run 分数稳定为 79.3 / B",
           rep_auto.observability_score == rep_explicit.observability_score == 79.3
           and rep_auto.grade == "B", str((rep_auto.observability_score, rep_auto.grade)))
        ok("JSONL 若混入一行坏 JSON 则跳过并 warning",
           _jsonl_bad_line(Path(td), lines).span_count == 9)


def _jsonl_bad_line(tmpdir: Path, good_lines: str):
    p = tmpdir / "with_bad.jsonl"
    p.write_text(good_lines + "{not-json}\n", encoding="utf-8")
    rep = observe(p, trace_format="auto")
    ok("坏行有 warning", any("不是合法 JSON" in w for w in rep.warnings), str(rep.warnings))
    return rep


def test_regression_plain_jsonl_and_cli(data) -> None:
    # 普通 JSONL（每行对象）仍按原逻辑处理；非 smolagents 的数组行仍跳过并 warning
    plain = "\n".join([
        json.dumps({"name": "llm", "kind": "LLM", "duration_ms": 100, "trace_id": "t1", "span_id": "s1"}),
        json.dumps([1, 2, 3]),
    ])
    parsed, bad, warnings = _parse_text(plain, trace_format="auto")
    ok("普通 JSONL + 非 smol 数组行：跳过数组行",
       len(parsed) == 1 and parsed[0].get("name") == "llm" and bad == 1
       and any("不是 JSON 对象" in w for w in warnings), str((len(parsed), bad, warnings)))
    ok("空文本仍 warning", _parse_text("")[2] == ["trace 文件为空"])
    ok("普通数组仍是原生 trace 不被误判", detect_format([{"name": "x", "kind": "LLM"}]) == "alang")
    ok("包装的非 smol run 不误判",
       detect_format({"runs": [{"id": "r1", "run_type": "chain", "start_time": "2026-12-25T00:00:00Z"}]}) == "langgraph")

    proc = subprocess.run(
        [sys.executable, "-m", "alang", "observe", "--trace", str(FIXTURE), "--trace-format", "auto"],
        cwd=str(ROOT), env={**__import__("os").environ, "PYTHONPATH": str(ROOT)},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    ok("CLI observe 能读取 smolagents trace 并退出 0", proc.returncode == 0, proc.stderr[-300:])
    ok("CLI --help 列出 smolagents", "smolagents" in subprocess.run(
        [sys.executable, "-m", "alang", "observe", "--help"], cwd=str(ROOT),
        env={**__import__("os").environ, "PYTHONPATH": str(ROOT)},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30).stdout)


def test_synthetic_edges() -> None:
    # 最小结构、无 timing/token：不得伪造
    minimal = [[{"task": "t"}, {"step_number": 1, "tool_calls": [], "is_final_answer": True}]]
    spans = adapt_smolagents(minimal)
    ok("最小 steps 不崩溃且不伪造耗时/token",
       len(spans) == 2 and spans[1].get("duration_ms") is None
       and "total_tokens" not in spans[1]["attributes"], str(spans))
    # 空 error dict 不算错误
    empty_err = [[{"step_number": 1, "timing": {"start_time": 1766630000.0, "end_time": 1766630001.0},
                  "tool_calls": [], "error": {}, "is_final_answer": True}]]
    s = adapt_smolagents(empty_err)
    ok("空 error 字典不误判 ERROR", s[0]["status"]["code"] == "OK", str(s[0]["status"]))
    # 只有 duration 没有 end_time：保留时长，不推造结束时间起始值之外的东西
    only_dur = [[{"step_number": 1, "timing": {"duration": 1.25}, "tool_calls": [],
                 "error": None, "is_final_answer": True}]]
    s2 = adapt_smolagents(only_dur)
    ok("只有 duration 也保留 1250ms", s2[0].get("duration_ms") == 1250.0
       and "start_ns" not in s2[0], str(s2[0]))


def main() -> int:
    data = _load()
    test_fixture_adapt(data)
    test_observe_and_jsonl(data)
    test_regression_plain_jsonl_and_cli(data)
    test_synthetic_edges()
    print("smoke_v57 OK: %d checks" % PASS)
    return 0


if __name__ == "__main__":
    sys.exit(main())