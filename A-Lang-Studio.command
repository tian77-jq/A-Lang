#!/usr/bin/env bash
# A-Lang Studio — macOS / Linux 双击启动入口（.command 在 macOS 上可双击执行）
# 首次使用若提示权限不足：chmod +x "A-Lang-Studio.command"

cd "$(dirname "$0")" || exit 1

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for cand in python3 python py; do
    if command -v "$cand" >/dev/null 2>&1; then PY="$cand"; break; fi
  done
fi

if [ -z "$PY" ]; then
  echo "未找到 Python。请先安装 Python 3.10+：https://www.python.org/downloads/"
  read -r -p "按回车关闭…" _
  exit 1
fi

if ! "$PY" -c 'import alang' >/dev/null 2>&1; then
  echo "当前解释器（$PY）尚未安装 alang-dsl。"
  echo "请先在本目录执行：bash scripts/install.sh"
  read -r -p "按回车关闭…" _
  exit 1
fi

"$PY" -m alang.launcher
echo
echo "A-Lang Studio 已停止。"
read -r -p "按回车关闭…" _
