"""A语言 CLI —— `python -m alang <命令>`。

当前命令：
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
"""
from __future__ import annotations

import argparse
import sys

from .config import (BUILTIN_ENDPOINTS, DEFAULT_PROVIDER, configure_diagnose,
                     load_config, persist_from_env, resolve_diagnose)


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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="alang", description="A语言（Agent DSL）命令行")
    sub = p.add_subparsers(dest="cmd")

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

    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
