"""v49：前沿模型成本核算 + 缓存命中可观测性回归（2026-12-22）。

覆盖：
1) GPT-6.3 Astra / Claude Opus 5.6 内置价表与人民币换算；
2) 缓存命中输入按折扣价计，且 cached > input 显式拒绝；
3) GPT-6.3 Astra 超过 272K 输入自动切长上下文阶梯价；
4) 显式 price 优先于内置缓存/阶梯价；
5) api_agent 从 OpenAI/Anthropic 兼容 usage 读取 cached_tokens 并写入成本；
6) guard: BUILTIN_ENDPOINTS 提供 openai 新默认模型与 anthropic 端点；
7) observe 统计缓存命中 token 与命中率，Markdown 明确披露；
8) CLI `alang cost` 可复现计算结果。

跑法：python tests/smoke_v49.py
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

from alang.agent import api_agent, estimate_cost  # noqa: E402
from alang.config import BUILTIN_ENDPOINTS, resolve_diagnose  # noqa: E402
from alang.observe import observe  # noqa: E402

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


def t_pricing() -> None:
    c1 = estimate_cost(100_000, 100_000, model="gpt-6.3-astra")
    # 100k 输入 * 56.8 + 100k 输出 * 284，均 /1e6 = 34.08
    check("gpt-6.3-astra 标准价：$8/$40 × 7.1",
          c1 is not None and abs(c1 - 34.08) < 1e-6, str(c1))
    c2 = estimate_cost(1_000_000, 1_000_000, model="claude-opus-5.6")
    check("claude-opus-5.6 标准价：$4/$20 × 7.1 = 170.4 元/百万对",
          c2 is not None and abs(c2 - 170.4) < 1e-6, str(c2))
    c2b = estimate_cost(1_000_000, 1_000_000, model="claude-sonnet-5.6")
    check("claude-sonnet-5.6 标准价：$2/$10 × 7.1 = 85.2 元/百万对",
          c2b is not None and abs(c2b - 85.2) < 1e-6, str(c2b))
    c2c = estimate_cost(200_000, 100_000, model="claude-opus-5.6",
                        cached_input_tokens=60_000)
    # 140k 标准输入 3.976 + 60k 缓存输入 0.0852 + 100k 输出 14.2 = 18.2612
    check("claude-opus-5.6 缓存命中输入按 $0.20（1.42 元）计",
          c2c is not None and abs(c2c - 18.2612) < 1e-6, str(c2c))

    c3 = estimate_cost(200_000, 100_000, model="gpt-6.3-astra",
                       cached_input_tokens=20_000)
    # 180k 标准输入 10.224 + 20k 缓存输入 0.0568 + 100k 输出 28.4 = 38.6808
    check("缓存命中输入按 2.84 元/百万计（非全价）",
          c3 is not None and abs(c3 - 38.6808) < 1e-6, str(c3))

    c4 = estimate_cost(300_000, 4_000, model="gpt-6.3-astra",
                       cached_input_tokens=100_000)
    # 200k 标准输入 22.72 + 100k 缓存输入 0.568 + 4k 输出 1.704 = 24.992
    check("GPT-6.3 >272K 输入触发长上下文阶梯价",
          c4 is not None and abs(c4 - 24.992) < 1e-6, str(c4))
    c5 = estimate_cost(272_000, 0, model="gpt-6.3-astra")
    c6 = estimate_cost(272_001, 0, model="gpt-6.3-astra")
    check("272K 边界：超过阈值 1 token 即跳档",
          c5 is not None and c6 is not None and abs(c5 - 272_000 * 56.8 / 1e6) < 1e-6
          and abs(c6 - 272_001 * 113.6 / 1e6) < 1e-6, "%r / %r" % (c5, c6))

    c7 = estimate_cost(300_000, 4_000, model="gpt-6.3-astra", price=(1.0, 2.0),
                       cached_input_tokens=100_000)
    check("显式 price 覆盖内置缓存折扣和长上下文阶梯",
          c7 is not None and abs(c7 - 0.308) < 1e-9, str(c7))

    try:
        estimate_cost(100, 0, model="gpt-6.3-astra", cached_input_tokens=101)
        bad = False
    except ValueError:
        bad = True
    check("cached_input_tokens 大于输入 token 时抛 ValueError", bad)

    c8 = estimate_cost(1_000_000, 0, model="claude-opus-5.6", peak=True)
    check("peak 仍对前沿模型价 ×2",
          c8 is not None and abs(c8 - 56.8) < 1e-9, str(c8))


def t_provider_config() -> None:
    oa = BUILTIN_ENDPOINTS.get("openai", {})
    check("openai 内置默认模型更新为 gpt-6.3-astra",
          oa.get("model") == "gpt-6.3-astra", str(oa))
    an = BUILTIN_ENDPOINTS.get("anthropic", {})
    check("新增 anthropic 内置端点（OpenAI 兼容层 + claude-opus-5.6）",
          an.get("base_url") == "https://api.anthropic.com/v1"
          and an.get("model") == "claude-opus-5.6"
          and an.get("key_env") == "ANTHROPIC_API_KEY", str(an))

    old = os.environ.get("ANTHROPIC_API_KEY")
    old_home = os.environ.get("ALANG_HOME")
    old_cwd = os.getcwd()
    old_diag_env = {k: os.environ.pop(k) for k in list(os.environ)
                    if k.startswith("ALANG_DIAGNOSE_")}
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["ALANG_HOME"] = tmp
        os.environ["ANTHROPIC_API_KEY"] = "test-anthropic-key"
        os.chdir(tmp)
        try:
            base, key, model, src = resolve_diagnose(provider="anthropic")
            check("resolve_diagnose(provider=anthropic) 能取到端点与通用 key",
                  base == "https://api.anthropic.com/v1" and key == "test-anthropic-key"
                  and model == "claude-opus-5.6" and "env" in src,
                  "%r/%r/%r/%r" % (base, key, model, src))
        finally:
            os.chdir(old_cwd)
    if old_home is None:
        os.environ.pop("ALANG_HOME", None)
    else:
        os.environ["ALANG_HOME"] = old_home
    os.environ.update(old_diag_env)
    if old is None:
        os.environ.pop("ANTHROPIC_API_KEY", None)
    else:
        os.environ["ANTHROPIC_API_KEY"] = old


def t_api_agent_cached_usage() -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            json.loads(self.rfile.read(n).decode("utf-8"))
            payload = json.dumps({
                "choices": [{"message": {"content": "ok"}}],
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 500,
                    "prompt_tokens_details": {"cached_tokens": 400},
                },
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    try:
        base = "http://127.0.0.1:%d/v1" % server.server_address[1]
        a = api_agent(base_url=base, api_key="k", model="gpt-6.3-astra", timeout=5)
        ans = a("hi")
        # 600 未缓存输入 * 56.8 + 400 缓存输入 * 2.84 + 500 输出 * 284，全部 /1e6
        expect = (600 * 56.8 + 400 * 2.84 + 500 * 284) / 1_000_000
        check("api_agent 读取 prompt_tokens_details.cached_tokens",
              ans.usage.get("cached_input_tokens") == 400, str(ans.usage))
        check("api_agent 按缓存折扣价算成本",
              ans.cost is not None and abs(ans.cost - expect) < 1e-9,
              "%r vs %r" % (ans.cost, expect))
    finally:
        server.shutdown()
        server.server_close()


def t_observe_cache() -> None:
    raw = [{
        "name": "llm.chat", "trace_id": "t1", "span_id": "s1",
        "duration_ms": 120, "status": "ok",
        "attributes": {
            "model": "claude-opus-5.6",
            "prompt_tokens": 100_000, "completion_tokens": 5_000,
            "cached_input_tokens": 60_000, "cost": 1.9312,
        },
    }]
    rep = observe(raw, name="cache-demo")
    tk = rep.tokens
    check("observe 汇总 cached_tokens=60000",
          tk.get("cached_tokens") == 60_000.0, str(tk))
    check("observe 计算缓存输入命中率 60%",
          tk.get("cache_hit_rate") is not None
          and abs(tk["cache_hit_rate"] - 0.6) < 1e-9, str(tk))
    md = rep.to_markdown()
    check("observe Markdown 明确披露缓存命中与命中率",
          "缓存命中 60000" in md and "60%" in md, md)


def t_cli_cost() -> None:
    p = subprocess.run(
        [sys.executable, "-m", "alang", "cost", "--model", "gpt-6.3-astra",
         "--input", "300000", "--output", "4000", "--cached", "100000"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    check("CLI `alang cost` 正常退出并输出 24.992000",
          p.returncode == 0 and "24.992000" in p.stdout,
          "rc=%s out=%r err=%r" % (p.returncode, p.stdout, p.stderr))

    p2 = subprocess.run(
        [sys.executable, "-m", "alang", "cost", "--list-models"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    check("CLI `alang cost --list-models` 列出前沿模型与阶梯提示",
          p2.returncode == 0 and "gpt-6.3-astra" in p2.stdout
          and "claude-opus-5.6" in p2.stdout and ">272K" in p2.stdout,
          "rc=%s out=%r" % (p2.returncode, p2.stdout))


if __name__ == "__main__":
    t_pricing()
    t_provider_config()
    t_api_agent_cached_usage()
    t_observe_cache()
    t_cli_cost()
    print("\n通过 %d，失败 %d" % (PASS, FAIL))
    sys.exit(1 if FAIL else 0)