"""A语言 · 接真实评测中心适配器（示例，需对应项目解释器）。

    load("cement_sales") 会惰性把 core/adapters 挂进来，翻译成 Answer。
    真正跑起来需要被测项目依赖，见评测中心 README 的解释器说明。

用法：
    python examples/real_adapter.py list          # 只看有哪些可 import
    python examples/real_adapter.py ask cement_sales "3 月销售额是多少？"
    python examples/real_adapter.py eval cement_sales safety_guard
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alang import eval_suite, list_agents, list_suites, load  # noqa: E402


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "list"
    if cmd == "list":
        print("可 import 的适配器：", ", ".join(list_agents()))
        print("可跑的套件：", ", ".join(list_suites()))
        return 0
    if cmd == "ask":
        name, question = argv[2], argv[3]
        agent = load(name)
        ans = agent(question)
        print(ans)
        print("decision=%s intent=%s latency=%.1fms" % (ans.decision, ans.intent, ans.latency_ms))
        return 0
    if cmd == "eval":
        name, suite = argv[2], argv[3]
        agent = load(name)
        eval_suite(agent, suite)
        return 0
    print("用法: real_adapter.py list | ask <adapter> <question> | eval <adapter> <suite>")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
