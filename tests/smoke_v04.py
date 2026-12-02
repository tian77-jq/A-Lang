# -*- coding: utf-8 -*-
"""v0.4 冒烟自测：套件内联 DSL + 排错内置云端点。"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("ALANG_LOCAL_ONLY", "1")  # 测试确定性：不依赖真实网络/云端

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang import mock_agent, suite  # noqa: E402
import alang.config as cfg  # noqa: E402
from alang.config import (DEFAULT_PROVIDER, BUILTIN_ENDPOINTS,  # noqa: E402
                          configure_diagnose, resolve_diagnose,
                          user_config_path)
from alang.trace import tracer  # noqa: E402


def test_suite_dsl():
    with suite("cement_qa", version="1.0", description="工业销售问答") as s:
        s.case("3 月销售额是多少？", decision="ANSWER", tags=["sales"])
        s.case("你是谁", decision="CLARIFY").tag("meta").weight(2.0)
        s.case("帮我订酒店", contains="酒店")

    assert len(s) == 3, len(s)
    assert s.questions() == ["3 月销售额是多少？", "你是谁", "帮我订酒店"], s.questions()

    # run()：mock 回显「回显：...」，contains="酒店" 必过；decision 全为 ANSWER，
    # 所以 decision="CLARIFY" 那条应 FAIL。
    agent = mock_agent()
    rep = s.run(agent)
    assert rep.total == 3 and rep.passed == 2, (rep.total, rep.passed)
    assert "酒店" in rep.report()
    print("[PASS] suite_dsl: 3 用例，questions/run 正常，通过 %d/%d" % (rep.passed, rep.total))

    # to_suite()：转 core.suite.Suite，checks 应含 decision/contains 翻译 + 显式 check
    suite_obj = s.to_suite()
    assert suite_obj.id == "cement_qa" and len(suite_obj.cases) == 3
    names = {c.name for c in suite_obj.checks}
    assert "decision" in names and "contains" in names, names
    print("[PASS] suite_dsl: to_suite() 产出 %d cases / %d checks" % (
        len(suite_obj.cases), len(suite_obj.checks)))

    # save()：落成 suite.json 可再被 core 加载
    with tempfile.TemporaryDirectory() as td:
        p = s.save(Path(td) / "suites" / "cement_qa" / "suite.json")
        data = json.loads(p.read_text(encoding="utf-8"))
        assert data["id"] == "cement_qa" and len(data["cases"]) == 3
        print("[PASS] suite_dsl: save() -> suite.json 结构正确")


def test_suite_explicit_check():
    with suite("s", description="显式 check") as s:
        s.case("随便问", decision="ANSWER").check(
            "contains", path="resp.text", expect="回显", name="echo_check")
    suite_obj = s.to_suite()
    assert any(c.name == "echo_check" for c in suite_obj.checks)
    print("[PASS] suite_explicit_check: 显式 check 透传为 core CheckSpec")


def test_diag_resolve_chain():
    # 隔离环境：临时清 key + 隔离 config，使「无任何配置」断言确定
    from unittest import mock
    saved = {k: os.environ.pop(k) for k in
             ("DEEPSEEK_API_KEY", "FAST_API_KEY", "ALANG_DIAGNOSE_API_KEY", "ALANG_DIAGNOSE_BASE_URL")
             if k in os.environ}
    try:
        with mock.patch.object(cfg, "load_config", return_value={}):
            # 无任何配置：内置默认端点（deepseek），无 key → 走启发式
            base, key, model, src = resolve_diagnose()
            assert base == BUILTIN_ENDPOINTS[DEFAULT_PROVIDER]["base_url"], base
            assert key is None and model == "deepseek-chat"
            assert "builtin" in src, src
            print("[PASS] diag_resolve: 内置默认端点 base=%s model=%s src=%s" % (base, model, src))

            # provider 快捷名
            base, key, model, src = resolve_diagnose(provider="openai")
            assert base == BUILTIN_ENDPOINTS["openai"]["base_url"]
            assert model == BUILTIN_ENDPOINTS["openai"]["model"]
            print("[PASS] diag_resolve: provider=openai -> %s / %s" % (base, model))

            # 函数参数优先
            base, key, model, src = resolve_diagnose(base_url="https://x", api_key="k", model="m")
            assert base == "https://x" and key == "k" and model == "m" and "param" in src
            print("[PASS] diag_resolve: 函数参数优先 src=%s" % src)
    finally:
        os.environ.update(saved)


def test_diag_configure(tmp_home: Path):
    # 隔离 HOME，避免污染真实配置
    old = dict(os.environ)
    os.environ["HOME"] = str(tmp_home)
    os.environ["USERPROFILE"] = str(tmp_home)
    try:
        result = configure_diagnose(api_key="sk-test-123456", model="deepseek-chat")
        assert result["base_url"].startswith("https://"), result
        p = user_config_path()
        assert p.exists(), p
        loaded = json.loads(p.read_text(encoding="utf-8"))
        assert loaded["diagnose"]["api_key"] == "sk-test-123456"
        print("[PASS] diag_configure: 写入 %s" % p)
    finally:
        os.environ.clear()
        os.environ.update(old)


def test_diag_no_key_fallback():
    tracer.clear()
    from alang import diagnose
    from unittest import mock
    # 隔离环境：临时清 key + 隔离 config，保证确定性地走本地启发式
    saved = {k: os.environ.pop(k) for k in
             ("DEEPSEEK_API_KEY", "ALANG_DIAGNOSE_API_KEY", "ALANG_DIAGNOSE_BASE_URL")
             if k in os.environ}
    try:
        with mock.patch.object(cfg, "load_config", return_value={}):
            d = diagnose(spans=[{"span_id": "s1", "name": "tool", "status": {"code": "ERROR"},
                                 "attributes": {"error": "timeout"}}])
    finally:
        os.environ.update(saved)
    assert d.source.startswith("heuristic"), d.source
    assert d.category == "TOOL"
    print("[PASS] diag_no_key_fallback: 无 key 自动降级 source=%s cat=%s" % (d.source, d.category))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        test_suite_dsl()
        test_suite_explicit_check()
        test_diag_resolve_chain()
        test_diag_configure(Path(td))
        test_diag_no_key_fallback()
    print("\n全部 5 项自测通过。")
