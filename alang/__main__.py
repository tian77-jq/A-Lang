"""A语言 CLI —— `python -m alang <命令>`。

当前命令：
    run "帮我比较 langgraph 和 llamaindex" [--local-model PATH] [--questions FILE]
        自然语言驱动：一句话跑评测（比较/压测/切片/套件/诊断/列表）。
    configure [--base-url URL] [--api-key KEY] [--model M] [--provider deepseek]
        把排错云端点持久化到 ~/.alang/config.json，之后 diagnose() 零配置调用。
    diagnose-config
        打印当前生效的排错配置解析结果（含 source 溯源，不打印 key 明文）。
    suites / agents
        列出评测中心的套件 / 适配器。
    serve [--host HOST] [--port PORT] [--no-browser]
        启动本地工作台（A-Lang Studio），浏览器打开即用。
    eval-intent --dataset PATH --model PATH [--adapter PATH] [--device auto]
        用本地微调意图识别小模型跑一遍标注数据集，输出准确率/各类 F1/混淆矩阵。
    label-intents --text "..." [--text "..." ...] [--model M]
        用大模型（云端 API）给指令打意图标签（数据标注）。
    verify-code --code "..." [--file PATH]
        验证大模型生成代码的可执行性（真跑一遍）。
    leaderboard --target URL --target URL [--out board.html] [--json board.json]
        多智能体同题跑分（同一限速、同一指标），导出榜单 HTML / JSON。
    eval --suite agent_baseline --agent mock [--out runs] [--repeat 3]
        跑一个套件（有评测中心用评测中心，没有就用语言自带引擎）。
    pipeline [--agent mock|URL] [--qps 20] [--duration 2] [--out reports/pipeline]
        全流程：大脑→工具→知识→压力→自愈→RSI，一条命令出报告。
    alp serve [--agent mock] [--port 8800] / alp verify --endpoint URL / alp spec
        ALP 协议：起一个参考服务 / 检查任意实现是否合规 / 打印协议规范。
    algos [--category 检索] [--describe NAME] [--bench]
        算法目录：列举、讲解、跑一次横向对比。
    quality [--path alang] [--md out.md]
        代码质量体检（AST 静态分析，纯标准库）。
"""
from __future__ import annotations

import argparse
import sys
import time
from typing import Any

from .config import (BUILTIN_ENDPOINTS, DEFAULT_PROVIDER, configure_diagnose,
                     persist_from_env, resolve_diagnose)


def _cmd_run(args: argparse.Namespace) -> int:
    from .nl import run

    overrides: dict = {}
    if args.questions:
        from pathlib import Path
        qs = [ln.strip() for ln in Path(args.questions).read_text(
            encoding="utf-8").splitlines() if ln.strip()]
        if not qs:
            print("题集文件是空的：", args.questions)
            return 2
        overrides["questions"] = qs
    if args.qps is not None:
        overrides["qps"] = args.qps
    if args.duration is not None:
        overrides["duration"] = args.duration

    # 三态：--local-only → False；--use-cloud → True；都不传 → None（云端优先，带熔断）
    use_cloud: bool | None = None
    if getattr(args, "local_only", False):
        use_cloud = False
    elif getattr(args, "use_cloud", False):
        use_cloud = True
    try:
        result = run(args.utterance, local_model=args.local_model,
                     local_adapter=args.local_adapter, local_device=args.device,
                     provider=args.provider, model=args.model,
                     use_cloud=use_cloud, **overrides)
    except (ValueError, RuntimeError) as exc:
        print("执行失败：%s" % exc)
        return 1

    if hasattr(result, "to_markdown"):
        print(result.to_markdown())
    elif isinstance(result, dict):
        import json as _json
        print(_json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result)
    return 0


def _cmd_configure(args: argparse.Namespace) -> int:
    if args.from_env:
        result = persist_from_env(args.provider)
        if result is None:
            print("未找到可用的 key 环境变量（DEEPSEEK_API_KEY / OPENAI_API_KEY / "
                  "MOONSHOT_API_KEY），未写入任何配置。")
            return 1
        shown = dict(result)
        k = shown["api_key"]
        shown["api_key"] = (k[:6] + "…" + k[-4:]) if len(k) > 12 else "***"
        print("已从环境变量导入并写入 ~/.alang/config.json：", shown)
        return 0
    result = configure_diagnose(base_url=args.base_url, api_key=args.api_key,
                                model=args.model, provider=args.provider)
    shown = dict(result)
    if "api_key" in shown and shown["api_key"]:
        k = shown["api_key"]
        shown["api_key"] = (k[:6] + "…" + k[-4:]) if len(k) > 12 else "***"
    print("已写入 ~/.alang/config.json：", shown)
    return 0


