"""ALP 接入示例 · A语言侧（三行封装 → 直接压测/对比）

演示两种角色：
  1) 服务端：如果你是智能体作者，`alp_serve(agent)` 一行把你的智能体变成 ALP 服务；
  2) 客户端：如果你要评测别人的智能体，`load_agent(url)` 把它变成一个可评测 Agent，
     然后 press / compare / eval_suite 全套算子随便用。

跑起来：
    python examples/alp_quickstart.py
"""
from __future__ import annotations

import time

from alang import alp_serve, compare, load_agent, press


# --------------------------------------------------------------------------
# 1) 一个「待评测」的智能体（这里是玩具实现，换成你的真智能体即可）
# --------------------------------------------------------------------------
def my_agent(question: str, turns=None, session=None) -> dict:
    t0 = time.perf_counter()
    slow = "慢" in question
    if slow:
        time.sleep(0.02)  # 故意的慢后端，用来演示对比谁更快
    return {"text": "收到：%s" % question,
            "decision": "ANSWER",
            "intent": "compare" if "比较" in question else "answer",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2)}


def main() -> None:
    # ---- 服务端：一行封装（port=0 → 系统分配空闲端口）----
    srv = alp_serve(my_agent, port=0, name="my-agent", version="0.1.0",
                    capabilities=["qa"])
    print("ALP 服务:", srv.url, "清单:", srv.manifest)

    try:
        # ---- 客户端：把它当成「外部智能体」加载（走 HTTP，不 import 内部实现）----
        agent = load_agent(srv.url)
        print("加载为 Agent:", agent)

        # 1) 单次问答
        ans = agent("帮我比较 langgraph 和 llamaindex")
        print("单次回答:", ans.text, "| intent:", ans.intent)

        # 2) 限速压测：5 QPS × 1 秒 = 5 个请求
        rep = press(agent, ["比较 A 和 B", "比较 C 和 D"], qps=5, duration=1)
        print("压测: 请求 %d | 实际QPS %.2f | 平均 %.2fms | P95 %.2fms | 错误率 %.0f%%"
              % (rep.total, rep.actual_qps, rep.mean_ms, rep.p95_ms,
                 rep.error_rate * 100))

        # 3) 两个后端对比（同一套题，谁更快一目了然）
        fast = load_agent(srv.url, name="快后端")
        slow_srv = alp_serve(lambda q, turns=None, session=None: my_agent("慢" + q),
                             port=0, name="慢后端")
        slow = load_agent(slow_srv.url, name="慢后端")
        try:
            cmp = compare(fast, slow, questions=["比较 X 和 Y", "比较 M 和 N"])
            print("\n" + cmp.to_markdown())
        finally:
            slow_srv.shutdown()
    finally:
        srv.shutdown()


if __name__ == "__main__":
    main()
