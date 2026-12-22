#!/usr/bin/env python3
"""A-Lang 文章发布前自检（纯标准库）。

用法：
    python tools/content/article_check.py docs/platform_drafts/xxx.md
    python tools/content/article_check.py docs/platform_drafts/xxx.md --platform xiaohongshu
    python tools/content/article_check.py docs/platform_drafts/*.md

规则来自 2026-12-22 全平台数据复盘（CSDN 846/945 = 89.5%）：
标题要“反常识失败 + 具体数字 + 真实实验”；开头先给结论/数字；
正文有真实证据与边界；末尾有仓库/安装/CTA。退出码 0 通过，1 有 FAIL。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

MIN_CHARS = {"csdn": 1200, "zhihu": 1000, "wechat": 700, "xiaohongshu": 150}
TITLE_CONFLICT = re.compile(
    r"假|错|不敢|翻车|过拟合|为什么|只有|却|反而|不是|别再|坑|真相|"
    r"100 分|96 分|0\.|失败|退化|泡沫|虚报|骗"
)
CONCLUSION = re.compile(r"结论|先说|实测|本文|不是|其实|为什么|只有|却|反而")
EVIDENCE = re.compile(r"实验|实测|运行|通过率|测试|span|数据|样本|结果|case|失败")
BOUNDARY = re.compile(r"边界|局限|样本|不能外推|仅|未|不足|注意|不等于|只测|别把")
PROTOCOL = re.compile(r"\b(ALP|A2P|AER)\b")


def chinese_chars(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def check_file(path: Path, platform: str) -> int:
    if not path.is_file():
        print("[FAIL] 文件不存在：%s" % path)
        return 1
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    title = next((ln[2:].strip() for ln in lines if ln.startswith("# ")), "")
    body = text[len(title) + 2:] if title else text
    ch = chinese_chars(text)
    head = re.sub(r"\s+", " ", body[:700])
    results: list[tuple[str, str, str]] = []

    def add(level: str, name: str, detail: str) -> None:
        results.append((level, name, detail))

    # 1) 标题
    if not title:
        add("FAIL", "标题存在", "缺少 `# 标题`")
    else:
        if not (re.search(r"\d", title) or TITLE_CONFLICT.search(title)):
            add("FAIL", "标题有数字/冲突", "标题=%r" % title)
        else:
            add("PASS", "标题有数字/冲突", title[:60])
        if PROTOCOL.search(title):
            add("WARN", "标题不用协议缩写开头", "检测到 ALP/A2P/AER，建议放副标题/正文")

    # 2) 开头结论
    if not re.search(r"\d", head):
        add("FAIL", "开头有具体数字", "前 700 字未发现数字")
    elif not CONCLUSION.search(head):
        add("FAIL", "开头先给结论/冲突", "前 700 字未发现结论/冲突信号")
    else:
        add("PASS", "开头先给结论与数字", "前 700 字")

    # 3) 篇幅
    need = MIN_CHARS.get(platform, 1200)
    if ch < need:
        add("FAIL", "篇幅足够（%s >= %d 汉字）" % (platform, need), "当前=%d 汉字" % ch)
    else:
        add("PASS", "篇幅足够", "%d 汉字（%s 要求 >=%d）" % (ch, platform, need))

    # 4) 真实证据
    if EVIDENCE.search(text) and len(re.findall(r"\d+(?:\.\d+)?%?", text)) >= 5:
        add("PASS", "有真实证据与数据", "检测到实验/测试/数字")
    else:
        add("FAIL", "有真实证据与数据", "需要具体实验/运行/测试数字")

    # 5) 边界
    if BOUNDARY.search(text):
        add("PASS", "写清边界/局限", "检测到边界表述")
    else:
        add("FAIL", "写清边界/局限", "需要说明样本/未覆盖/不能外推")

    # 6) 复现与链接
    if "github.com/tian77-jq/A-Lang" in text:
        add("PASS", "包含 GitHub 仓库链接", "github.com/tian77-jq/A-Lang")
    else:
        add("FAIL", "包含 GitHub 仓库链接", "缺少仓库链接")
    if "pip install" in text or re.search(r"\balang\s+\w+", text):
        add("PASS", "包含安装/运行命令", "pip install 或 alang 命令")
    else:
        add("WARN", "包含安装/运行命令", "建议给出 30 秒复现命令")

    # 7) CTA
    if re.search(r"Star|star|Issues|Discussions", text):
        add("PASS", "包含 CTA", "Star / Issue / Discussions")
    else:
        add("FAIL", "包含 CTA", "缺少 Star / Issue / Discussions")

    # 8) 协议缩写位置
    m = PROTOCOL.search(head)
    if m:
        add("WARN", "协议缩写不要过早出现", "前 700 字出现 %s；先用人话解释问题" % m.group(1))

    print("\n== %s（%s）==" % (path.as_posix(), platform))
    print("汉字数：%d　｜　标题：%s" % (ch, title or "（无）"))
    for level, name, detail in results:
        print("[%s] %s%s" % (level, name, (" — " + detail) if detail else ""))
    fails = sum(1 for x in results if x[0] == "FAIL")
    warns = sum(1 for x in results if x[0] == "WARN")
    passes = sum(1 for x in results if x[0] == "PASS")
    print("结果：PASS=%d WARN=%d FAIL=%d" % (passes, warns, fails))
    return 1 if fails else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+", help="Markdown 文章路径")
    ap.add_argument("--platform", choices=sorted(MIN_CHARS), default="csdn")
    args = ap.parse_args(argv)
    code = 0
    for f in args.files:
        p = Path(f)
        if not p.is_absolute():
            p = (Path.cwd() / p).resolve()
            if not p.exists():
                p = (ROOT / f).resolve()
        code = max(code, check_file(p, args.platform))
    return code


if __name__ == "__main__":
    sys.exit(main())