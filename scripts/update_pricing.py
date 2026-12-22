#!/usr/bin/env python3
"""定时抓取官方模型价格并更新 `alang/pricing_catalog.json`。

固定来源（只抓官方页面，不抓聚合站/二手博客）：

- OpenAI: https://developers.openai.com/zh-Hans/api/docs/pricing?latest-pricing=flex
- Anthropic: https://claude.com/pricing（公开定价页，页面有 Fable/Opus/Sonnet/Haiku 四档）
  备用：https://platform.claude.com/docs/en/about-claude/pricing

用法（在仓库根目录）::

    python scripts/update_pricing.py --source all
    python scripts/update_pricing.py --source openai --dry-run
    python scripts/update_pricing.py --source anthropic --input pricing_page.md

行为约定：
- 网络失败 / 页面改版导致一个模型都解析不出时，**不覆盖**原有目录，返回非 0；
- 解析成功才原子写入 JSON；新增模型直接出现在 `alang cost --list-models` 里；
- 支持 `--input` 解析本地快照（离线/测试）；`--dry-run` 只打印变更不写文件。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import html
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.pricing_store import (CATALOG_SCHEMA, DEFAULT_FX_USD_CNY,  # noqa: E402
                                 build_entry, load_catalog, save_catalog)

DEFAULT_CATALOG = ROOT / "alang" / "pricing_catalog.json"

SOURCES = {
    "openai": {
        "urls": [
            "https://developers.openai.com/zh-Hans/api/docs/pricing?latest-pricing=flex",
            "https://developers.openai.com/api/docs/pricing",
        ],
        "parser": "parse_openai",
    },
    "anthropic": {
        "urls": [
            "https://claude.com/pricing",
            "https://platform.claude.com/docs/en/about-claude/pricing?lang=en-US",
            "https://platform.claude.com/docs/en/about-claude/pricing",
        ],
        "parser": "parse_anthropic",
    },
}


# ---------------------------------------------------------------------------
# 页面文本归一化
# ---------------------------------------------------------------------------
def _html_to_lines(text: str) -> list[str]:
    """把 HTML 或 Markdown 页面归一成按行文本；保留 `|` 分隔的表格单元格。"""
    s = text or ""
    # <link ... text="Claude Opus 5.6" /> 这类自定义标签先保留 text 内容
    s = re.sub(r"<link\b[^>]*\btext=[\"']([^\"']+)[\"'][^>]*/?>",
               lambda m: m.group(1), s, flags=re.I)
    s = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", s, flags=re.I | re.S)
    s = re.sub(r"</\s*(tr|li|p|div|h[1-6])\s*>", "\n", s, flags=re.I)
    s = re.sub(r"</\s*(td|th)\s*>", " | ", s, flags=re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    # 保留换行：先把已有换行占位，再剥标签
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = s.replace("\\$", "$").replace("&dollar;", "$")
    lines: list[str] = []
    for raw in s.splitlines():
        line = re.sub(r"[ \t]+", " ", raw).strip()
        if line:
            lines.append(line)
    return lines


def _dollar_amounts(s: str) -> list[float]:
    s = s.replace("\\$", "$")
    out: list[float] = []
    for m in re.finditer(r"\$\s*([0-9]+(?:\.[0-9]+)?)", s):
        try:
            out.append(float(m.group(1)))
        except ValueError:
            pass
    return out


def _first_amount(s: str) -> float | None:
    vals = _dollar_amounts(s)
    return vals[0] if vals else None


def _second_amount(s: str) -> float | None:
    vals = _dollar_amounts(s)
    return vals[1] if len(vals) >= 2 else None


# ---------------------------------------------------------------------------
# OpenAI 定价页解析
# ---------------------------------------------------------------------------
_OPENAI_SKIP = re.compile(
    r"(音频|audio|realtime|transcribe|speech|tts|embedding|image|law|healthcare|"
    r"computer[- ]use|视频|video)", re.I)
_OPENAI_MODEL_RE = re.compile(r"\bgpt-[0-9][a-z0-9.\-]*", re.I)


def parse_openai(text: str, url: str = "") -> dict[str, dict]:
    """从 OpenAI 定价页文本解析文本模型标准价（USD）。

    兼容两类布局：
    - Markdown/文本表格：`| gpt-6.3-astra | 短 $8 长 $16 | 短 $40 长 $60 | 短 $0.4 长 $0.8 |`
    - 纯文本行：`gpt-4o-mini $0.15 $0.60 $0.075`
    """
    lines = _html_to_lines(text)
    threshold = 272_000
    joined = "\n".join(lines)
    m = re.search(r"272[,，]?000", joined)
    if m:
        threshold = 272_000
    out: dict[str, dict] = {}
    section = "standard"

    for line in lines:
        low = line.lower()
        if "$" not in line and not re.search(r"gpt-[0-9]", low):
            if re.search(r"(批处理|batch|弹性|flex|快速|fast|超快速|priority|standard|标准)", low):
                if re.search(r"(快速|fast|超快速|priority|批处理|batch|弹性|flex)", low):
                    section = "nonstandard"
                elif re.search(r"(标准|standard)", low):
                    section = "standard"
            continue
        names = [n.lower().rstrip(".,;:") for n in _OPENAI_MODEL_RE.findall(line)]
        if not names:
            continue
        if _OPENAI_SKIP.search(line) or section == "nonstandard":
            continue
        name = names[0]
        if name in out:
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        in_price = out_price = cached = None
        long_in = long_out = long_cached = None
        if len(cells) >= 4:
            # 按列解析：输入 / 输出 / 缓存输入；每格可能是「短 $x 长 $y」
            in_price = _first_amount(cells[1])
            out_price = _first_amount(cells[2])
            cached = _first_amount(cells[3]) if len(cells) >= 4 else None
            long_in = _second_amount(cells[1])
            long_out = _second_amount(cells[2])
            long_cached = _second_amount(cells[3]) if len(cells) >= 4 else None
        else:
            vals = _dollar_amounts(line)
            if len(vals) >= 2:
                # 纯文本可能是「短/长」序列，也可能是输入/输出/缓存三列
                if re.search(r"(短|long|长)", line, re.I) and len(vals) >= 6:
                    in_price, long_in = vals[0], vals[1]
                    out_price, long_out = vals[2], vals[3]
                    cached, long_cached = vals[4], vals[5]
                else:
                    in_price, out_price = vals[0], vals[1]
                    cached = vals[2] if len(vals) >= 3 else None
        if in_price is None or out_price is None:
            continue
        if in_price < 0 or out_price < 0:
            continue
        rec: dict = {"input_usd": in_price, "output_usd": out_price}
        if cached is not None:
            rec["cached_input_usd"] = cached
        if long_in is not None and long_out is not None:
            rec["long_context_usd"] = {
                "threshold": threshold,
                "input": long_in,
                "output": long_out,
            }
            if long_cached is not None:
                rec["long_context_usd"]["cached_input"] = long_cached
        out[name] = rec
    return out


# ---------------------------------------------------------------------------
# Anthropic (Claude) 定价页解析
# ---------------------------------------------------------------------------
_CLAUDE_MODEL_RE = re.compile(r"Claude\s+([A-Za-z]+)\s+([0-9]+(?:\.[0-9]+)?)", re.I)


def _claude_slug(family: str, version: str) -> str:
    return "claude-%s-%s" % (family.lower(), version)


def _parse_claude_pricing_cards(text: str) -> dict[str, dict]:
    """解析 https://claude.com/pricing 的卡片式模型价格表。

    片段结构（每个模型一块）::

        Opus 5.6
        Daily driver for complex coding and enterprise work
        Prompt caching
        Read
        $0.20 / MTok
        Write
        $5 / MTok
        Input
        $4 / MTok
        Output
        $20 / MTok

    Haiku 5.5 在同一个字段里会给出 ≤100K / >100K 两档；前者作为基础价，
    后者写入 long_context_usd（threshold=100000）。
    """
    lines = _html_to_lines(text)
    header = re.compile(r"^(Fable|Opus|Sonnet|Haiku)\s+([0-9]+(?:\.[0-9]+)?)$")
    starts = [(i, m.group(1), m.group(2)) for i, ln in enumerate(lines)
              for m in [header.match(ln)] if m]
    out: dict[str, dict] = {}
    for idx, (start, family, version) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else min(len(lines), start + 80)
        block = lines[start:end]
        key_pos: dict[str, list[int]] = {}
        for j, ln in enumerate(block):
            if ln in ("Read", "Write", "Input", "Output"):
                key_pos.setdefault(ln, []).append(j)
        if "Input" not in key_pos or "Output" not in key_pos:
            continue

        def amounts_after(key: str) -> list[float]:
            # 一个字段可能在 ≤100K / >100K 两个档位里各出现一次（例如 Haiku 的
            # Read：第一段后面紧跟 Write，第二段才是 >100K 的缓存命中价）。
            vals: list[float] = []
            for start in key_pos.get(key, []):
                j = start + 1
                while j < len(block):
                    ln = block[j]
                    if ln in ("Read", "Write", "Input", "Output", "Prompt caching"):
                        break
                    vals.extend(_dollar_amounts(ln))
                    j += 1
            return vals

        ins = amounts_after("Input")
        outs = amounts_after("Output")
        if not ins or not outs:
            continue
        rec: dict = {"input_usd": ins[0], "output_usd": outs[0]}
        if "Read" in key_pos:
            reads = amounts_after("Read")
            if reads:
                rec["cached_input_usd"] = reads[0]
        else:
            reads = []
        if len(ins) >= 2 and len(outs) >= 2 and len(reads) >= 2:
            rec["long_context_usd"] = {
                "threshold": 100_000,
                "input": ins[1],
                "output": outs[1],
                "cached_input": reads[1],
            }
        out[_claude_slug(family, version)] = rec
    return out


def parse_anthropic(text: str, url: str = "") -> dict[str, dict]:
    """从 Claude 定价页解析标准输入/输出/缓存命中价（USD / MTok）。

    兼容两种官方页面：
    1. platform.claude.com/docs 的 Markdown/表格；
    2. claude.com/pricing 的卡片式布局（Haiku 的 ≤100K/>100K 分档）。
    """
    cards = _parse_claude_pricing_cards(text)
    if cards:
        return cards
    s = "\n".join(_html_to_lines(text))
    matches = list(_CLAUDE_MODEL_RE.finditer(s))
    out: dict[str, dict] = {}
    for i, m in enumerate(matches):
        family, version = m.group(1), m.group(2)
        name = _claude_slug(family, version)
        if name in out:
            continue
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(s)
        # 只看模型名后面的一小段，避免把下一模型或后面章节的价格吃进来
        window = s[start:min(end, start + 900)]
        # 截断到行分隔明显的下一节标题（若有）
        head = re.split(r"\n#{2,}\s", window, maxsplit=1)[0]
        amounts: list[float] = []
        # 优先匹配 `$4 / MTok` 形式；退化为裸美元数字
        for am in re.finditer(r"\$\s*([0-9]+(?:\.[0-9]+)?)\s*(?:/\s*MTok)?", head):
            try:
                amounts.append(float(am.group(1)))
            except ValueError:
                pass
        if len(amounts) < 2:
            continue
        # 只取基础行：优先在第一个换行/分号前的连续金额；若一行有 5 个，取前 5
        # 对 Haiku 5.5 这类「≤100k / >100k」双行，取第一个（≤100k 标准）即可
        base: list[float] = []
        for ln in head.splitlines():
            vals = _dollar_amounts(ln)
            if len(vals) >= 2:
                base = vals
                break
        if base:
            amounts = base
        if len(amounts) < 2:
            continue
        rec: dict = {"input_usd": amounts[0], "output_usd": amounts[1]}
        if len(amounts) >= 5:
            rec["cached_input_usd"] = amounts[4]
        out[name] = rec
    return out


def parse_source(source: str, text: str, url: str = "") -> dict[str, dict]:
    if source == "openai":
        return parse_openai(text, url)
    if source == "anthropic":
        return parse_anthropic(text, url)
    raise ValueError("未知价格来源 %r（支持 openai / anthropic）" % source)


# ---------------------------------------------------------------------------
# 抓取 & 更新
# ---------------------------------------------------------------------------
def fetch_text(url: str, timeout: float = 20.0,
               user_agent: str = "A-Lang-PricingBot/1.0") -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": user_agent,
        "Accept": "text/html,text/markdown,text/plain;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "identity",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def _same_price(a: dict | None, b: dict) -> bool:
    if not isinstance(a, dict):
        return False
    keys = ("input_usd", "output_usd", "cached_input_usd", "long_context")
    return all(a.get(k) == b.get(k) for k in keys)


def merge_models(catalog: dict, source: str, models: dict[str, dict],
                 *, url: str, fx: float, now: str
                 ) -> tuple[dict, list[str], list[str], list[str]]:
    """把一次解析结果并入目录；返回 (added, updated, unchanged)。"""
    cat = dict(catalog or {})
    cat.setdefault("schema", CATALOG_SCHEMA)
    cat["fx_usd_cny"] = fx
    cat["updated_at"] = now
    cat_models = dict(cat.get("models") or {})
    sources = dict(cat.get("sources") or {})
    added: list[str] = []
    updated: list[str] = []
    unchanged: list[str] = []
    for name, raw in sorted(models.items()):
        entry = build_entry(
            source=source, source_url=url, fx=fx, fetched_at=now,
            input_usd=raw["input_usd"], output_usd=raw["output_usd"],
            cached_input_usd=raw.get("cached_input_usd"),
            long_context_usd=raw.get("long_context_usd"),
        )
        old = cat_models.get(name)
        if old is None:
            added.append(name)
        elif _same_price(old, entry):
            unchanged.append(name)
            # 价格没变也刷新 fetched_at/source，便于审计抓取时间
        else:
            updated.append(name)
        cat_models[name] = entry
    sources[source] = {"url": url, "fetched_at": now, "model_count": len(models)}
    cat["models"] = cat_models
    cat["sources"] = sources
    return cat, added, updated, unchanged


def _infer_source_from_input(path: str, text: str) -> str:
    name = Path(path).name.lower()
    if "claude" in name or "anthropic" in name:
        return "anthropic"
    if "openai" in name or "gpt" in name:
        return "openai"
    if re.search(r"Claude\s+\w+\s+\d", text):
        return "anthropic"
    return "openai"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="抓取官方模型价格并更新 alang/pricing_catalog.json")
    ap.add_argument("--source", choices=["all", "openai", "anthropic"], default="all")
    ap.add_argument("--input", default=None, help="本地页面快照文件（离线解析，不走网络）")
    ap.add_argument("--url", default=None, help="覆盖官方定价 URL（仅单来源）")
    ap.add_argument("--catalog", default=str(DEFAULT_CATALOG), help="价格目录 JSON 路径")
    ap.add_argument("--fx", type=float, default=None, help="USD→CNY 汇率（默认读目录或 7.1）")
    ap.add_argument("--timeout", type=float, default=20.0)
    ap.add_argument("--dry-run", action="store_true", help="只打印变更，不写文件")
    ap.add_argument("--allow-partial", action="store_true",
                    help="多个来源时，只要有一个来源成功就返回 0（用于定时任务）")
    ap.add_argument("--json", action="store_true", help="输出 JSON 摘要")
    args = ap.parse_args(argv)

    old_catalog = load_catalog(args.catalog)
    fx = args.fx
    if fx is None:
        try:
            fx = float(old_catalog.get("fx_usd_cny") or DEFAULT_FX_USD_CNY)
        except (TypeError, ValueError):
            fx = DEFAULT_FX_USD_CNY
    if fx <= 0:
        print("汇率必须 > 0", file=sys.stderr)
        return 2
    now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()

    requested = ["openai", "anthropic"] if args.source == "all" else [args.source]
    if args.input and args.source == "all":
        try:
            text = Path(args.input).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print("读取快照失败：%s" % exc, file=sys.stderr)
            return 2
        requested = [_infer_source_from_input(args.input, text)]
        inputs = {requested[0]: text}
    elif args.input:
        try:
            inputs = {requested[0]: Path(args.input).read_text(encoding="utf-8", errors="replace")}
        except OSError as exc:
            print("读取快照失败：%s" % exc, file=sys.stderr)
            return 2
    else:
        inputs = {}

    catalog = old_catalog
    summary: dict[str, object] = {"sources": {}, "errors": []}
    failures = 0
    for source in requested:
        cfg = SOURCES[source]
        urls = [args.url] if args.url else list(cfg["urls"])
        text = inputs.get(source)
        used_url = urls[0] if urls else ""
        parsed: dict[str, dict] = {}
        if text is None:
            errs: list[str] = []
            for url in urls:
                try:
                    candidate = fetch_text(url, timeout=args.timeout)
                except Exception as exc:  # noqa: BLE001 - 网络异常统一降级并报告
                    errs.append("%s: %s" % (url, exc))
                    continue
                try:
                    parsed_candidate = parse_source(source, candidate, url)
                except Exception as exc:  # noqa: BLE001
                    errs.append("%s: parse: %s" % (url, exc))
                    continue
                if parsed_candidate:
                    text = candidate
                    used_url = url
                    parsed = parsed_candidate
                    break
                errs.append("%s: 页面可读但没有解析出模型价格（可能改版、返回验证页或地区受限）" % url)
            if not parsed:
                failures += 1
                summary["errors"].append({
                    "source": source,
                    "error": "；".join(errs) if errs else "fetch failed",
                })
                continue
        else:
            if args.url:
                used_url = args.url
            try:
                parsed = parse_source(source, text, used_url)
            except Exception as exc:  # noqa: BLE001
                failures += 1
                summary["errors"].append({"source": source, "error": "parse: %s" % exc})
                continue
            if not parsed:
                failures += 1
                summary["errors"].append({
                    "source": source,
                    "error": "页面可读但没有解析出模型价格（可能改版或返回了验证页）",
                })
                continue
        catalog, added, updated, unchanged = merge_models(
            catalog, source, parsed, url=used_url, fx=fx, now=now)
        summary["sources"][source] = {
            "url": used_url, "models": len(parsed), "added": added,
            "updated": updated, "unchanged": unchanged,
        }

    if not summary["sources"]:
        print(json.dumps(summary, ensure_ascii=False, indent=2) if args.json else
              "未更新任何来源：\n" + json.dumps(summary["errors"], ensure_ascii=False, indent=2),
              file=sys.stderr)
        return 2

    if args.dry_run:
        if args.json:
            print(json.dumps({"dry_run": True, **summary}, ensure_ascii=False, indent=2))
        else:
            print("DRY-RUN（未写入 %s）：" % args.catalog)
            for src, info in summary["sources"].items():
                print("  %s: %d 个模型，新增 %s，更新 %s，未变 %s"
                      % (src, info["models"], info["added"] or "—",
                         info["updated"] or "—", info["unchanged"] or "—"))
            for err in summary["errors"]:
                print("  [失败] %s: %s" % (err["source"], err["error"]))
        return 0 if (failures == 0 or (args.allow_partial and summary["sources"])) else 1

    try:
        save_catalog(catalog, args.catalog)
    except OSError as exc:
        print("写入价格目录失败：%s" % exc, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"catalog": args.catalog, **summary}, ensure_ascii=False, indent=2))
    else:
        print("已更新 %s（%s，fx=%.4f）" % (args.catalog, now, fx))
        for src, info in summary["sources"].items():
            print("  %s: %d 个模型，新增 %s，更新 %s，未变 %s"
                  % (src, info["models"], info["added"] or "—",
                     info["updated"] or "—", info["unchanged"] or "—"))
        for err in summary["errors"]:
            print("  [失败] %s: %s" % (err["source"], err["error"]))
    return 0 if (failures == 0 or (args.allow_partial and summary["sources"])) else 1


if __name__ == "__main__":
    raise SystemExit(main())