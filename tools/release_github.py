#!/usr/bin/env python3
"""把 dist/ 下的构建产物发布为 GitHub Release（含安装包附件）。

为什么需要它：PyPI 只是分发渠道之一。GitHub 上的 Release 才是「项目主页 →
下载安装包」的完整闭环，且支持离线 / 内网环境直接 `pip install <url>` 安装。

用法：
    python tools/release_github.py --tag v0.17.2 --notes-file docs/RELEASE_NOTES_v0.17.2.md
    python tools/release_github.py --tag v0.17.2 --draft        # 先草稿，人工确认后再发布

设计要点：
- 纯标准库，不依赖 PyGithub / requests。
- token 从本机 git 凭据读取（`git credential fill`），不在命令行或日志中出现明文。
- 幂等：Release 已存在则复用；同名附件已存在则跳过，不报错。
- 任一资源失败会明确抛出，不静默吞掉。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"


def _token_from_git() -> str:
    """从本机 git 凭据取 GitHub token（不打印、不落盘）。"""
    env_tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if env_tok:
        return env_tok.strip()
    proc = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        capture_output=True,
        text=True,
        timeout=30,
    )
    for line in (proc.stdout or "").splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("未取到 GitHub 凭据：请先 git push 一次或设置 GITHUB_TOKEN")


def _request(method: str, url: str, token: str, payload=None, raw: bytes | None = None,
             content_type: str = "application/json", timeout: int = 120):
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "alang-release/1.0",
    }
    data = None
    if raw is not None:
        headers["Content-Type"] = content_type
        data = raw
    elif payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        return json.loads(body) if body else {}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _default_notes(tag: str, files: list[Path]) -> str:
    lines = [
        "## 安装",
        "",
        "```bash",
        "# 方式一：PyPI",
        "pip install alang-dsl",
        "",
        "# 方式二：本 Release 的 wheel（离线 / 内网可用）",
        "pip install %s/releases/download/%s/%s" % (
            "https://github.com/%s" % REPO, tag, files[0].name if files else "<wheel>"),
        "```",
        "",
        "## 校验",
        "",
        "```bash",
        "python -c \"import alang; print(alang.__version__)\"",
        "```",
        "",
        "## 附件 SHA256",
        "",
        "| 文件 | SHA256 |",
        "|---|---|",
    ]
    for f in files:
        lines.append("| `%s` | `%s` |" % (f.name, _sha256(f)))
    return "\n".join(lines)


REPO = "tian77-jq/A-Lang"


def main() -> int:
    global REPO
    ap = argparse.ArgumentParser(description="发布 GitHub Release 并上传 dist 产物")
    ap.add_argument("--repo", default=REPO, help="owner/repo，默认 tian77-jq/A-Lang")
    ap.add_argument("--tag", required=True, help="已存在的 tag，例如 v0.17.2")
    ap.add_argument("--name", default=None, help="Release 标题，默认取 tag")
    ap.add_argument("--notes-file", default=None, help="发布说明 Markdown 文件")
    ap.add_argument("--dist", default="dist", help="产物目录，默认 dist")
    ap.add_argument("--pattern", default=None, help="只上传匹配前缀的文件，如 alang_dsl-0.17.2")
    ap.add_argument("--draft", action="store_true", help="创建为草稿")
    ap.add_argument("--prerelease", action="store_true", help="标记为预发布")
    args = ap.parse_args()

    REPO = args.repo
    tag = args.tag
    token = _token_from_git()

    dist = Path(args.dist)
    if not dist.is_dir():
        raise SystemExit("产物目录不存在：%s（先运行 python -m build）" % dist)
    files = sorted(p for p in dist.iterdir() if p.is_file())
    if args.pattern:
        files = [p for p in files if p.name.startswith(args.pattern)]
    if not files:
        raise SystemExit("没有可上传的产物文件")

    body = Path(args.notes_file).read_text(encoding="utf-8") if args.notes_file \
        else _default_notes(tag, files)

    # 1) 取或建 Release（幂等）
    try:
        rel = _request("GET", "%s/repos/%s/releases/tags/%s" % (API, REPO, tag), token)
        print("Release 已存在，复用：%s" % rel["html_url"])
        if body:
            rel = _request("PATCH", "%s/repos/%s/releases/%d" % (API, REPO, rel["id"]),
                           token, {"body": body})
            print("发布说明已更新")
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        rel = _request("POST", "%s/repos/%s/releases" % (API, REPO), token, {
            "tag_name": tag,
            "name": args.name or tag,
            "body": body,
            "draft": bool(args.draft),
            "prerelease": bool(args.prerelease),
        })
        print("Release 已创建：%s" % rel["html_url"])

    # 2) 上传附件（跳过已存在）
    existing = {a["name"] for a in rel.get("assets", [])}
    for f in files:
        if f.name in existing:
            print("  已存在，跳过：%s" % f.name)
            continue
        url = "%s/repos/%s/releases/%d/assets?name=%s" % (UPLOADS, REPO, rel["id"], f.name)
        asset = _request("POST", url, token, raw=f.read_bytes(),
                         content_type="application/octet-stream", timeout=600)
        print("  已上传：%-42s %d bytes" % (asset["name"], asset["size"]))

    # 3) 汇总
    final = _request("GET", "%s/repos/%s/releases/tags/%s" % (API, REPO, tag), token)
    print("\nRelease 状态：%s | 附件 %d 个" % (final.get("html_url"), len(final.get("assets", []))))
    for a in final.get("assets", []):
        print("  - %s (%d bytes) -> %s" % (a["name"], a["size"], a["browser_download_url"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
