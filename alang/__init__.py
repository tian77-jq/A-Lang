"""A语言 —— 面向智能体开发 / 评测 / 排错的内嵌 DSL（寄生于 Python）。

一句话：把智能体当成 Python 里的一个「值」，import 进来就能 print / 循环 / 压测 / 部署。

它不发明新语法、不写编译器；它是评测中心（core / adapters / suites）之上的一层语言面。
语言本体纯标准库，可独立运行；load("某适配器") 与 eval_suite 才惰性接入评测中心后端。

设计原则见 docs/A_LANG.md。
"""
from .agent import (Agent, Answer, ASSERT_NAMES, MockAgent, PRICING, api_agent,
                    estimate_cost, load, mock_agent, wrap)
from .algos import (ALGORITHMS, STAGE_OF_CATEGORY, Algorithm, BM25Index,
                    FlatIndex, IVFIndex, KMeansResult, PQIndex, RetrievalBenchmark,
                    RetrievalRow, SearchBenchmark, UCB1Selector, benchmark_search,
                    build_index, compare_retrieval, cosine, describe_algorithm,
                    fit_reducer, kmeans, list_algorithms, pca_reduce,
                    random_projection, reduce_dims, rrf_fuse, tokenize)
from .architect import (AgentReview, DOMAINS, EVAL_AXES, PATTERNS, PRESETS,
                        ReviewItem, SystemProfile, build_profile,
                        list_domains, list_eval_axes, list_patterns,
                        migration_steps, rank_patterns, review_agent, task_traits)
from .observe import ObserveReport, demo_trace, observe
from .runtime import RuntimeAuditReport, runtime_audit, runtime_markdown
from .gamedev import (GAMEDEV_SCHEMA, GameDevAuditReport, GameIterationReport,
                      evaluate_game_iteration, game_iteration_hints,
                      gamedev_audit, gamedev_markdown)
from .lessons import (LESSONS, RULE_MODEL_LAYERS, Lesson, RuleLayer, get_lesson,
                      list_lessons, list_rule_layers, match_lessons)
from .bench import (Dataset, ExecReport, IntentEvalReport, evaluate_intent,
                    label_intents, latency_stats, trust_report, verify_code,
                    verify_across_environments)
from .checkpoint import Checkpoint, checkpointed_press
from .compare import CompareReport, compare
from .fit import FitReport, FitRequirement, FitRow, fit_demo, fit_models
from .horizon import (HorizonReport, HorizonRequirement, evaluate_horizon,
                      horizon_demo)
from .judge_audit import audit_judge, judge_audit_markdown, demo_cases as judge_audit_demo
from .trace_adapters import (TRACE_FORMATS, adapt_trace, detect_format)
from .cascade import CascadeReport, cascade_demo, compile_cascades
from .pulse import (PulseDimension, PulseReport, demo_manifest, pulse,
                    pulse_demo)
from .lineage import lineage_audit, lineage_markdown
from .radar import fetch_repo, radar_audit, radar_markdown
from .config import configure_diagnose, persist_from_env, resolve_diagnose
from .embedding import bag_of_ngrams, make_embedding
from .eval import eval_suite, list_agents, list_suites
from .eval_record import (AER_VERSION, EvalRecord, build_improvements,
                          check_contract, from_board as eval_record_from_board,
                          load as load_eval_record)
from .diagnose import Diagnosis, TAXONOMY, diagnose
from .faults import FAULT_TYPES, FaultInjector, inject_faults
from .graph import GraphReport, canonical_entity, eval_graph, extract_negations
from .intent_model import (INTENT_ACTIONS, build_intent_prompt, local_intent,
                           parse_intent_label)
from .assertions import (ASSERTION_PRESETS, TIER_CAP, Coverage,
                         classify as classify_assertions,
                         preset as assertion_preset)
from .leaderboard import DEFAULT_QUESTIONS, LeaderRow, Leaderboard, leaderboard
from .mcp_client import mcp_agent
from .modelcard import ModelCard, model_card
from .nl import (ACTIONS, NLIntent, clear_registry, parse_intent, register, run,
                 unregister)
