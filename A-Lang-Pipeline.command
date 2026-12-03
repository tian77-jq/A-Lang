#!/usr/bin/env bash
# A-Lang 全流程评测 — macOS / Linux 双击启动入口
# 首次使用若提示权限不足：chmod +x "A-Lang-Pipeline.command"

cd "$(dirname "$0")" || exit 1

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1; then PY="$cand"; break; fi
  done
fi
if [ -z "$PY" ]; then
  echo "未找到 Python。请先安装 Python 3.10+：https://www.python.org/downloads/"
  read -r -p "按回车关闭…" _
  exit 1
fi
if ! "$PY" -c 'import alang' >/dev/null 2>&1; then
  echo "未安装 alang。请先执行：pip install alang-dsl（或在源码目录运行）"
  read -r -p "按回车关闭…" _
  exit 1
fi

OUT="reports/pipeline"
"$PY" -m alang pipeline --agent mock --qps 20 --duration 2 --out "$OUT"
echo
echo "报告目录：$(pwd)/$OUT"
latest=$(ls -t "$OUT"/pipeline-*.md 2>/dev/null | head -n 1)
if [ -n "$latest" ]; then
  echo "正在打开：$latest"
  if command -v open >/dev/null 2>&1; then open "$latest"
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$latest"
  fi
fi
read -r -p "按回车关闭…" _
