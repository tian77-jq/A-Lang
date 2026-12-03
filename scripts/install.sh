#!/usr/bin/env bash
# A-Lang 一键安装 / 引导脚本（macOS · Linux · WSL · Git Bash）
#
# 目标：让「拿到仓库或 Release 的人」一条命令进入可用状态，而不是先读三页文档。
# 策略：尽量不猜——找不到 Python 就明确报错并给下载地址；装不上就按
#       「默认源 → 官方源 → 本地 wheel → 源码目录」四级回退，并如实打印每一步结果。
#
# 用法：
#   bash install.sh                # 安装/升级并校验
#   bash install.sh --studio       # 安装后直接启动工作台
#   bash install.sh --verify-only  # 只检查环境与是否已安装
#   bash install.sh --offline      # 只用本地 wheel / 源码目录，不联网
#
# 可用环境变量：
#   PYTHON=/path/to/python   指定解释器（默认自动探测 py/python3/python）

set -u

PKG="alang-dsl"
IMPORT_NAME="alang"
MIN_MAJOR=3
MIN_MINOR=10
WANT_STUDIO=0
VERIFY_ONLY=0
OFFLINE=0

for arg in "$@"; do
  case "$arg" in
    --studio|--start) WANT_STUDIO=1 ;;
    --verify-only)    VERIFY_ONLY=1 ;;
    --offline)        OFFLINE=1 ;;
    -h|--help)
      sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *)
      echo "未知参数：$arg（可用：--studio / --verify-only / --offline）" >&2
      exit 2 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." 2>/dev/null && pwd || printf '%s' "$SCRIPT_DIR")"

# 仅在交互终端上色，重定向/日志里不输出转义码
if [ -t 1 ]; then C_OK=$'\033[32m'; C_WARN=$'\033[33m'; C_ERR=$'\033[31m'; C_OFF=$'\033[0m';
else C_OK=; C_WARN=; C_ERR=; C_OFF=; fi

log()  { printf '%s\n' "$*"; }
ok()   { printf '  %s✓%s %s\n' "$C_OK" "$C_OFF" "$*"; }
warn() { printf '  %s!%s %s\n' "$C_WARN" "$C_OFF" "$*"; }
die()  { printf '  %s✗%s %s\n' "$C_ERR" "$C_OFF" "$*" >&2; exit 1; }

# ---------- 1. 定位 Python ----------
find_python() {
  if [ -n "${PYTHON:-}" ]; then
    if "$PYTHON" -c 'import sys' >/dev/null 2>&1; then printf '%s' "$PYTHON"; return 0; fi
    return 1
  fi
  for cand in python3 python py; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys' >/dev/null 2>&1; then
      printf '%s' "$cand"; return 0
    fi
  done
  return 1
}

log "A-Lang 安装引导"
log "----------------------------------------"

PY="$(find_python)" || die "未找到可用的 Python。请先安装 Python ${MIN_MAJOR}.${MIN_MINOR}+：https://www.python.org/downloads/"
ok "解释器：$PY（$("$PY" -c 'import platform;print(platform.python_version())')）"

"$PY" - "$MIN_MAJOR" "$MIN_MINOR" <<'PYEOF' || die "Python 版本过低，需要 ${MIN_MAJOR}.${MIN_MINOR}+。请升级后重试。"
import sys
major, minor = int(sys.argv[1]), int(sys.argv[2])
if sys.version_info < (major, minor):
    print("  当前 %s，要求 %d.%d+" % (sys.version.split()[0], major, minor), file=sys.stderr)
    raise SystemExit(1)
PYEOF
ok "版本检查通过"

# ---------- 2. 是否已安装 ----------
probe_installed() {
  "$PY" -c "
import sys
try:
    import ${IMPORT_NAME} as m
except Exception:
    sys.exit(1)
print(getattr(m, '__version__', 'unknown'))
" 2>/dev/null
}

CURRENT="$(probe_installed || true)"
if [ -n "$CURRENT" ]; then
  ok "已安装 $IMPORT_NAME 版本 $CURRENT"
else
  warn "尚未安装 $IMPORT_NAME"
fi

if [ "$VERIFY_ONLY" -eq 1 ]; then
  if [ -n "$CURRENT" ]; then
    log ""
    log "环境可用。启动工作台：$PY -m ${IMPORT_NAME} serve   （或 alang-studio）"
    exit 0
  fi
  log ""
  log "仅检查模式：环境就绪但未安装，去掉 --verify-only 即可安装。"
  exit 0
fi

# ---------- 3. 安装（四级回退） ----------
try_install() {
  local desc="$1"; shift
  log "  → $desc"
  if "$PY" -m pip install --disable-pip-version-check "$@" "$PKG" >/tmp/alang_pip.log 2>&1; then
    return 0
  fi
  # 双保险：部分环境拒绝写入系统 site-packages，退回用户目录
  if "$PY" -m pip install --disable-pip-version-check --user "$@" "$PKG" >>/tmp/alang_pip.log 2>&1; then
    return 0
  fi
  return 1
}

installed=0
if [ "$OFFLINE" -eq 0 ]; then
  if try_install "从默认源安装" --upgrade; then installed=1
  elif try_install "默认源失败，改用官方 PyPI" --upgrade -i https://pypi.org/simple; then installed=1
  fi
fi

if [ "$installed" -eq 0 ]; then
  wheel="$(ls "$SCRIPT_DIR"/${IMPORT_NAME}_dsl-*.whl "$REPO_DIR"/dist/${IMPORT_NAME}_dsl-*.whl 2>/dev/null | sort -V | tail -1 || true)"
  if [ -n "$wheel" ]; then
    log "  → 离线安装本地 wheel：$(basename "$wheel")"
    "$PY" -m pip install --disable-pip-version-check --upgrade "$wheel" >/tmp/alang_pip.log 2>&1 && installed=1
  fi
fi

if [ "$installed" -eq 0 ] && [ -f "$REPO_DIR/pyproject.toml" ]; then
  log "  → 从源码目录可编辑安装"
  "$PY" -m pip install --disable-pip-version-check -e "$REPO_DIR" >/tmp/alang_pip.log 2>&1 && installed=1
fi

if [ "$installed" -eq 0 ]; then
  log ""
  warn "安装未成功。pip 最后 12 行日志："
  tail -12 /tmp/alang_pip.log 2>/dev/null | sed 's/^/    /'
  die "请检查网络/镜像后重试；离线环境可把 wheel 放到本脚本同目录再执行 bash install.sh --offline"
fi

# ---------- 4. 校验 ----------
NEW_VERSION="$(probe_installed || true)"
if [ -z "$NEW_VERSION" ]; then
  die "安装命令已执行，但 import ${IMPORT_NAME} 仍失败——请检查是否装到了另一个解释器。"
fi
ok "安装完成：$IMPORT_NAME $NEW_VERSION"

"$PY" -c "
import ${IMPORT_NAME} as m
from ${IMPORT_NAME} import press, compare, diagnose, Leaderboard
print('  ✓ 核心 API 可用：press / compare / diagnose / Leaderboard')
" || die "核心 API 导入失败，安装包可能不完整。"

log ""
log "下一步："
log "  $PY -m ${IMPORT_NAME} serve        # 启动本地工作台（A-Lang Studio）"
log "  $PY -m ${IMPORT_NAME} --help       # 查看全部命令"
log "  文档：https://github.com/tian77-jq/A-Lang"

if [ "$WANT_STUDIO" -eq 1 ]; then
  log ""
  log "正在启动工作台…"
  exec "$PY" -m ${IMPORT_NAME}.launcher
fi