def _cmd_diag_config(args: argparse.Namespace) -> int:
    base_url, api_key, model, source = resolve_diagnose()
    key_mask = ""
    if api_key:
        key_mask = (api_key[:6] + "…" + api_key[-4:]) if len(api_key) > 12 else "***"
    print("base_url =", base_url)
    print("model    =", model)
    print("api_key  =", key_mask or "(未配置，diagnose 将走本地启发式)")
    print("source   =", source)
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    if args.what == "suites":
        from .eval import list_suites
        print("\n".join(list_suites()))
    else:
        from .eval import list_agents
        print("\n".join(list_agents()))
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    from .server import main
    main(host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


def _cmd_eval_intent(args: argparse.Namespace) -> int:
    from .bench import Dataset, evaluate_intent
    ds = Dataset.load(args.dataset)
    rep = evaluate_intent(ds, model_path=args.model,
                          adapter_path=args.adapter, device=args.device)
    print("意图识别评测：n=%d  accuracy=%.2f%%  model=%s" % (
        rep.n, rep.accuracy * 100, rep.model_path))
    for a, m in rep.per_class.items():
        print("  %-9s P=%.3f R=%.3f F1=%.3f (n=%d)" % (
            a, m["precision"], m["recall"], m["f1"], m["n"]))
    if rep.confusion:
        print("  混淆：", rep.confusion)
    return 0


def _cmd_label_intents(args: argparse.Namespace) -> int:
    from .bench import label_intents
    rows = label_intents(args.text, model=args.model)
    for r in rows:
        if r["source"] == "llm":
            print("  [%s] %s -> %s (conf=%.2f)" % (
                r["source"], r["text"], r["label"], r["confidence"]))
        else:
            print("  [%s] %s -> 失败：%s" % (r["source"], r["text"], r["error"]))
    return 0


def _cmd_verify_code(args: argparse.Namespace) -> int:
    from .bench import verify_code
    code = args.code
    if args.file:
        from pathlib import Path
        code = Path(args.file).read_text(encoding="utf-8")
    rep = verify_code(code)
    print("可执行性：%s  exit_code=%s  耗时=%.2fms  python=%s" % (
        "✅ 跑通" if rep.ran else "❌ 跑不通", rep.exit_code, rep.elapsed_ms, rep.python))
    if rep.stdout.strip():
        print("  stdout:", rep.stdout.strip()[:500])
    if rep.stderr.strip():
        print("  stderr:", rep.stderr.strip()[:500])
    if rep.error:
        print("  error:", rep.error)
    return 0 if rep.ran else 1


def _cmd_assertions(args: argparse.Namespace) -> int:
    """列出预设、或评估一套断言的强度（能不能支撑「质量」结论）。"""
    import json as _json

    from .assertions import ASSERTION_PRESETS, TIER_CAP, classify, preset

    if args.expect:
        try:
            expect = _json.loads(args.expect)
        except _json.JSONDecodeError as exc:
            print("断言不是合法 JSON：", exc)
            return 2
        if not isinstance(expect, dict):
            print("断言必须是 JSON 对象，例如 {\"no_error\": true}")
            return 2
        cov = classify(expect)
        print("断言强度：%s（封顶 %.0f 分）" % (cov.label, cov.cap))
        if cov.counted or cov.verifiable:
            print("证据构成：可核验 %s ｜ 计数型 %s"
                  % ("、".join(cov.verifiable) or "无", "、".join(cov.counted) or "无"))
        print("结论：%s" % cov.verdict)
        print("质量结论：%s" % ("可对外宣称" if cov.quality_claimed else "不成立"))
        print("建议：%s" % cov.advice)
        return 0 if cov.quality_claimed else 1

    if args.preset:
        try:
            print(_json.dumps(preset(args.preset), ensure_ascii=False, indent=2))
        except KeyError as exc:
            print(exc)
            return 2
        return 0

    print("断言强度档位（分数封顶）：")
    for tier in ("strong", "medium", "weak", "none"):
        print("  %-7s %.0f 分" % (tier, TIER_CAP[tier]))
    print()
    print("内置预设（直接传给 Leaderboard(expect=...) 或 alang leaderboard --preset）：")
    for name, exp in ASSERTION_PRESETS.items():
        cov = classify(exp)
        print("  %-14s %-6s %s" % (name, cov.tier, _json.dumps(exp, ensure_ascii=False)))
    return 0


def _cmd_leaderboard(args: argparse.Namespace) -> int:
    import json as _json
    from pathlib import Path

    from .leaderboard import DEFAULT_QUESTIONS, Leaderboard

    questions = DEFAULT_QUESTIONS
    if args.questions:
        questions = [ln.strip() for ln in Path(args.questions).read_text(
            encoding="utf-8").splitlines() if ln.strip()]
        if not questions:
            print("题集文件是空的：", args.questions)
            return 2
    expect = _json.loads(args.expect) if args.expect else None
    if getattr(args, "preset", None):
        from .assertions import preset as _preset
        try:
            expect = _preset(args.preset)
        except KeyError as exc:
            print(exc)
            return 2
        print("使用断言预设 %r：%s" % (args.preset, _json.dumps(expect, ensure_ascii=False)))

    labels = args.label or []
    if labels and len(labels) != len(args.target):
        print("--label 数量（%d）必须与 --target 数量（%d）一致"
              % (len(labels), len(args.target)))
        return 2

    board = Leaderboard(questions, expect=expect, qps=args.qps,
                        duration=args.duration, concurrency=args.concurrency)
    for i, target in enumerate(args.target):
        board.add(target, name=labels[i] if labels else None)
    print("跑分中：%d 位参赛 × %d 题 × 目标 %g QPS …"
          % (len(args.target), len(questions), args.qps))
    board.run(quiet=False)
    print()
    print(board.to_markdown())
    if args.json:
        print("\nJSON 已写入:", board.save(args.json))
    if args.out:
        print("HTML 榜已写入:", board.save(args.out))
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    from .eval import eval_suite
    from .agent import mock_agent
    from .protocol import load_agent

    agent: object
    if args.agent == "mock":
        agent = mock_agent()
    elif args.agent.startswith(("http://", "https://")):
        agent = load_agent(args.agent)
    else:
        agent = args.agent  # 适配器名：仅外置评测中心可用
    try:
        result = eval_suite(agent, args.suite, out_dir=args.out,
                            repeat=args.repeat, tags=args.tag or None,
                            limit=args.limit, quiet=False)
    except (RuntimeError, FileNotFoundError) as exc:
        print("评测失败：%s" % exc)
        return 1
    m = result.metrics
    ok = m.get("thresholds_ok")
    print("门禁：%s" % ("达标" if ok else "未达标/未设门槛"))
    return 0


def _cmd_pipeline(args: argparse.Namespace) -> int:
    from .agent import mock_agent
    from .protocol import load_agent
    from .pipeline import run_pipeline

    if args.agent == "mock":
        agent = None  # 用内置 demo_tool_agent（自带工具，能测工具调用与回退）
    elif args.agent.startswith(("http://", "https://")):
        agent = load_agent(args.agent)
    else:
        print("--agent 只支持 mock 或 http(s)://ALP 端点")
        return 2
    rep = run_pipeline(agent, qps=args.qps, duration=args.duration,
                       concurrency=args.concurrency, rounds=args.rounds,
                       stages=args.stage or None, out_dir=args.out)
    print(rep.to_markdown())
    print("报告已写入：%s" % args.out)
    return 0 if rep.overall_score >= 0.6 else 1


def _cmd_alp(args: argparse.Namespace) -> int:
    from .agent import mock_agent
    from .protocol import load_agent
    from .protocol import alp_serve, conformance, conformance_markdown

    if args.action == "spec":
        from pathlib import Path
        p = Path(__file__).resolve().parents[1] / "docs" / "ALP_SPEC.md"
        print(p.read_text(encoding="utf-8") if p.is_file()
              else "规范文件未随包安装：https://github.com/tian77-jq/A-Lang/blob/main/docs/ALP_SPEC.md")
        return 0
    if args.action == "serve":
        agent = mock_agent() if args.agent == "mock" else load_agent(args.agent)
        srv = alp_serve(agent, port=args.port, name=args.name,
                        version="1.0", capabilities=["qa"])
        print("ALP 服务已启动：%s" % srv.url)
        print("自检：python -m alang alp verify --endpoint %s" % srv.url)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            print("\n已停止")
        finally:
            srv.shutdown()
        return 0
    if not args.endpoint:
        print("alp verify 需要 --endpoint http://host:port")
        return 2
    rep = conformance(args.endpoint)
    print(conformance_markdown(rep))
    return 0 if rep["ok"] else 1


def _cmd_algos(args: argparse.Namespace) -> int:
    from .algos import ALGORITHMS, describe_algorithm, list_algorithms

    if args.describe:
        print(describe_algorithm(args.describe))
        return 0
    if args.bench:
        from .algos import compare_retrieval
        print(compare_retrieval().to_markdown())
        return 0
    rows = list_algorithms(args.category)
    if not rows:
        print("没有匹配的算法分类：%s" % args.category)
        return 1
    print("%-14s %-10s %s" % ("名称", "分类", "解决什么问题"))
    for r in rows:
        print("%-14s %-10s %s" % (r["name"], r["category"], r["problem"]))
    print("\n共 %d 个算法；用 --describe NAME 看讲解，--bench 跑对比。" % len(rows))
    return 0


def _cmd_quality(args: argparse.Namespace) -> int:
    from .quality import main as qmain

    argv = []
    for p in args.path or []:
        argv += ["--path", p]
    if args.md:
        argv += ["--md", args.md]
    if args.json:
        argv += ["--json", args.json]
    if args.strict:
        argv.append("--strict")
    return qmain(argv)


def _add_agent_cmds(sub: Any) -> None:
    """智能体本体相关：自然语言入口、配置、列举、工作台。"""
    r = sub.add_parser("run", help="自然语言驱动：一句话跑评测（比较/压测/切片/套件/诊断/列表）")
    r.add_argument("utterance", help="自然语言指令，如「帮我比较 langgraph 和 llamaindex」")
    r.add_argument("--local-model", default=None, help="本地意图识别基座模型目录（可选）")
    r.add_argument("--local-adapter", default=None, help="LoRA 适配器目录（可选）")
    r.add_argument("--device", default="auto", help="auto/xpu/cuda/cpu")
    r.add_argument("--provider", default=None)
    r.add_argument("--model", default=None)
    cloud_g = r.add_mutually_exclusive_group()
    cloud_g.add_argument("--use-cloud", action="store_true",
                         help="强制云端大模型深度意图推理（默认即云端优先，带熔断兜底）")
    cloud_g.add_argument("--local-only", action="store_true",
                         help="强制本地启发式，零延迟不联网（离线/测试用）")
    r.add_argument("--questions", default=None, help="题集文件（每行一题，compare/press 用）")
    r.add_argument("--qps", type=float, default=None)
    r.add_argument("--duration", type=float, default=None)
    r.set_defaults(func=_cmd_run)

    c = sub.add_parser("configure", help="持久化排错云端点（配一次全局生效）")
    c.add_argument("--base-url")
    c.add_argument("--api-key")
    c.add_argument("--model")
    c.add_argument("--provider", choices=sorted(BUILTIN_ENDPOINTS),
                   default=DEFAULT_PROVIDER)
    c.add_argument("--from-env", action="store_true",
                   help="从通用 key 环境变量导入并持久化（不手动传 key）")
    c.set_defaults(func=_cmd_configure)

    d = sub.add_parser("diagnose-config", help="查看当前排错配置解析结果")
    d.set_defaults(func=_cmd_diag_config)

    l = sub.add_parser("list", help="列出套件或适配器")
    l.add_argument("what", choices=["suites", "agents"])
    l.set_defaults(func=_cmd_list)

    s = sub.add_parser("serve", help="启动本地工作台（A-Lang Studio）")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    s.set_defaults(func=_cmd_serve)


def _add_model_cmds(sub: Any) -> None:
    """小模型相关：意图识别评测、数据标注、生成代码可执行性验证。"""
    ei = sub.add_parser("eval-intent", help="用本地小模型评测意图识别（数据集指标）")
    ei.add_argument("--dataset", required=True, help="标注数据集 JSONL（含 text/label）")
    ei.add_argument("--model", required=True, help="基座模型目录（如 Qwen3-0.6B）")
    ei.add_argument("--adapter", default=None, help="LoRA 适配器目录（可选）")
    ei.add_argument("--device", default="auto", help="auto/xpu/cuda/cpu")
    ei.set_defaults(func=_cmd_eval_intent)

    li = sub.add_parser("label-intents", help="用大模型给指令打意图标签（数据标注）")
    li.add_argument("--text", nargs="+", required=True, help="待标注的指令（可多条）")
    li.add_argument("--model", default=None, help="标注用大模型（默认 deepseek-v4-pro）")
    li.set_defaults(func=_cmd_label_intents)

    vc = sub.add_parser("verify-code", help="验证代码可执行性（真跑一遍）")
    vc.add_argument("--code", default=None, help="代码文本")
    vc.add_argument("--file", default=None, help="代码文件路径")
    vc.set_defaults(func=_cmd_verify_code)


def _add_eval_cmds(sub: Any) -> None:
    """评测与运维：排行榜、套件评测、全流程、协议、算法目录、质量体检。"""
    lb = sub.add_parser("leaderboard", help="多智能体同题跑分排行榜")
    lb.add_argument("--target", action="append", required=True,
                    help="参赛者：http(s):// ALP 服务 / mock / 适配器名（可重复，至少 2 个）")
    lb.add_argument("--label", action="append", default=None,
                    help="显示名（与 --target 顺序对应）")
    lb.add_argument("--questions", default=None, help="题集文件（每行一题；默认内置 5 题）")
    lb.add_argument("--expect", default=None,
                    help='全局断言 JSON，如 {"decision":"ANSWER","no_error":true}')
    lb.add_argument("--preset", default=None,
                    help="用内置强断言预设替代 --expect：qa_grounded / qa_cited / tool_flow / structure_only")
    lb.add_argument("--qps", type=float, default=20.0, help="目标 QPS（必须 > 0）")
    lb.add_argument("--duration", type=float, default=3.0, help="限速时长（秒）")
    lb.add_argument("--concurrency", type=int, default=1)
    lb.add_argument("--out", default=None, help="导出 HTML 榜（.html）")
    lb.add_argument("--json", default=None, help="导出机器可读结果（.json）")
    lb.set_defaults(func=_cmd_leaderboard)

    ev = sub.add_parser("eval", help="跑一个评测套件（无需外置评测中心）")
    ev.add_argument("--suite", required=True, help="套件 id 或 suite.json 路径")
    ev.add_argument("--agent", default="mock", help="mock / http(s)://ALP 端点 / 适配器名")
    ev.add_argument("--out", default="runs", help="结果目录")
    ev.add_argument("--repeat", type=int, default=1, help="每条用例重复次数（测稳定性）")
    ev.add_argument("--tag", action="append", default=None, help="只跑指定标签")
    ev.add_argument("--limit", type=int, default=None)
    ev.set_defaults(func=_cmd_eval)

    pl = sub.add_parser("pipeline", help="全流程评测：大脑→工具→知识→压力→自愈→RSI")
    pl.add_argument("--agent", default="mock", help="mock / http(s)://ALP 端点")
    pl.add_argument("--qps", type=float, default=20.0)
    pl.add_argument("--duration", type=float, default=2.0)
    pl.add_argument("--concurrency", type=int, default=2)
    pl.add_argument("--rounds", type=int, default=8, help="RSI 搜索轮数")
    pl.add_argument("--stage", action="append", default=None,
                    help="只跑指定环节（可重复：brain/hands/knowledge/harness/healing/rsi）")
    pl.add_argument("--out", default="reports/pipeline")
    pl.set_defaults(func=_cmd_pipeline)

    alp = sub.add_parser("alp", help="ALP 协议：参考服务 / 一致性检查 / 规范")
    alp.add_argument("action", choices=["serve", "verify", "spec"])
    alp.add_argument("--agent", default="mock", help="serve 时的被测对象：mock / URL")
    alp.add_argument("--port", type=int, default=8800)
    alp.add_argument("--name", default="alang-alp-reference")
    alp.add_argument("--endpoint", default=None, help="verify 的目标端点")
    alp.set_defaults(func=_cmd_alp)

    ag = sub.add_parser("algos", help="算法目录：列举 / 讲解 / 横向对比")
    ag.add_argument("--category", default=None)
    ag.add_argument("--describe", default=None)
    ag.add_argument("--bench", action="store_true", help="跑一次检索算法对比")
    ag.set_defaults(func=_cmd_algos)

    asrt = sub.add_parser("assertions", help="断言强度：查看预设 / 评估一套断言能否支撑质量结论")
    asrt.add_argument("--preset", default=None,
                      help="打印某个预设的 JSON（qa_grounded / qa_cited / tool_flow / structure_only）")
    asrt.add_argument("--expect", default=None, help="评估这串断言 JSON 的强度")
    asrt.set_defaults(func=_cmd_assertions)

    q = sub.add_parser("quality", help="代码质量体检（AST 静态分析）")
    q.add_argument("--path", action="append", default=None)
    q.add_argument("--md", default=None)
    q.add_argument("--json", default=None)
    q.add_argument("--strict", action="store_true")
    q.set_defaults(func=_cmd_quality)


def build_parser() -> Any:
    """构造完整命令行解析器（按用途分三组注册，便于扩展与阅读）。"""
    p = argparse.ArgumentParser(prog="alang", description="A语言（Agent DSL）命令行")
    sub = p.add_subparsers(dest="cmd")
    _add_agent_cmds(sub)
    _add_model_cmds(sub)
    _add_eval_cmds(sub)
    return p


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
