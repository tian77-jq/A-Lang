"""smoke_v19 —— ALP 接入指南（docs/ALP_QUICKSTART.md）可执行性校验。

文档里的示例不能只是「看起来对」，这里逐条真跑：
- examples/alp_third_party.py 的纯标准库 handler：manifest 可取、能被 load_agent 接入、能 press
- 指南第 5 节「六个坑」里最容易翻车的三条：坏 JSON 回 ERROR、**kw 包装、quiet 不打日志
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import pathlib
import threading
import urllib.request
from http.server import ThreadingHTTPServer

from alang import alp_serve, load_agent, press
from alang.protocol import ALP_VERSION


def _load_example():
    p = pathlib.Path(__file__).resolve().parents[1] / "examples" / "alp_third_party.py"
    spec = importlib.util.spec_from_file_location("alp_third_party", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_third_party_zero_dependency():
    """零依赖示例：只靠标准库实现协议，A语言 侧照样能接入 + 压测。"""
    mod = _load_example()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.AlpHandler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = "http://127.0.0.1:%d" % port
    try:
        with urllib.request.urlopen(base + "/manifest", timeout=5) as r:
            m = json.load(r)
        assert m["protocol"] == ALP_VERSION == "alp/1", m
        assert m["name"] == mod.NAME, m

        agent = load_agent(base)
        ans = agent("帮我比较 langgraph 和 llamaindex")
        assert ans.intent == "compare", ans
        assert "对比" in ans.text, ans.text

        rep = press(agent, ["比较 A 和 B", "压测一下吞吐"], qps=50)
        assert rep.total == 2 and rep.errors == 0, (rep.total, rep.errors)
    finally:
        srv.shutdown()
        srv.server_close()


def test_bad_json_returns_error():
    """坑 3：坏请求不能把服务打挂，要按协议回 decision=ERROR。"""
    mod = _load_example()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.AlpHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:%d/eval" % port, data=b"not-json",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            body = json.loads(r.read().decode("utf-8"))
        assert body["decision"] == "ERROR", body
        assert "bad json" in body["error"], body
    finally:
        srv.shutdown()
        srv.server_close()


def test_kwargs_wrapper():
    """坑 1：只接受 question 的智能体，用 **kw 包一层即可接入。"""
    def plain(q):
        return {"text": "收到：" + q, "decision": "ANSWER"}

    srv = alp_serve(lambda q, **kw: plain(q), port=0, name="wrapper")
    try:
        ans = load_agent(srv.url)("你好")
        assert ans.text == "收到：你好", ans
    finally:
        srv.shutdown()

    # 不包的话会被协议层捕获成 ERROR（如实报错，而不是静默给空答案）
    srv2 = alp_serve(plain, port=0, name="bad-signature")
    try:
        ans = load_agent(srv2.url)("你好")
        assert ans.decision == "ERROR", ans
        assert "TypeError" in (ans.error or ""), ans.error
    finally:
        srv2.shutdown()


def test_quiet_by_default():
    """接入方控制台要干净：默认不打访问日志。"""
    def echo(q, turns=None, session=None):
        return {"text": q}

    srv = alp_serve(echo, port=0, quiet=True)
    buf = io.StringIO()
    try:
        agent = load_agent(srv.url)
        with contextlib.redirect_stderr(buf):
            agent("hello")
        agent("hello2")
    finally:
        srv.shutdown()
    assert "POST /eval" not in buf.getvalue(), buf.getvalue()


def main():
    test_third_party_zero_dependency()
    test_bad_json_returns_error()
    test_kwargs_wrapper()
    test_quiet_by_default()
    print("smoke_v19: PASS (4 组：零依赖接入+压测 / 坏JSON回ERROR / **kw包装 / 默认静默)")


if __name__ == "__main__":
    main()
