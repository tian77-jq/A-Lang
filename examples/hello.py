"""A语言 · 最小示例（零依赖，任何解释器都能跑）。

运行：
    python examples/hello.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alang import load, press, tracer, virtual_env  # noqa: E402

# 1) 导入智能体（内置 mock 后端，演示用）
agent = load("mock")

# 2) 提问并打印 —— print 还是 print
print(agent("3 月销售额是多少？"))

# 3) 断言 —— 意图 / 决策 / 有无错误
ans = agent("宁夏三日游怎么安排")
ans.expect(decision="ANSWER", no_error=True)
print("断言通过：decision=%s, intent=%s, 延迟=%.1fms"
      % (ans.decision, ans.intent, ans.latency_ms))

# 4) 循环 —— 循环还是循环
for q in ["你好", "再见", "查天气"]:
    print("Q:", q, "→", agent(q))

# 5) 压测 —— 目标 QPS 下的延迟 / 错误 / 通过率
press(agent, ["A", "B", "C", "D"], qps=100, expect={"no_error": True}).report()

# 6) 虚拟环境 —— 部署清单 + 采样 + 二维码
with virtual_env(agent, "prod-like", out_dir="out/alang-demo") as env:
    env.probe(["hello", "world"])
    print("部署清单：", env.summary())
    print("二维码/扫码内容：", env.qr())

# 7) trace —— 排错模型的原料
p = tracer.flush("out/alang-demo/trace.jsonl")
print("trace 已导出 %d 条 span → %s" % (len(tracer.export()), p))
