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

    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
