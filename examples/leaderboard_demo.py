"""排行榜示例：三个不同"性格"的智能体同题跑分，导出一份 HTML 榜单。

跑起来：
    python examples/leaderboard_demo.py
    # 会在当前目录生成 leaderboard_demo.html，可直接浏览器打开 / 发人

三个参赛者（都是 ALP 服务，走真实 HTTP，不是内部函数直调）：
    · 快手   —— 立刻回答
    · 稳手   —— 慢 8ms，但一定答对
    · 崩手   —— 一半请求直接抛异常（看错误率如何把分数打到 0）
"""
from __future__ import annotations

import random
import time
from pathlib import Path

from alang import Leaderboard, alp_serve


def _make(delay: float, fail_rate: float = 0.0):
    """造一个「有延迟 / 有故障率」的智能体。"""
    def agent(question: str, turns=None, session=None) -> dict:
        if fail_rate and random.random() < fail_rate:
            raise RuntimeError("模型服务 502")
        if delay:
            time.sleep(delay)
        return {"text": "关于「%s」：这是示例回答。" % question,
                "decision": "ANSWER",
                "intent": "answer",
                "usage": {"input_tokens": len(question), "output_tokens": 12}}
    return agent


def main() -> None:
    servers = [
        alp_serve(_make(0.000), port=0, name="快手"),
        alp_serve(_make(0.008), port=0, name="稳手"),
        alp_serve(_make(0.000, fail_rate=0.5), port=0, name="崩手"),
    ]
    try:
        board = Leaderboard(["帮我比较 A 和 B", "把这段文本切成块", "银川住哪"],
                            qps=20, duration=1.5)
        for s in servers:
            board.add(s.url, capabilities=["qa"])
        board.run(quiet=False)

        print()
        print(board.to_markdown())

        out = Path("leaderboard_demo.html").resolve()
        board.save(out)
        print("\nHTML 榜单已生成：", out)
    finally:
        for s in servers:
            s.shutdown()


if __name__ == "__main__":
    main()
