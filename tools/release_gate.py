"""发布闸门 —— 构建出来的包，必须是源码那一份。

0.19.1 事故的根因不是代码写错，是「构建发生在改动之前」：源码已修，dist 里
躺着旧 wheel，版本号却是新的。装包的人按说明操作，测出来六条修复全不生效，
而版本号和自测结论都指向「已修复」。这类错误靠人自觉无法杜绝，只能靠一道
机械的闸门在发布前拦住。

闸门做四件事，任何一件不过就退出码 2（拒绝发布）：

  1. 同号不覆盖：dist/ 已存在同版本产物时默认拒绝，除非显式 --force
     （旧文件移入 dist/_superseded/ 留档，不删除）。
  2. 写构建标识：把 git 短 SHA 写进 alang/_buildmeta.py，包里可查。
  3. 哈希比对：解包 wheel，逐个模块与源码 sha256 对比；不一致即失败。
  4. 干净安装 + 探针：新建临时 venv，--no-index --no-deps 安装该 wheel，
     跑一组「已知修复点」探针（历史缺陷的回归集），任一条不通过即失败。

用法：
    python tools/release_gate.py            # 正常发布检查
    python tools/release_gate.py --force    # 覆盖 dist 里同版本旧产物（未发布时）
    python tools/release_gate.py --keep-venv  # 保留临时 venv 便于排查
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
BUILDMETA = ROOT / "alang" / "_buildmeta.py"

#: 构建注入文件：内容必然与「未构建的工作副本」不同，比对时豁免，另做 SHA 校验
EXEMPT = {"alang/_buildmeta.py"}

#: 装包后要跑通的探针。每一条都对应一次真实事故，不是形式检查。
PROBES = r'''
import json, random, sys, time
fails = []

def check(name, fn):
    try:
        ok, detail = fn()
    except Exception as exc:
        ok, detail = False, "%s: %s" % (type(exc).__name__, exc)
    print(("  PASS " if ok else "  FAIL ") + name + " -> " + str(detail))
    if not ok:
        fails.append(name)

import alang
EXPECT_BUILD = sys.argv[1]

def ok_handler(q, turns=None, session=None):
    return "ok:%s" % q

# P0-0 构建标识：包能自报是哪次提交
check("build_sha", lambda: (alang.__build__ == EXPECT_BUILD,
                            "alang.__build__=%s" % alang.__build__))

# 修复① register/load 后端解析（0.19.1 旧包：未知后端 'mybot'）
def probe_register():
    from alang.agent import load, mock_agent
    from alang.nl import register, unregister
    register("mybot", mock_agent(ok_handler, name="mybot"))
    try:
        got = load("mybot")
    finally:
        unregister("mybot")
    return (got.name == "mybot", "load('mybot').name=%s" % got.name)
check("register_load", probe_register)

# 修复② 自然语言评测（旧包：ModuleNotFoundError: core）
def probe_nl_eval():
    from alang.nl import run
    r = run("评测 mock 在 agent_baseline 上")
    return (hasattr(r, "passed") or hasattr(r, "cases"),
            "run() -> %s" % type(r).__name__)
check("nl_eval", probe_nl_eval)

# 修复③ benchmark 不建用不上的索引（旧包：flat-only 也构建 IVF+PQ，33002 ms）
def probe_bench():
    from alang.algos import benchmark_search
    rnd = random.Random(0)
    vecs = [[rnd.random() for _ in range(16)] for _ in range(400)]
    qs = [[rnd.random() for _ in range(16)] for _ in range(3)]
    t0 = time.perf_counter()
    benchmark_search(vecs, qs, methods=("flat",))
    dt = (time.perf_counter() - t0) * 1000
    return (dt < 2000, "%.1f ms" % dt)
check("benchmark_fast", probe_bench)

# 修复④ 「有哪些算法」判为 algos（旧包：list）
def probe_intent():
    from alang.nl import parse_intent
    it = parse_intent("有哪些算法")
    return (it.action == "algos", "action=%s" % it.action)
check("intent_algos", probe_intent)

# P0-1 trace 环形缓冲（旧包：无上限累积）
def probe_trace():
    from alang.trace import TraceRecorder
    r = TraceRecorder(max_spans=100)
    for _ in range(250):
        sp = r.start("x"); r.end(sp)
    st = r.stats()
    return (len(r._spans) == 100 and st["dropped"] == 150,
            "len=%d dropped=%d" % (len(r._spans), st["dropped"]))
check("trace_ring", probe_trace)

# P0-2 recursive 切片不丢字（旧包：720 字丢 2）
def probe_chunk():
    from alang.rag import RecursiveChunker, coverage
    text = ("衡鉴做年报事实核验。先取披露原文，再逐字段比对口径。"
            "缺失不补造，未知写 cost_unobserved。") * 20
    ch = RecursiveChunker(chunk_size=64).split(text)
    cov = coverage(text, ch)
    joined = "".join(c.text for c in ch)
    return (joined == text and cov["lost"] == 0,
            "chars=%d lost=%d" % (len(text), cov["lost"]))
check("chunk_lossless", probe_chunk)

# 修复⑤ 负 token 成本必须报错（旧包：返回负成本）
def probe_cost():
    from alang.agent import estimate_cost
    try:
        v = estimate_cost(-100, -50, model="deepseek-chat")
    except ValueError:
        return (True, "ValueError")
    return (False, "返回了 %r" % v)
check("cost_negative", probe_cost)

# 压测报告能定位错题（旧包：press_html 无题干）
def probe_press_html():
    from alang.agent import mock_agent
    from alang.press import press
    from alang.report import press_html
    a = mock_agent(lambda q, turns=None, session=None: "错", name="p")
    rep = press(a, ["第一道题干AAA", "第二道题干BBB"], qps=50, duration=0.3,
                expect={"contains": "对"})
    html = press_html(rep)
    return (("第一道题干AAA" in html) and len(html) > 5000,
            "html=%d 字，含题干=%s" % (len(html), "第一道题干AAA" in html))
check("press_html_locate", probe_press_html)

print("RESULT " + json.dumps({"ok": not fails, "fails": fails}, ensure_ascii=False))
sys.exit(0 if not fails else 2)
'''


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_sha() -> str:
    out = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=ROOT,
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit("无法读取 git HEAD：%s" % out.stderr.strip())
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                           capture_output=True, text=True).stdout.strip()
    sha = out.stdout.strip()
    return sha + ("-dirty" if dirty else "")


def read_version() -> str:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE)
    if not m:
        raise SystemExit("pyproject.toml 里找不到 version")
    return m.group(1)


def find_existing(version: str) -> list[Path]:
    return sorted(p for p in DIST.glob("*")
                  if version.replace(".", ".") in p.name
                  and (p.suffix in {".whl", ".gz"}))


def archive(paths: list[Path]) -> None:
    if not paths:
        return
    dest = DIST / "_superseded" / time.strftime("%Y%m%d-%H%M%S")
    dest.mkdir(parents=True, exist_ok=True)
    for p in paths:
        shutil.move(str(p), str(dest / p.name))
    print("  旧产物已留档：%s" % dest)


def write_buildmeta(sha: str) -> None:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    BUILDMETA.write_text(
        '"""构建标识（由 tools/release_gate.py 在打包前写入，不要手改）。"""\n\n'
        'BUILD_SHA = "%s"\nBUILT_AT = "%s"\n' % (sha, stamp),
        encoding="utf-8")
    print("  构建标识：%s @ %s" % (sha, stamp))


def find_builder() -> str:
    """找一个真的装了 `build` 的解释器。

    两个坑都在这里踩过：
    - 当前干涉解释器可能没装 build（`No module named build`）；
    - 项目根有 build/ 中间产物目录时，它会遮蔽 site-packages 里的 build 包
      （报 "build is a package and cannot be directly executed"），
      因此调用一律加 -I（隔离 cwd 与用户 site）。
    """
    cands = [sys.executable, os.environ.get("ALANG_BUILD_PY", "")]
    home = Path.home()
    cands += [str(p) for p in sorted(
        home.glob("AppData/Local/Programs/Python/Python3*/python.exe"), reverse=True)]
    cands += [str(p) for p in sorted(
        home.glob(".workbuddy/binaries/python/versions/*/python.exe"), reverse=True)]
    for exe in cands:
        if not exe or not Path(exe).exists():
            continue
        probe = subprocess.run([exe, "-I", "-m", "build", "--version"],
                               capture_output=True, text=True)
        if probe.returncode == 0:
            return exe
    raise SystemExit("找不到装有 build 包的解释器；可 pip install build "
                     "或用 ALANG_BUILD_PY 指定")


def build() -> Path:
    exe = find_builder()
    print("  构建解释器：%s" % exe)
    subprocess.run([exe, "-I", "-m", "build", "--wheel", "--sdist"],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    wheels = sorted(DIST.glob("*.whl"), key=lambda p: p.stat().st_mtime)
    if not wheels:
        raise SystemExit("构建完成但 dist/ 里没有 wheel")
    return wheels[-1]


def compare_modules(wheel: Path) -> list[str]:
    """逐个模块比对 wheel 与工作副本的 sha256，返回不一致清单。"""
    bad: list[str] = []
    with zipfile.ZipFile(wheel) as z:
        names = [n for n in z.namelist() if n.startswith("alang/") and n.endswith(".py")]
        for name in names:
            src = ROOT / name
            if not src.exists():
                bad.append("%s（源码缺失）" % name)
                continue
            if name in EXEMPT:
                continue
            if hashlib.sha256(z.read(name)).hexdigest() != sha256(src):
                bad.append(name)
        missing = {str(p.relative_to(ROOT)).replace("\\", "/")
                   for p in (ROOT / "alang").rglob("*.py")} - set(names)
    bad.extend(sorted("%s（未打进包）" % m for m in missing))
    print("  比对 %d 个模块，不一致 %d 个" % (len(names), len(bad)))
    return bad


def run_probe(wheel: Path, sha: str, keep_venv: bool) -> bool:
    tmp = Path(tempfile.mkdtemp(prefix="alang-gate-"))
    env_dir = tmp / "venv"
    print("  建临时 venv：%s" % env_dir)
    subprocess.run([sys.executable, "-m", "venv", str(env_dir)], check=True)
    py = env_dir / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    subprocess.run([str(py), "-m", "pip", "install", "--no-index", "--no-deps",
                    "--force-reinstall", "-q", str(wheel)], check=True)
    probe = tmp / "probe.py"
    probe.write_text(PROBES, encoding="utf-8")
    res = subprocess.run([str(py), str(probe), sha], capture_output=True, text=True)
    print(res.stdout.rstrip())
    if res.returncode != 0:
        print(res.stderr.rstrip()[:2000])
    if keep_venv:
        print("  venv 保留在：%s" % env_dir)
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    return res.returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="存档并覆盖 dist 里同版本旧产物")
    ap.add_argument("--keep-venv", action="store_true")
    args = ap.parse_args()

    version = read_version()
    sha = git_sha()
    print("发布闸门 · 版本 %s · 提交 %s" % (version, sha))

    existing = find_existing(version)
    if existing:
        names = ", ".join(p.name for p in existing)
        if not args.force:
            print("  FAIL 同版本产物已存在：%s" % names)
            print("       同号不同内容会让「这份 wheel 是哪一版」永久说不清。")
            print("       改版本号（0.19.x+1）后重跑；确认未发布可加 --force。")
            return 2
        print("  --force：先归档旧产物")
        archive(existing)

    write_buildmeta(sha)
    print("  构建中…")
    wheel = build()
    print("  产物：%s（%.0f KB）" % (wheel.name, wheel.stat().st_size / 1024))

    bad = compare_modules(wheel)
    if bad:
        print("  FAIL 以下模块与源码不一致：")
        for b in bad:
            print("       - %s" % b)
        return 2
    print("  PASS 哈希一致")

    if not run_probe(wheel, sha, args.keep_venv):
        print("  FAIL 装包探针未通过")
        return 2
    print("  PASS 干净安装 + 探针通过")
    print("\n闸门通过，可以发布：%s" % wheel.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