from .press import PressReport, press
from .pipeline import (INTENT_GOLD, KB_DOCS, KB_QUERIES, PipelineReport, StageResult,
                       demo_tool_agent, retrieval_utility, run_pipeline, rsi_search,
                       stage_brain, stage_hands, stage_harness, stage_healing,
                       stage_knowledge)
from .diff import DiffReport, diff_runs, load_result
from .probe import DEFAULT_INHERIT_ENV, DEFAULT_RESULT_PREFIX, build_probe_env, probe_agent
from .protocol import (ALP_VERSION, AlpServer, alp_serve, answer_to_dict,
                       build_manifest, conformance, conformance_markdown,
                       load_agent)
from .a2p import (A2P_VERSION, A2PRecorder, a2p_demo, build_state_report, load_reports,
                  reports_to_horizon_input, report_to_horizon_input,
                  state_report_schema, to_horizon_case, validate_reports,
                  validate_state_report)
from .report import (compare_html, eval_html, exec_html, intent_html, junit_leaderboard,
                     junit_pipeline, junit_xml, press_html, report_html, trust_html,
                     write_html)
from .rw_split import (BacklogStats, PathStats, RwReport, split_press)
from .rag import (Chunk, ChunkStrategy, ChunkingReport, FixedSizeChunker, KBReport,
                  OntologyChunker, ParentChildChunker, RecursiveChunker,
                  SemanticChunker, SentenceChunker, STRATEGIES, chunk,
                  eval_chunking, eval_knowledge_base, extract_triples, retrieve,
                  fast_retriever)
from .suite import (ANSWER_CHECKS, Case, CheckSpec, RunResult, Suite,
                    SuiteConfigError, judge, load_suite, render_run_md,
                    resolve_path, run_suite, save_suite, validate_suite)
from .suitedsl import (CaseBuilder, SuiteBuilder, suite, suite_from_json,
                       verify_roundtrip)
from .swarm import (AgentNode, ConsistencyReport, Mesh, MeshReport, Router,
                    RoutingReport, eval_consistency, eval_mesh, eval_routing,
                    mesh, node, router)
from .tooling import (MockTool, Toolbox, ToolCall, ToolCaseResult, ToolReport,
                      eval_toolcalls, tool_calls_of)
from .trace import Span, TraceRecorder, tracer
from .tune import (Advice, DimRow, SweepRow, TuneReport, sweep_chunking,
                   sweep_vector_dims, tune_kb)
from .venv import DeployEnv, virtual_env

__version__ = "0.20.0"

#: 构建标识（git 短 SHA），由 tools/release_gate.py 打包前写入 alang/_buildmeta.py。
#: 同版本号可能对应不同内容，版本号本身不足以说明「这是哪份代码」。
from ._buildmeta import BUILD_SHA as __build__  # noqa: E402

