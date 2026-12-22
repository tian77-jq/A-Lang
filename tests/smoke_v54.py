"""smoke_v54 —— 真实 trace 回归夹具与异常输入鲁棒性（纯标准库）。

覆盖：
1) 2026-12-22 真实运行捕获：OpenAI Agents SDK 0.29.0（7 span）
   与 LangGraph 1.3.5（9 span）夹具存在、未含密钥、格式自动识别正确；
2) observe(auto) 与 observe(显式格式) 一致，均为 96.0 / A、0 错误 span；
3) 适配器不修改原始输入（无副作用）；
4) 空文件 / 非法 JSON / 非对象数组 / 空 span 走 observe 不崩溃并给出 warning；
5) 未知格式 / 空 OTLP / 空 OpenAI / 空 LangGraph 输入不抛未预期异常。
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.observe import observe  # noqa: E402
from alang.trace_adapters import (  # noqa: E402
    adapt_langgraph, adapt_openai_agents, adapt_otlp, adapt_trace, detect_format,
)

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def _load_fixture(name: str):
    path = ROOT / "tests" / "fixtures" / "real_traces" / name
    ok("夹具存在：%s" % name, path.is_file())
    raw = path.read_text(encoding="utf-8")
    ok("夹具未含常见密钥前缀：%s" % name, "sk-" not in raw and "Bearer " not in raw)
    return path, json.loads(raw)


def test_real_trace_fixtures() -> None:
    cases = [
        ("openai-agents_raw.json", "openai-agents", "openai-agents-sdk", "0.29.0", 7),
        ("langgraph_raw.json", "langgraph", "langgraph", "1.3.5", 9),
    ]
    for filename, fmt, framework, version, expected_spans in cases:
        path, data = _load_fixture(filename)
        ok("%s 元信息" % filename,
           data.get("framework") == framework and data.get("framework_version") == version,
           str((data.get("framework"), data.get("framework_version"))))
        ok("%s 自动识别格式" % filename, detect_format(data) == fmt,
           detect_format(data))
        before = copy.deepcopy(data)
        adapted = adapt_trace(data, fmt="auto")
        ok("%s 适配 span 数=%d" % (filename, expected_spans),
           len(adapted) == expected_spans, str(len(adapted)))
        ok("%s 适配不修改原输入" % filename, data == before)
        ok("%s 每个适配 span 都有 id/name" % filename,
           all(s.get("span_id") and s.get("name") for s in adapted))

        rep_auto = observe(path, trace_format="auto")
        rep_explicit = observe(path, trace_format=fmt)
        ok("%s auto 与显式格式分数一致且为 96.0/A" % filename,
           rep_auto.observability_score == 96.0 and rep_auto.grade == "A"
           and rep_explicit.observability_score == rep_auto.observability_score
           and rep_explicit.grade == rep_auto.grade,
           str((rep_auto.observability_score, rep_auto.grade,
                rep_explicit.observability_score, rep_explicit.grade)))
        ok("%s span_count 与夹具一致且无错误 span" % filename,
           rep_auto.span_count == expected_spans and rep_auto.error_spans == 0,
           str((rep_auto.span_count, rep_auto.error_spans)))


def test_malformed_inputs() -> None:
    cases = {
        "bad.json": ("not json", "不是合法 JSON"),
        "empty.json": ("", "为空"),
        "nums.json": ("[1, 2, 3]", "非对象元素"),
        "empty_spans.json": ('{"spans": [{}]}', None),
    }
    with tempfile.TemporaryDirectory() as td:
        for name, (text, expect_warning) in cases.items():
            p = Path(td) / name
            p.write_text(text, encoding="utf-8")
            rep = observe(p, trace_format="auto")
            joined = " ".join(rep.warnings or [])
            if expect_warning is None:
                ok("%s 不崩溃" % name, rep.span_count == 1 and rep.observability_score < 60,
                   str((rep.span_count, rep.observability_score)))
            else:
                ok("%s 不崩溃且给出 warning" % name,
                   rep.span_count == 0 and expect_warning in joined,
                   str((rep.span_count, joined[:120])))


def test_adapter_edges() -> None:
    ok("未知格式给出可操作 ValueError",
       _raises_value_error(lambda: adapt_trace({}, fmt="nope"), "未知 trace 格式"))
    ok("空 OTLP 返回空列表", adapt_otlp({}) == [])
    ok("空 OpenAI Agents 返回空列表", adapt_openai_agents({}) == [])
    ok("空 LangGraph 返回空列表", adapt_langgraph({}) == [])
    ok("dill/非 JSON 文本 detect 回退 alang",
       detect_format("{broken") == "alang" and detect_format(None) == "alang")


def _raises_value_error(fn, needle: str) -> bool:
    try:
        fn()
    except ValueError as exc:
        return needle in str(exc)
    except Exception:  # noqa: BLE001
        return False
    return False


def main() -> int:
    test_real_trace_fixtures()
    test_malformed_inputs()
    test_adapter_edges()
    print("smoke_v54 OK: %d checks" % PASS)
    return 0


if __name__ == "__main__":
    sys.exit(main())