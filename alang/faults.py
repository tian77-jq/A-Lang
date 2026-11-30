"""故障注入 —— 借鉴 RateMyAgent 的 chaos 工程思想。

在 agent 的「后端边界」注入生产依赖故障（超时 / 限流 / 畸形响应 / 服务端错误 / 断连），
观察 agent 在故障下的稳定性与错误暴露。用于「上线前模拟生产故障」，呼应
「避免真实上线才暴露问题」的诉求。

与 RateMyAgent 的边界差异（诚实标注）：
- RateMyAgent 注入到 MCP server（agent 的工具依赖），因为它测的就是 MCP server。
- 本模块注入到 agent 的 backend 边界（黑盒外部），因为 alang 的测对象是 agent 黑盒，
  其内部工具调用不可见。要注入到工具层，需 agent 暴露工具调用点（未来 MCP 后端可做）。

用法：
    from alang import load, inject_faults, press
    agent = load("mock")
    broken = inject_faults(agent, rate=0.3)        # 30% 请求遭遇故障
    press(broken, qs, qps=50).report()
    # 或一行：press(agent, qs, fault_rate=0.3).report()
"""
from __future__ import annotations

import random
import threading
from typing import Any

from .agent import Agent, Answer

# 故障类型 -> (注入的错误消息, 行为)
# 行为 "error"：返回 error Answer（模拟依赖故障导致的失败）
# 行为 "raise"：抛异常（模拟连接断开）。经 Agent.ask 封装会被捕获为 error Answer
#   （即"后端断连 → agent 观察到连接错误"）；只有绕过 Agent 直接调 backend 才体现
#   "断连抛出"语义，为未来 MCP 后端测试预留。
FAULT_TYPES: dict[str, tuple[str, str]] = {
    "timeout":   ("tool call timeout after 30s", "error"),
    "ratelimit": ("429 rate limited by upstream", "error"),
    "malformed": ("malformed tool response (schema violation)", "error"),
    "server":    ("upstream 500 internal error", "error"),
    "drop":      ("connection dropped mid-response", "raise"),
}

DEFAULT_FAULTS: tuple[str, ...] = ("timeout", "ratelimit", "malformed", "drop")


class FaultInjector:
    """在 agent backend 边界注入故障，模拟生产依赖故障。

    inject_faults() 返回本对象；本对象可被 press 透明接受（__call__ 委托 wrapped，
    属性经 __getattr__ 委托），stats() 给出注入统计。
    """

    def __init__(self, agent: Agent, *, rate: float = 0.3,
                 faults: list[str] | tuple[str, ...] | None = None,
                 seed: int | None = None) -> None:
        if not 0.0 <= rate <= 1.0:
            raise ValueError("rate 必须在 [0,1]")
        chosen = list(faults or DEFAULT_FAULTS)
        unknown = set(chosen) - set(FAULT_TYPES)
        if unknown:
            raise ValueError("未知故障类型：%s（可用：%s）" %
                             (",".join(sorted(unknown)), ",".join(FAULT_TYPES)))
        self.agent = agent
        self.rate = float(rate)
        self.faults = chosen
        self._rng = random.Random(seed)
        self._lock = threading.Lock()
        self.injected = 0
        self.fault_counts: dict[str, int] = {}
        self.wrapped = Agent(
            self._backend, name=agent.name + "+faults", version=agent.version,
            describe=agent.describe, health=agent.health, close=agent.close,
            thread_safe=agent.thread_safe)

    def _backend(self, question: str, turns: list[str] | None = None,
                 session: str | None = None, **kw: Any) -> Answer:
        if self._rng.random() < self.rate:
            fault = self._rng.choice(self.faults)
            with self._lock:
                self.injected += 1
                self.fault_counts[fault] = self.fault_counts.get(fault, 0) + 1
            msg, behavior = FAULT_TYPES[fault]
            if behavior == "raise":
                raise ConnectionError("injected: %s" % msg)
            return Answer(text="", decision="ERROR", error="injected: %s" % msg,
                          raw={"fault": fault, "injected": True})
        return self.agent(question, turns=turns, session=session, **kw)

    def __call__(self, question: str, **kw: Any) -> Answer:
        return self.wrapped(question, **kw)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.wrapped, name)

    def stats(self) -> dict[str, Any]:
        return {
            "rate": self.rate,
            "faults": list(self.faults),
            "injected": self.injected,
            "fault_counts": dict(self.fault_counts),
        }


def inject_faults(agent: Agent, *, rate: float = 0.3,
                  faults: list[str] | tuple[str, ...] | None = None,
                  seed: int | None = None) -> FaultInjector:
    """返回一个会按概率注入故障的包装（可传给 press，也可直接调用观察单次故障）。"""
    return FaultInjector(agent, rate=rate, faults=faults, seed=seed)
