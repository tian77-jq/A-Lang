"""smoke_v17 —— A语言 自创评测协议（ALP）：第三方智能体「封装一次，直接接入评测」。

覆盖（纯标准库）：
- build_manifest 清单字段
- answer_to_dict 归一化（Answer/dict/str）
- alp_serve 起 ALP 服务 → load_agent 加载 → 提问 → press 压测 → shutdown
- 协议错误路径：后端抛异常 → 响应 decision=ERROR
"""
import alang
from alang.protocol import ALP_VERSION, AlpServer, alp_serve, answer_to_dict, \
    build_manifest, load_agent


def test_manifest():
    m = build_manifest("demo-agent", "1.0.0", capabilities=["qa"],
                       endpoint="http://127.0.0.1:8000")
    assert m["protocol"] == ALP_VERSION == "alp/1"
    assert m["name"] == "demo-agent"
    assert m["version"] == "1.0.0"
    assert m["capabilities"] == ["qa"]


def test_answer_to_dict():
    from alang import Answer
    d = answer_to_dict(Answer(text="hi", decision="ANSWER", intent="echo",
                              usage={"input_tokens": 1}))
    assert d["text"] == "hi"
    assert d["decision"] == "ANSWER"
    assert d["intent"] == "echo"
    assert d["usage"]["input_tokens"] == 1
    # dict 直通
    assert answer_to_dict({"text": "x"})["text"] == "x"
    # str → Answer
    assert answer_to_dict("hello")["text"] == "hello"


def _echo(question, turns=None, session=None):
    from alang import Answer
    return Answer(text="回显：" + question, decision="ANSWER", intent="echo")


def test_roundtrip():
    srv = alp_serve(_echo, name="echo-server", version="9.9.9",
                    capabilities=["echo"], start=True)
    try:
        assert srv.port > 0
        assert srv.manifest["name"] == "echo-server"

        agent = load_agent(srv.url)
        ans = agent("你好")
        assert ans.text == "回显：你好"
        assert ans.decision == "ANSWER"

        # 直接喂给 press（协议接入 → 可评测）
        from alang import press
        r = press(agent, ["q1", "q2", "q3"], qps=1000)
        assert r.total == 3, r.total
    finally:
        srv.shutdown()


def test_error_path():
    def boom(question, turns=None, session=None):
        raise RuntimeError("后端崩了")

    srv = alp_serve(boom, name="boom", start=True)
    try:
        agent = load_agent(srv.url)
        ans = agent("hi")
        assert ans.decision == "ERROR", ans
        assert "RuntimeError" in (ans.error or ""), ans.error
    finally:
        srv.shutdown()


def main():
    test_manifest()
    test_answer_to_dict()
    test_roundtrip()
    test_error_path()
    print("smoke_v17: PASS (4 组：清单 / 归一化 / 协议回环+压测 / 错误路径)")


if __name__ == "__main__":
    main()
