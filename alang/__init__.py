"""A语言 —— 面向智能体开发 / 评测 / 排错的内嵌 DSL（寄生于 Python）。

一句话：把智能体当成 Python 里的一个「值」，import 进来就能 print / 循环 / 压测 / 部署。

它不发明新语法、不写编译器；它是评测中心（core / adapters / suites）之上的一层语言面。
语言本体纯标准库，可独立运行；load("某适配器") 与 eval_suite 才惰性接入评测中心后端。

设计原则见 docs/A_LANG.md。
"""
from .agent import (Agent, Answer, ASSERT_NAMES, MockAgent, PRICING, estimate_cost,
                    load, mock_agent, wrap)
from .checkpoint import Checkpoint, checkpointed_press
from .compare import CompareReport, compare
from .config import configure_diagnose, persist_from_env, resolve_diagnose
from .embedding import bag_of_ngrams, make_embedding
from .eval import eval_suite, list_agents, list_suites
from .diagnose import Diagnosis, TAXONOMY, diagnose
from .faults import FAULT_TYPES, FaultInjector, inject_faults
from .graph import GraphReport, canonical_entity, eval_graph, extract_negations
from .mcp_client import mcp_agent
from .modelcard import ModelCard, model_card
from .nl import (ACTIONS, NLIntent, clear_registry, parse_intent, register, run,
                 unregister)
from .press import PressReport, press
from .rw_split import (BacklogStats, PathStats, RwReport, split_press)
from .rag import (Chunk, ChunkStrategy, ChunkingReport, FixedSizeChunker, KBReport,
                  OntologyChunker, ParentChildChunker, RecursiveChunker,
                  SemanticChunker, SentenceChunker, STRATEGIES, chunk,
                  eval_chunking, eval_knowledge_base, extract_triples, retrieve)
from .suitedsl import (CaseBuilder, SuiteBuilder, suite, suite_from_json,
                       verify_roundtrip)
from .swarm import (AgentNode, ConsistencyReport, Mesh, MeshReport, Router,
                    RoutingReport, eval_consistency, eval_mesh, eval_routing,
                    mesh, node, router)
from .tooling import (MockTool, Toolbox, ToolCall, ToolCaseResult, ToolReport,
                      eval_toolcalls, tool_calls_of)
from .trace import Span, TraceRecorder, tracer
from .venv import DeployEnv, virtual_env

__version__ = "0.12.0"

__all__ = [
    "Agent", "Answer", "MockAgent", "load", "mock_agent", "wrap",
    "PRICING", "estimate_cost",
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
    "chunk", "retrieve", "Chunk", "ChunkStrategy", "STRATEGIES",
    "FixedSizeChunker", "SentenceChunker", "RecursiveChunker", "SemanticChunker",
    "ParentChildChunker", "OntologyChunker",
    "eval_chunking", "ChunkingReport",
    "extract_triples", "eval_knowledge_base", "KBReport",
    "parse_intent", "NLIntent", "ACTIONS", "run", "register", "unregister",
    "clear_registry",
    "bag_of_ngrams", "make_embedding",
    "ToolCall", "MockTool", "Toolbox", "tool_calls_of", "eval_toolcalls",
    "ToolReport", "ToolCaseResult",
    "eval_graph", "GraphReport", "canonical_entity", "extract_negations",
    "node", "AgentNode", "router", "Router", "mesh", "Mesh",
    "eval_routing", "RoutingReport", "eval_consistency", "ConsistencyReport",
    "eval_mesh", "MeshReport",
    "split_press", "RwReport", "PathStats", "BacklogStats",
    "Checkpoint", "checkpointed_press",
    "ModelCard", "model_card",
    "__version__",
]
