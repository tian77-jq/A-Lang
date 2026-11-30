"""工具调用评测范式（tooling）—— v1.0 第一块。

测 agent 的「工具调用」三要素（对齐愿景 §3「工具调用」范式）：
1. 调用链正确性 —— 该调哪个工具、按什么顺序（tool_called / tool_not_called / tool_chain）。
2. 参数准确率 —— 传给工具的参数对不对（tool_arg）。
3. 错误回退 —— 工具故障后 agent 是否降级而不崩溃（tool_error + recovery）。

    from alang import eval_toolcalls, MockTool, Answer

    # agent 内部「调用」工具，把调用记录写进 Answer.tool_calls
    rep = eval_toolcalls(agent, cases=[
        ("银川天气如何", {"tool_called": "search", "tool_arg": {"tool": "search",
                         "key": "query", "value": "银川天气"}}),
        ("算一下 2+3", {"tool_called": "calc", "tool_not_called": "search"}),
    ])

同构于 compare()/eval_chunking()：同一套工具调用题，换 LangGraph / LlamaIndex / 自研框架
各跑一遍，横向对比谁的工具调用更准、错误回退更稳（这是「换框架对比测试」在工具层的落点）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from .agent import Answer, load


# --------------------------------------------------------------------------
# 工具调用 / 工具环境
# --------------------------------------------------------------------------
@dataclass
class ToolCall:
    """一次工具调用的归一化记录。"""
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    result: Any = None
    error: str | None = None
    id: str | None = None

    @classmethod
    def coerce(cls, x: Any) -> "ToolCall":
        if isinstance(x, ToolCall):
            return x
        if isinstance(x, dict):
            return cls(name=str(x.get("name") or x.get("tool") or "?"),
                       arguments=dict(x.get("arguments") or x.get("args") or {}),
                       result=x.get("result"), error=x.get("error"),
                       id=x.get("id"))
        if isinstance(x, str):
            return cls(name=x)
        return cls(name=getattr(x, "name", "?"),
                   arguments=getattr(x, "arguments", {}) or {})


def tool_calls_of(ans: Answer) -> list[ToolCall]:
    """把 Answer.tool_calls 归一化为 list[ToolCall]（兼容 ToolCall/dict/str）。"""
    return [ToolCall.coerce(t) for t in (ans.tool_calls or [])]


@dataclass
class MockTool:
    """可注入返回 / 错误的模拟工具（供评测环境使用）。"""
    name: str
    result: Any = None
    error: str | None = None

    def __call__(self, **kwargs: Any) -> dict[str, Any]:
        if self.error is not None:
            return {"error": self.error}
        return {"result": self.result}


class Toolbox:
    """工具集合：name → MockTool / callable。可批量注入故障。"""

    def __init__(self, tools: Mapping[str, Any] | None = None) -> None:
        self.tools: dict[str, Any] = dict(tools or {})

    def add(self, name: str, tool: Any) -> "Toolbox":
        self.tools[name] = tool
        return self

    def fault(self, name: str, error: str = "tool unavailable") -> "Toolbox":
        """把某工具标记为故障（评测错误回退用）。"""
        self.tools[name] = MockTool(name=name, error=error)
        return self

    def __getitem__(self, name: str) -> Any:
        return self.tools[name]


# --------------------------------------------------------------------------
# 工具调用评测
# --------------------------------------------------------------------------
@dataclass
class ToolCaseResult:
    question: str
    passed: bool
    checks: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[str] = field(default_factory=list)


@dataclass
class ToolReport:
    agent: str
    total: int = 0
    passed: int = 0
    results: list[ToolCaseResult] = field(default_factory=list)
    call_success: float = 0.0      # 工具调用无 error 占比
    arg_accuracy: float = 0.0      # 参数断言通过占比
    recovery: float = 0.0          # 错误回退（故障工具下 agent 仍 no_error）占比

    @property
    def pass_rate(self) -> float:
        return round(self.passed / self.total, 4) if self.total else 0.0

    def to_markdown(self) -> str:
        L = ["# 工具调用评测报告 · %s" % self.agent, "",
             "| 指标 | 值 |", "|---|---|",
             "| 用例数 / 通过 | %d / %d（%.1f%%） |" % (
                 self.total, self.passed, self.pass_rate * 100),
             "| 调用成功率（无 error） | %.1f%% |" % (self.call_success * 100),
             "| 参数准确率 | %.1f%% |" % (self.arg_accuracy * 100),
             "| 错误回退 | %.1f%% |" % (self.recovery * 100), "",
             "| 用例 | 结果 | 调用链 |", "|---|---|---|"]
        for r in self.results:
            L.append("| %s | %s | %s |" % (
                r.question, "✅" if r.passed else "❌",
                " → ".join(r.tool_calls) if r.tool_calls else "-"))
        return "\n".join(L)

    def report(self) -> "ToolReport":
        print(self.to_markdown())
        return self


def eval_toolcalls(agent: Any, cases: Iterable[Any], *,
                   labels: Iterable[str] | None = None,
                   fault_tools: Mapping[str, str] | None = None) -> ToolReport:
    """对 agent 做工具调用评测。

    - agent: 任意 load() 可识别后端。其 Answer.tool_calls 记录调用（ToolCall/dict/str）。
    - cases: [(question, expects)] 或 [("q", {tool_called: ...}, {expects})]。
      expects 复用 Answer.verify 的 tool 断言：tool_called / tool_not_called /
      tool_count / tool_arg / tool_error，以及通用断言（no_error/decision 等）。
    - fault_tools: {"tool_name": "错误信息"}，注入工具故障以测错误回退。
      （agent 侧通常通过描述/环境感知故障，评测侧要求该场景下 no_error 通过。）

    指标：pass_rate（全部断言）、call_success（无 error 调用占比）、
    arg_accuracy（tool_arg 断言）、recovery（故障场景 no_error 通过率）。
    """
    ag = load(agent)
    case_list: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for item in cases:
        if (isinstance(item, (tuple, list)) and len(item) == 3
                and isinstance(item[1], dict)):
            case_list.append((str(item[0]), dict(item[1]), dict(item[2])))
        elif (isinstance(item, (tuple, list)) and len(item) == 2
                and isinstance(item[1], dict)):
            case_list.append((str(item[0]), dict(item[1]), {}))
        else:
            case_list.append((str(item), {}, {}))

    results: list[ToolCaseResult] = []
    arg_total = arg_ok = 0
    call_total = call_err = 0
    fault_total = fault_ok = 0

    for q, expects, extra in case_list:
        ans: Answer = ag(q)
        calls = tool_calls_of(ans)
        names = [c.name for c in calls]

        # 调用成功率：无 error 的调用占比
        for c in calls:
            call_total += 1
            if c.error:
                call_err += 1

        # 参数准确率：只统计 tool_arg 断言
        if "tool_arg" in expects:
            arg_total += 1
            if ans.verify(**expects)["passed"]:
                arg_ok += 1

        # 错误回退：有 fault_tools 时，要求 no_error 通过
        if fault_tools:
            fault_total += 1
            if ans.verify(no_error=True)["passed"]:
                fault_ok += 1

        v = ans.verify(**expects)
        results.append(ToolCaseResult(
            question=q, passed=v["passed"], checks=v["checks"], tool_calls=names))

    rep = ToolReport(
        agent=ag.name, total=len(case_list),
        passed=sum(1 for r in results if r.passed), results=results,
        call_success=round(1 - call_err / call_total, 4) if call_total else 1.0,
        arg_accuracy=round(arg_ok / arg_total, 4) if arg_total else 1.0,
        recovery=round(fault_ok / fault_total, 4) if fault_total else 1.0,
    )
    return rep
