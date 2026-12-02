"""A语言 —— 面向智能体开发 / 评测 / 排错的内嵌 DSL（寄生于 Python）。

一句话：把智能体当成 Python 里的一个「值」，import 进来就能 print / 循环 / 压测 / 部署。

它不发明新语法、不写编译器；它是评测中心（core / adapters / suites）之上的一层语言面。
语言本体纯标准库，可独立运行；load("某适配器") 与 eval_suite 才惰性接入评测中心后端。

设计原则见 docs/A_LANG.md。
"""
from .agent import (Agent, Answer, ASSERT_NAMES, MockAgent, PRICING, api_agent,
                    estimate_cost, load, mock_agent, wrap)
from .algos import (ALGORITHMS, Algorithm, FlatIndex, IVFIndex, KMeansResult,
                    PQIndex, SearchBenchmark, benchmark_search, build_index,
                    cosine, describe_algorithm, fit_reducer, kmeans,
                    list_algorithms, pca_reduce, random_projection, reduce_dims)
from .bench import (Dataset, ExecReport, IntentEvalReport, evaluate_intent,
                    label_intents, latency_stats, trust_report, verify_code,
                    verify_across_environments)
from .checkpoint import Checkpoint, checkpointed_press
from .compare import CompareReport, compare
from .config import configure_diagnose, persist_from_env, resolve_diagnose
from .embedding import bag_of_ngrams, make_embedding
from .eval import eval_suite, list_agents, list_suites
from .diagnose import Diagnosis, TAXONOMY, diagnose
from .faults import FAULT_TYPES, FaultInjector, inject_faults
from .graph import GraphReport, canonical_entity, eval_graph, extract_negations
from .intent_model import (INTENT_ACTIONS, build_intent_prompt, local_intent,
                           parse_intent_label)
from .leaderboard import DEFAULT_QUESTIONS, LeaderRow, Leaderboard, leaderboard
from .mcp_client import mcp_agent
from .modelcard import ModelCard, model_card
from .nl import (ACTIONS, NLIntent, clear_registry, parse_intent, register, run,
                 unregister)
from .press import PressReport, press
from .protocol import (ALP_VERSION, AlpServer, alp_serve, answer_to_dict,
                       build_manifest, load_agent)
from .report import (compare_html, exec_html, intent_html, press_html,
                     report_html, trust_html, write_html)
from .rw_split import (BacklogStats, PathStats, RwReport, split_press)
from .rag import (Chunk, ChunkStrategy, ChunkingReport, FixedSizeChunker, KBReport,
                  OntologyChunker, ParentChildChunker, RecursiveChunker,
                  SemanticChunker, SentenceChunker, STRATEGIES, chunk,
                  eval_chunking, eval_knowledge_base, extract_triples, retrieve,
                  fast_retriever)
from .suitedsl import (CaseBuilder, SuiteBuilder, suite, suite_from_json,
                       verify_roundtrip)
from .swarm import (AgentNode, ConsistencyReport, Mesh, MeshReport, Router,
                    RoutingReport, eval_consistency, eval_mesh, eval_routing,
                    mesh, node, router)
from .tooling import (MockTool, Toolbox, ToolCall, ToolCaseResult, ToolReport,
                      eval_toolcalls, tool_calls_of)
from .trace import Span, TraceRecorder, tracer
from .venv import DeployEnv, virtual_env

__version__ = "0.17.2"

__all__ = [
    "Agent", "Answer", "MockAgent", "load", "mock_agent", "wrap", "api_agent",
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
    "INTENT_ACTIONS", "build_intent_prompt", "parse_intent_label", "local_intent",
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
    "reduce_dims", "random_projection", "pca_reduce", "fit_reducer",
    "kmeans", "KMeansResult", "build_index", "FlatIndex", "IVFIndex", "PQIndex",
    "benchmark_search", "SearchBenchmark", "cosine",
    "Algorithm", "ALGORITHMS", "list_algorithms", "describe_algorithm",
    "fast_retriever",
    # 评测中心（bench）
    "Dataset", "label_intents", "evaluate_intent", "IntentEvalReport",
    "trust_report", "verify_code", "verify_across_environments", "ExecReport",
    "latency_stats",
    # 自创评测协议（ALP）
    "ALP_VERSION", "build_manifest", "alp_serve", "AlpServer", "load_agent",
    "answer_to_dict",
    # 报告导出（HTML）
    "report_html", "write_html", "press_html", "compare_html", "intent_html",
    "trust_html", "exec_html",
    # 排行榜（多服务同题跑分）
    "Leaderboard", "LeaderRow", "leaderboard", "DEFAULT_QUESTIONS",
    "__version__",
]
