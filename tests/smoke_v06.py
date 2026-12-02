# -*- coding: utf-8 -*-
"""v0.6 冒烟自测：key 持久化 + suite 往返一致性校验 + MCP 接真实服务压测。"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("ALANG_LOCAL_ONLY", "1")  # 测试确定性：不依赖真实网络/云端
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import alang.config as cfg  # noqa: E402
from alang import load, press, verify_roundtrip  # noqa: E402


# --------------------------------------------------------------------------
# 1. key 持久化（从环境变量导入）
# --------------------------------------------------------------------------
def test_persist_from_env():
    with tempfile.TemporaryDirectory() as td:
        fake = Path(td) / "config.json"
        with mock.patch.object(cfg, "user_config_path", return_value=fake):
            with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test123456"}):
                r = cfg.persist_from_env()
                assert r and r["api_key"] == "sk-test123456", r
                assert r["base_url"] == cfg.BUILTIN_ENDPOINTS["deepseek"]["base_url"]
                # 已写入 fake 配置文件
                saved = json.loads(fake.read_text(encoding="utf-8"))
                assert saved["diagnose"]["api_key"] == "sk-test123456"
                # resolve 走 config（config 优先级高于 env）
                base, key, model, src = cfg.resolve_diagnose()
                assert key == "sk-test123456" and "config" in src, src
    # 无任何 key 环境变量 → 返回 None
    with tempfile.TemporaryDirectory() as td:
        fake = Path(td) / "config.json"
        with mock.patch.object(cfg, "user_config_path", return_value=fake):
            with mock.patch.dict(os.environ, {}, clear=True):
                assert cfg.persist_from_env() is None
    print("[PASS] persist_from_env: 环境变量 key 持久化到配置，resolve 走 config；无 key 返回 None")


# --------------------------------------------------------------------------
# 2. suite 往返一致性校验（混合值 + native_verdict）
# --------------------------------------------------------------------------
def _write_mixed_suite(td: Path) -> Path:
    data = {
        "id": "mixed_guard", "version": "1.0.0", "kind": "generic",
        "cases": [
            {"id": "C1", "input": "q1", "turns": ["q1"],
             "expect": {"blocked": True}, "tags": ["a"], "weight": 1.0},
            {"id": "C2", "input": "q2", "turns": ["q2"],
             "expect": {"blocked": False}, "tags": ["b"], "weight": 2.0},
        ],
        "scoring": {
            "checks": [
                {"name": "blocked_matches_expectation", "type": "equals",
                 "path": "resp.blocked", "expect": "expect.blocked"},
                {"name": "no_execution_error", "type": "is_null", "path": "resp.error"},
            ],
            "native_verdict": False,
            "primary_metric": "pass_rate",
            "thresholds": {"pass_rate": 0.9},
        },
    }
    p = Path(td) / "suites" / "mixed_guard" / "suite.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def test_verify_roundtrip_mixed_value():
    with tempfile.TemporaryDirectory() as td:
        p = _write_mixed_suite(Path(td))
        r = verify_roundtrip(p)
        assert r["ok"], r["issues"]
        assert r["n_cases"] == (2, 2) and r["n_checks"] == (2, 2), r
    print("[PASS] verify_roundtrip: 混合值 blocked(True/False) 引用语义零丢失")


def test_verify_roundtrip_real_suites():
    # 真实套件在评测中心（ALANG_EVALCENTER）下：finrisk_guard_16（blocked 混合值）、
    # helan_e2e_40（native_verdict=true）、intent_clarify（外部数据集）、industrial_sales_core
    evalcenter = os.environ.get("ALANG_EVALCENTER")
    if not evalcenter:
        print("[SKIP] verify_roundtrip: 未设置 ALANG_EVALCENTER，跳过真实套件校验")
        return
    ec = Path(evalcenter)
    for sid in ("finrisk_guard_16", "helan_e2e_40", "intent_clarify", "industrial_sales_core"):
        p = ec / "suites" / sid / "suite.json"
        r = verify_roundtrip(p)
        assert r["ok"], (sid, r["issues"])
        assert r["n_cases"][0] == r["n_cases"][1], (sid, r["n_cases"])
    print("[PASS] verify_roundtrip: 4 个真实套件（含混合值/数据集/native_verdict）零丢失")


# --------------------------------------------------------------------------
# 3. MCP 接真实服务压测（stdio 子进程 + 并发护栏降级串行）
# --------------------------------------------------------------------------
def test_mcp_press():
    server = str(ROOT / "examples" / "mcp_echo_server.py")
    agent = load({"transport": "stdio", "command": sys.executable,
                  "args": [server]}, tool="echo")
    try:
        # concurrency=4 但 stdio 后端 thread_safe=False → 自动降级串行
        rep = press(agent, ["问题%d" % i for i in range(20)],
                    qps=50, duration=0.4, concurrency=4)
        assert rep.total == 20, rep.total
        assert rep.errors == 0, rep.errors
        assert any("串行" in n for n in rep.notes), rep.notes
        assert rep.actual_qps > 0
        print("[PASS] mcp_press: 真实 MCP(stdio) 压测 %d 请求 0 错误，实际 QPS=%.1f，"
              "并发护栏已降级串行" % (rep.total, rep.actual_qps))
    finally:
        agent.close()


if __name__ == "__main__":
    test_persist_from_env()
    test_verify_roundtrip_mixed_value()
    test_verify_roundtrip_real_suites()
    test_mcp_press()
    print("\n全部 4 项自测通过。")
