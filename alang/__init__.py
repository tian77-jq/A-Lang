"""A语言 —— 面向智能体开发 / 评测 / 排错的内嵌 DSL（寄生于 Python）。

一句话：把智能体当成 Python 里的一个「值」，import 进来就能 print / 循环 / 压测 / 部署。

它不发明新语法、不写编译器；它是评测中心（core / adapters / suites）之上的一层语言面。
语言本体纯标准库，可独立运行；load("某适配器") 与 eval_suite 才惰性接入评测中心后端。

设计原则见 docs/A_LANG.md。
"""
from .agent import Agent, Answer, MockAgent, load, mock_agent, wrap
from .compare import CompareReport, compare
from .config import configure_diagnose, persist_from_env, resolve_diagnose
from .eval import eval_suite, list_agents, list_suites
from .diagnose import Diagnosis, TAXONOMY, diagnose
from .faults import FAULT_TYPES, FaultInjector, inject_faults
from .mcp_client import mcp_agent
from .press import PressReport, press
from .suitedsl import (CaseBuilder, SuiteBuilder, suite, suite_from_json,
                       verify_roundtrip)
from .trace import Span, TraceRecorder, tracer
from .venv import DeployEnv, virtual_env

__version__ = "0.7.0"

__all__ = [
    "Agent", "Answer", "MockAgent", "load", "mock_agent", "wrap",
    "press", "PressReport",
    "compare", "CompareReport",
    "tracer", "TraceRecorder", "Span",
    "virtual_env", "DeployEnv",
    "diagnose", "Diagnosis", "TAXONOMY",
    "inject_faults", "FaultInjector", "FAULT_TYPES",
    "configure_diagnose", "resolve_diagnose", "persist_from_env",
    "mcp_agent",
    "suite", "SuiteBuilder", "CaseBuilder", "suite_from_json", "verify_roundtrip",
    "eval_suite", "list_suites", "list_agents",
    "__version__",
]