__all__ = [
    "Agent", "Answer", "MockAgent", "load", "mock_agent", "wrap", "api_agent",
    "PRICING", "estimate_cost", "ASSERT_NAMES",
    "press", "PressReport",
    "compare", "CompareReport",
    # 够用线（Model Fit）：中上等模型的过线、成功成本与 pass^k
    "fit_models", "fit_demo", "FitRequirement", "FitRow", "FitReport",
    # 运行时自评卡审计（alang_runtime_v1）：赛内 scorecard → 场外证据链
    "runtime_audit", "runtime_markdown", "RuntimeAuditReport",
    # 游戏开发/迭代智能体门禁体检（alang_gamedev_v1）：完成度/flaky/回归/成本
    "GAMEDEV_SCHEMA", "gamedev_audit", "gamedev_markdown", "evaluate_game_iteration",
    "game_iteration_hints", "GameDevAuditReport", "GameIterationReport",
    # 长程可靠性：中断恢复、跨轮状态保持、恢复尝试次数、卡死率
    "evaluate_horizon", "horizon_demo", "HorizonRequirement", "HorizonReport",
    # trace 适配：OTLP / OpenAI Agents SDK / LangGraph → observe
    "adapt_trace", "detect_format", "TRACE_FORMATS",
    "compile_cascades", "cascade_demo", "CascadeReport",
    # 全链路体检（Pulse）：可观测性 × 成本价格 × 质量 × 满意度 × 可复用 × 安全
    "pulse", "pulse_demo", "PulseReport", "PulseDimension", "demo_manifest",
    # 版本谱系审计（Lineage）：同一套题纵向重跑，看版本优化的 reward 曲线
    "lineage_audit", "lineage_markdown",
    # GitHub 版本雷达（Radar）：先选靶，再跑 Lineage
    "radar_audit", "radar_markdown", "fetch_repo",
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
    # 调参扫描与优化建议（tune）
    "tune_kb", "sweep_chunking", "sweep_vector_dims", "TuneReport",
    "SweepRow", "DimRow", "Advice",
    # 架构与产品评审（architect）：12 领域 × 9 架构 × 9 评测维度
    "review_agent", "build_profile", "SystemProfile", "AgentReview", "ReviewItem",
    "task_traits", "rank_patterns", "migration_steps",
    "DOMAINS", "PATTERNS", "EVAL_AXES", "PRESETS",
    "list_domains", "list_patterns", "list_eval_axes",
    # 真实项目踩坑案例库（lessons）+ 规则/模型/工具三层分工
    "Lesson", "RuleLayer", "LESSONS", "RULE_MODEL_LAYERS",
    "match_lessons", "list_lessons", "list_rule_layers", "get_lesson",
    # 可观测性体检（observe）：trace → 慢/错/成本/成熟度
    "observe", "ObserveReport", "demo_trace",
    # 判官可靠性审计（LLM-as-Judge 位置偏见/自我偏好/一致性/重复稳定性）
    "audit_judge", "judge_audit_markdown", "judge_audit_demo",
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
    # 自创评测协议（ALP：接入评测 / AER：评测单结果）
    "ALP_VERSION", "build_manifest", "alp_serve", "AlpServer", "load_agent",
    "answer_to_dict", "conformance", "conformance_markdown",
    "AER_VERSION", "EvalRecord", "build_improvements", "check_contract",
    "eval_record_from_board", "load_eval_record",
    # 智能体运行状态上报协议（A2P：长程中断恢复 / 状态检查 / JSON 证据）
    "A2P_VERSION", "A2PRecorder", "a2p_demo", "build_state_report", "validate_state_report",
    "validate_reports", "state_report_schema", "load_reports",
    "to_horizon_case", "report_to_horizon_input", "reports_to_horizon_input",
    # 一体化评测引擎（原生套件）
    "Case", "CheckSpec", "Suite", "RunResult", "load_suite", "save_suite",
    "run_suite", "judge", "resolve_path", "render_run_md", "ANSWER_CHECKS",
    "SuiteConfigError", "validate_suite",
    # 全流程编排
    "run_pipeline", "PipelineReport", "StageResult", "stage_brain", "stage_hands",
    "stage_knowledge", "stage_harness", "stage_healing", "rsi_search",
    "retrieval_utility", "demo_tool_agent", "INTENT_GOLD", "KB_DOCS", "KB_QUERIES",
    # 算法：检索 / 融合 / 选择 / 横向对比
    "BM25Index", "rrf_fuse", "tokenize", "UCB1Selector", "compare_retrieval",
    "RetrievalBenchmark", "RetrievalRow", "STAGE_OF_CATEGORY",
    # 报告导出（HTML）
    "report_html", "write_html", "press_html", "compare_html", "intent_html",
    "eval_html", "trust_html", "exec_html", "junit_xml",
    "junit_leaderboard", "junit_pipeline",
    # 回归对比（CI 门禁：这次比上次差了吗）
    "DiffReport", "diff_runs", "load_result",
    # 排行榜（多服务同题跑分）
    "Leaderboard", "LeaderRow", "leaderboard", "DEFAULT_QUESTIONS",
    # 断言强度分级（防止弱断言把幻觉型送成冠军）
    "Coverage", "classify_assertions", "ASSERTION_PRESETS", "assertion_preset", "TIER_CAP",
    "__version__",
    "__build__",
]



