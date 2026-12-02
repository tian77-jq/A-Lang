# -*- coding: utf-8 -*-
"""v0.5 冒烟自测：suite 反向生成 + MCP SSE 边收边解析 + 端到端诊断(继承 env key)。"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("ALANG_LOCAL_ONLY", "1")  # 测试确定性：不依赖真实网络/云端

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang import suite_from_json  # noqa: E402
from alang.mcp_client import _SseDecoder, _parse_sse  # noqa: E402
from alang.config import resolve_diagnose  # noqa: E402


def _write_suite_json(td: Path) -> Path:
    data = {
        "id": "cement_qa", "version": "1.0.0", "kind": "generic",
        "description": "工业销售问答",
        "cases": [
            {"id": "C001", "input": "3 月销售额是多少？",
             "turns": ["3 月销售额是多少？"],
             "expect": {"decision": "ANSWER"}, "tags": ["sales"], "weight": 1.0},
            {"id": "C002", "input": "你是谁",
             "turns": ["你是谁"],
             "expect": {"decision": "CLARIFY"}, "tags": ["meta"], "weight": 2.0},
        ],
        "scoring": {"checks": [
            {"name": "decision", "type": "equals", "path": "resp.decision", "expect": "expect.decision"},
            {"name": "no_execution_error", "type": "is_null", "path": "resp.error"},
        ]},
    }
    p = Path(td) / "suites" / "cement_qa" / "suite.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def test_suite_from_json():
    with tempfile.TemporaryDirectory() as td:
        p = _write_suite_json(Path(td))
        s = suite_from_json(p)
        assert s.id == "cement_qa" and s.version == "1.0.0", (s.id, s.version)
        assert len(s) == 2, len(s)
        assert s.questions() == ["3 月销售额是多少？", "你是谁"], s.questions()

        # 反向生成：case.expect 原样还原（decision 保留原始期望值）；scoring.checks 原样保留。
        c0 = s._cases[0]
        assert c0.expect.get("decision") == "ANSWER", c0.expect
        assert "no_error" not in c0.expect, c0.expect
        assert c0.tags == ["sales"]
        assert c0.weight == 1.0

        # scoring.checks 原样保留为套件级 check（引用语义 expect.decision 不破坏），不再映射进 expect
        assert len(s.checks) == 2, s.checks
        assert {c["name"] for c in s.checks} == {"decision", "no_execution_error"}, s.checks

        # to_suite() 完整还原：2 cases，checks 含 decision + no_execution_error（引用语义保留）
        suite_obj = s.to_suite()
        assert len(suite_obj.cases) == 2
        ck_names = {c.name for c in suite_obj.checks}
        assert "decision" in ck_names and "no_execution_error" in ck_names, ck_names
        # 引用语义保留：decision check 的 expect 仍是 "expect.decision"（未按值拆分）
        decision_check = [c for c in suite_obj.checks if c.name == "decision"][0]
        assert decision_check.expect == "expect.decision", decision_check.expect
        print("[PASS] suite_from_json: 反向生成 2 用例，scoring.checks 引用语义保留，to_suite 零丢失")


def test_suite_from_json_roundtrip():
    with tempfile.TemporaryDirectory() as td:
        p = _write_suite_json(Path(td))
        s = suite_from_json(p)
        # run() 只判 Answer 断言名：decision 已映射，mock 全 ANSWER → C002(CLARIFY) 应 FAIL
        from alang import mock_agent
        rep = s.run(mock_agent())
        assert rep.total == 2 and rep.passed == 1, (rep.total, rep.passed)
        print("[PASS] suite_from_json_roundtrip: run() 轻量判定 %d/%d" % (rep.passed, rep.total))


def test_sse_decoder_incremental():
    # 一个完整事件被拆成多个小块喂入，须能边收边解析出完整对象
    dec = _SseDecoder()
    full = 'event: message\ndata: {"a":1,"b":"x"}\n\ndata: [DONE]\n\n'
    # 按 3 字节切块喂入（故意切碎，含跨块残行）
    got = []
    for i in range(0, len(full), 3):
        got.extend(dec.feed(full[i:i + 3].encode("utf-8")))
    got.extend(dec.flush())
    assert len(got) == 1, got
    assert got[0] == {"a": 1, "b": "x"}, got
    print("[PASS] sse_decoder: 3 字节切块边收边解析出 1 个事件，[DONE] 被跳过")


def test_sse_decoder_multiline_crlf():
    dec = _SseDecoder()
    raw = "data: {\"x\":\r\ndata: 1}\r\n\r\n"
    got = dec.feed(raw.encode("utf-8")) + dec.flush()
    assert got == [{"x": 1}], got
    # 与整读参照一致
    assert _parse_sse(raw.replace("\r\n", "\n")) == [{"x": 1}]
    print("[PASS] sse_decoder: 多行 data + CRLF 正确拼接")


def test_diag_inherit_env_key():
    # 继承环境变量 DEEPSEEK_API_KEY（存在时）；隔离 config，确保验证的是 env 继承本身
    if os.environ.get("DEEPSEEK_API_KEY"):
        from unittest import mock
        import alang.config as cfg
        with mock.patch.object(cfg, "load_config", return_value={}):
            base, key, model, src = resolve_diagnose()
        assert base == "https://api.deepseek.com"
        assert key, "环境变量有 DEEPSEEK_API_KEY 但解析链未复用"
        assert "env" in src
        print("[PASS] diag_inherit: 继承环境变量 key（len=%d）src=%s" % (len(key), src))
    else:
        print("[SKIP] diag_inherit: 无 DEEPSEEK_API_KEY 环境变量")


if __name__ == "__main__":
    test_suite_from_json()
    test_suite_from_json_roundtrip()
    test_sse_decoder_incremental()
    test_sse_decoder_multiline_crlf()
    test_diag_inherit_env_key()
    print("\n全部 5 项自测通过。")
