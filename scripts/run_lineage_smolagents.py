#!/usr/bin/env python3
r"""版本谱系实验编排器：真实 GitHub 开源智能体 smolagents 四个发布版本 × 同一套题。

它做四步（全部可复现，不手写分数）:
1. 如需要，把 smolagents==<版本> 安装到隔离目录（--vendor-dir，不污染主环境）；
2. 每个版本用独立 PYTHONPATH 子进程跑固定 13 题 × repeat 次（scripts/_lineage_smolagents_worker.py）；
3. 用 A-Lang 断言引擎给每次回答打分（alang.lineage.lineage_audit，同一套 expect 不随版本改）；
4. 输出 attempts_v*.json / lineage_manifest.json / lineage.md / lineage.json。

示例（Windows PowerShell）::

    $env:DASHSCOPE_API_KEY = "sk-..."
    python scripts/run_lineage_smolagents.py --repeat 3 `
        --vendor-dir "$env:LOCALAPPDATA\DoubaoWork\smolagents_vendor" `
        --out-dir reports/lineage_smolagents_2026-12-20

注意：默认模型是 qwen-plus（中端）；需要更便宜可加 --model qwen-flash。结果只对本套题负责。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.lineage import lineage_audit, lineage_markdown  # noqa: E402

DEFAULT_VERSIONS = [
    ("v1.10.0", "2025-03-05"),
    ("v1.15.0", "2025-05-07"),
    ("v1.20.0", "2025-07-10"),
    ("v1.26.1", "2026-12-16"),
]


def _github_meta() -> tuple[dict[str, str], dict[str, str]]:
    """从 GitHub API 取 tag→commit、tag→发布日期；网络失败则返回空字典（不阻塞复现）。"""
    sha: dict[str, str] = {}
    date: dict[str, str] = {}
    try:
        tags = json.load(urllib.request.urlopen(
            "https://api.github.com/repos/huggingface/smolagents/tags?per_page=100", timeout=20))
        sha = {t["name"]: t["commit"]["sha"] for t in tags}
        rels = json.load(urllib.request.urlopen(
            "https://api.github.com/repos/huggingface/smolagents/releases?per_page=100", timeout=20))
        date = {r["tag_name"]: r["published_at"][:10] for r in rels}
    except Exception as exc:  # noqa: BLE001
        print("提示：GitHub API 获取发布元信息失败（用静态默认日期继续）：%s" % exc)
    return sha, date


def _install(vendor: Path, version: str) -> Path:
    target = vendor / ("v" + version.lstrip("v"))
    if (target / "smolagents").is_dir():
        return target
    target.mkdir(parents=True, exist_ok=True)
    print("安装 smolagents[openai]==%s → %s" % (version, target), flush=True)
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
           "--no-warn-script-location", "--target", str(target), "smolagents[openai]==%s" % version]
    subprocess.run(cmd, check=True)
    return target


def main() -> int:
    ap = argparse.ArgumentParser(description="真实 GitHub 智能体版本谱系实验（smolagents）")
    ap.add_argument("--versions", nargs="+", default=[v for v, _ in DEFAULT_VERSIONS])
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--model", default="qwen-plus")
    ap.add_argument("--suite", default=str(ROOT / "data" / "lineage_smolagents_suite.json"))
    ap.add_argument("--vendor-dir", default=os.environ.get("SMOLAGENTS_VENDOR_DIR") or str(ROOT / ".lineage_vendor"))
    ap.add_argument("--out-dir", default=str(ROOT / "reports" / "lineage_smolagents_2026-12-20"))
    ap.add_argument("--max-steps", type=int, default=8)
    ap.add_argument("--max-tokens", type=int, default=1000)
    ap.add_argument("--max-cost-increase-pct", type=float, default=10.0)
    ap.add_argument("--skip-run", action="store_true", help="不重跑模型，只用已有 attempts 重新生成 lineage 报告")
    ap.add_argument("--gate", action="store_true", help="把 lineage gate 传给 CLI/退出码")
    args = ap.parse_args()

    vendor = Path(args.vendor_dir)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sha, date = _github_meta()
    default_dates = dict(DEFAULT_VERSIONS)
    manifest_versions = []
    for tag in args.versions:
        v = tag.lstrip("v")
        if not args.skip_run:
            target = _install(vendor, v)
            env = dict(os.environ)
            env["PYTHONPATH"] = str(target) + os.pathsep + str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
            cmd = [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "_lineage_smolagents_worker.py"),
                   "--suite", args.suite, "--out", str(out / ("attempts_v%s.json" % v)),
                   "--repeat", str(args.repeat), "--model", args.model,
                   "--max-steps", str(args.max_steps), "--max-tokens", str(args.max_tokens)]
            log = out / ("run_v%s.log" % v)
            with log.open("w", encoding="utf-8", newline="\n") as fh:
                proc = subprocess.run(cmd, env=env, stdout=fh, stderr=subprocess.STDOUT)
            if proc.returncode != 0:
                print("版本 %s 运行失败（退出码 %d），日志：%s" % (tag, proc.returncode, log))
                print(log.read_text(encoding="utf-8", errors="replace")[-1200:])
                return proc.returncode
        manifest_versions.append({
            "label": tag,
            "date": date.get(tag) or default_dates.get(tag, ""),
            "commit": sha.get(tag, "")[:12],
            "attempts_file": "attempts_v%s.json" % v,
            "notes": "PyPI 安装 smolagents[openai]==%s，隔离目录，同一解释器与 %s" % (v, args.model),
        })
    manifest = {
        "schema": "alang-lineage/1.0",
        "agent": "huggingface/smolagents",
        "source": "https://github.com/huggingface/smolagents",
        "model": args.model,
        "currency": "CNY",
        "suite_file": os.path.relpath(args.suite, out).replace("\\", "/"),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "versions": manifest_versions,
    }
    (out / "lineage_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    rep = lineage_audit(manifest, manifest_path=out / "lineage_manifest.json",
                        max_cost_increase_pct=args.max_cost_increase_pct)
    md = lineage_markdown(rep)
    (out / "lineage.md").write_text(md + "\n", encoding="utf-8", newline="\n")
    (out / "lineage.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(md)
    print("报告：%s" % (out / "lineage.md"))
    if args.gate and not rep["summary"]["gate_ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
