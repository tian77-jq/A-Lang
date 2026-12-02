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
"""
from __future__ import annotations

import argparse
import sys

from .config import (BUILTIN_ENDPOINTS, DEFAULT_PROVIDER, configure_diagnose,
                     load_config, persist_from_env, resolve_diagnose)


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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="alang", description="A语言（Agent DSL）命令行")
    sub = p.add_subparsers(dest="cmd")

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

    lb = sub.add_parser("leaderboard", help="多智能体同题跑分排行榜")
    lb.add_argument("--target", action="append", required=True,
                    help="参赛者：http(s):// ALP 服务 / mock / 适配器名（可重复，至少 2 个）")
    lb.add_argument("--label", action="append", default=None,
                    help="显示名（与 --target 顺序对应）")
    lb.add_argument("--questions", default=None, help="题集文件（每行一题；默认内置 5 题）")
    lb.add_argument("--expect", default=None,
                    help='全局断言 JSON，如 {"decision":"ANSWER","no_error":true}')
    lb.add_argument("--qps", type=float, default=20.0, help="目标 QPS（必须 > 0）")
    lb.add_argument("--duration", type=float, default=3.0, help="限速时长（秒）")
    lb.add_argument("--concurrency", type=int, default=1)
    lb.add_argument("--out", default=None, help="导出 HTML 榜（.html）")
    lb.add_argument("--json", default=None, help="导出机器可读结果（.json）")
    lb.set_defaults(func=_cmd_leaderboard)

    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
