"""衡鉴（finrisk）→ A-Lang 的进程内 ALP 适配器。

被测对象不是编出来的替身，而是衡鉴真实 MCP 服务的三个只读工具：
  hengjian.verify_filing / hengjian.trace_fact / hengjian.preview_report
工具读的是 D:/Financial Agent/dev/finrisk/mcp_public/workbench.db 里的真实任务数据。

边界（必须如实说明）：
  本 PoC 评的是衡鉴的「只读核验工具层」，不是它的端到端生成链。
  后者在衡鉴 README 里明确记为「无一条真实成功草稿」，本适配器不碰、也不假装它可用。
"""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from alang import Answer

SERVER_PATH = Path(r"D:/Financial Agent/dev/finrisk/mcp_public/server.py")
CASES_PATH = Path(__file__).resolve().parent / "cases.json"


def load_hengjian_tools(server_path: Path = SERVER_PATH) -> dict[str, Any]:
    """用 importlib 加载衡鉴 MCP Server 模块，拿到真实工具函数表。"""
    if not server_path.is_file():
        raise FileNotFoundError("衡鉴 MCP Server 不存在：%s" % server_path)
    spec = importlib.util.spec_from_file_location("hengjian_mcp_server", str(server_path))
    if spec is None or spec.loader is None:  # pragma: no cover - 标准库保证不会走到
        raise ImportError("无法加载衡鉴 MCP Server：%s" % server_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return dict(getattr(module, "TOOL_FN", {}))


class HengjianAdapter:
    """把衡鉴 MCP 工具包装成 A-Lang 可调用的 agent(target)。

    question 必须与 cases.json 里的 question 一一对应；case 声明调用哪个工具、
    传什么参数、期望什么断言。这样题目与断言都可核验，不靠自然语言猜意图。
    """

    name = "衡鉴-MCP只读核验"
    version = "0.19.0-poc"

    def __init__(self, cases_path: Path = CASES_PATH,
                 server_path: Path = SERVER_PATH) -> None:
        self.tools = load_hengjian_tools(server_path)
        self.cases = json.loads(cases_path.read_text(encoding="utf-8"))
        self._by_question = {c["question"]: c for c in self.cases["cases"]}
        if len(self._by_question) != len(self.cases["cases"]):
            raise ValueError("cases.json 存在重复 question")

    @property
    def questions(self) -> list[str]:
        return [c["question"] for c in self.cases["cases"]]

    def case(self, question: str) -> dict[str, Any]:
        return self._by_question[question]

    def __call__(self, question: str, turns: Any = None, session: Any = None) -> Answer:
        case = self._by_question[question]
        fn = self.tools.get(case["tool"])
        if fn is None:
            raise KeyError("衡鉴工具不存在：%s" % case["tool"])

        t0 = time.perf_counter()
        result = fn(dict(case["args"]))
        elapsed = (time.perf_counter() - t0) * 1000.0

        # 引用只取衡鉴真实返回的 evidence_id，不用占位符、不补造。
        citations = [e["evidence_id"] for e in result.get("evidence", [])
                     if e.get("evidence_id")]
        return Answer(
            text=json.dumps(result, ensure_ascii=False),
            decision="ANSWER",
            citations=citations,
            latency_ms=round(elapsed, 3),
            raw={"tool": case["tool"], "result": result},
        )
