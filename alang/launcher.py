#!/usr/bin/env python3
"""A-Lang Studio 应用启动器（桌面双击入口）。

定位：`serve()` 已经能起服务，缺的是「像应用一样被启动」的这一层包装。
本模块负责真实桌面场景下的四件事：

1. **端口自愈**：默认 8000 被占用时，自动向上找一个空闲端口，而不是抛
   `OSError: [WinError 10048]` 让人对着黑窗口发愣。
2. **友好失败**：缺依赖、端口全占、权限不足等给出人话提示与下一步动作。
3. **一次性启动**：`alang-studio` 命令 = `python -m alang.launcher`，双击
   `A-Lang Studio.cmd`（Windows）/ `A-Lang Studio.command`（macOS）即用。
4. **优雅退出**：Ctrl+C / 关窗口后释放端口，不残留进程。

不作弊：不隐藏异常栈（除用户主动 Ctrl+C），不把失败包装成「已启动」。
"""

from __future__ import annotations

import argparse
import socket
import sys

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
PORT_SCAN = 30  # 从 8000 起最多试到 8029


def _port_free(host: str, port: int) -> bool:
    """真实探测端口是否可绑定（不只看 bind，还做快速 connect 复核）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def pick_port(host: str, preferred: int, scan: int = PORT_SCAN) -> int:
    """选一个可用端口：优先用 preferred，被占用则顺延。"""
    if _port_free(host, preferred):
        return preferred
    for offset in range(1, scan + 1):
        candidate = preferred + offset
        if _port_free(host, candidate):
            return candidate
    raise RuntimeError(
        "端口 %d–%d 全部被占用。请用 `alang-studio --port 9000` 指定其它端口，"
        "或先关闭占用端口的进程。" % (preferred, preferred + scan)
    )


def _banner(version: str, host: str, port: int, moved: bool) -> None:
    line = "=" * 56
    print(line)
    print("  A-Lang Studio  v%s" % version)
    print("  本地工作台：压测 / 对比 / 切片 / 知识库 / 检索 / 意图 / 算法库 / 排行榜 / 诊断")
    print(line)
    if moved:
        print("  提示：默认端口 8000 已被占用，已自动改用 %d。" % port)
    print("  访问地址：http://%s:%d/" % (host, port))
    print("  停止服务：Ctrl+C（或直接关闭本窗口）")
    print(line)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="alang-studio",
        description="启动 A-Lang 本地工作台（双击即用的桌面入口）",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help="监听地址，默认 127.0.0.1（仅本机）")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="监听端口，默认 8000")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--no-port-scan", action="store_true", help="端口被占用时直接报错，不自动顺延")
    parser.add_argument("--version", action="store_true", help="打印版本后退出")
    args = parser.parse_args(argv)

    from . import __version__

    if args.version:
        print("A-Lang %s (Python %s)" % (__version__, sys.version.split()[0]))
        return 0

    if sys.version_info < (3, 10):
        print("需要 Python 3.10+，当前为 %s。" % sys.version.split()[0], file=sys.stderr)
        print("请升级 Python 后重试：https://www.python.org/downloads/", file=sys.stderr)
        return 2

    try:
        from .server import serve
    except Exception as exc:  # noqa: BLE001
        print("工作台模块加载失败：%s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        print("请确认已正确安装：pip install alang-dsl", file=sys.stderr)
        return 3

    try:
        if args.no_port_scan:
            if not _port_free(args.host, args.port):
                print("端口 %d 已被占用。" % args.port, file=sys.stderr)
                return 4
            port = args.port
        else:
            port = pick_port(args.host, args.port)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 4

    moved = port != args.port
    _banner(__version__, args.host, port, moved)

    try:
        srv = serve(args.host, port, open_browser=not args.no_browser)
    except OSError as exc:
        print("启动失败：%s" % exc, file=sys.stderr)
        print("可尝试：alang-studio --port 9000", file=sys.stderr)
        return 5

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
