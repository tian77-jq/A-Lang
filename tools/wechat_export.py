#!/usr/bin/env python3
"""把 Markdown 文章导出为适合微信公众号编辑器的内联样式 HTML。

为什么需要它：
公众号编辑器对 `<style>` 标签支持有限，复制外部 HTML 时往往只剩浏览器默认样式。
这里把字号、行距、标题、引用、代码块、表格、列表全部写成 *元素内联 style*，
再生成一个「一键复制排版」按钮：复制后直接粘贴到公众号正文编辑器即可保留排版。

用法：
    python tools/wechat_export.py docs/TECH_REPORT_A_LANG.md docs/TECH_REPORT_A_LANG_wechat.html

只用标准库，不引入 markdown 依赖；支持标题、段落、加粗、行内代码、代码块、
表格、有序/无序列表、引用、分割线、Markdown 链接与 `<https://...>` 自动链接。
"""
from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

# 元素内联样式：公众号编辑器粘贴时保留概率最高，不依赖 class 或 <style>。
S: dict[str, str] = {
    "article": (
        "max-width:677px;margin:0 auto;padding:24px 20px 40px;"
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC',"
        "'Hiragino Sans GB','Microsoft YaHei',Arial,sans-serif;"
        "font-size:16px;line-height:1.8;color:#2b2b2b;letter-spacing:0.3px;"
        "word-break:break-word;"
    ),
    "p": "margin:16px 0;font-size:16px;line-height:1.8;color:#2b2b2b;",
    "subtitle": (
        "margin:10px 0 24px;font-size:15px;line-height:1.7;color:#6b7280;"
        "font-weight:500;"
    ),
    "h1": "margin:0 0 14px;font-size:24px;line-height:1.4;font-weight:700;color:#111827;",
    "h2": (
        "margin:34px 0 14px;padding-left:12px;border-left:4px solid #2563eb;"
        "font-size:20px;line-height:1.45;font-weight:700;color:#111827;"
    ),
    "h3": "margin:26px 0 12px;font-size:17px;line-height:1.5;font-weight:700;color:#1f2937;",
    "h4": "margin:22px 0 10px;font-size:16px;line-height:1.5;font-weight:700;color:#1f2937;",
    "strong": "font-weight:700;color:#111827;",
    "code": (
        "padding:2px 5px;border-radius:4px;background:#f2f3f5;color:#c7254e;"
        "font-family:SFMono-Regular,Consolas,Menlo,Monaco,'Courier New',monospace;"
        "font-size:14px;"
    ),
    "pre": (
        "margin:16px 0;padding:14px 16px;border-radius:8px;background:#0f172a;"
        "color:#e2e8f0;overflow-x:auto;font-size:13px;line-height:1.65;"
        "font-family:SFMono-Regular,Consolas,Menlo,Monaco,'Courier New',monospace;"
        "white-space:pre-wrap;word-break:break-word;"
    ),
    "pre_code": "font-family:inherit;font-size:inherit;color:inherit;background:transparent;",
    "blockquote": (
        "margin:16px 0;padding:10px 14px;border-left:3px solid #93c5fd;"
        "background:#f7f9ff;color:#374151;border-radius:0 6px 6px 0;"
    ),
    "ul": "margin:14px 0;padding-left:22px;color:#374151;",
    "ol": "margin:14px 0;padding-left:24px;color:#374151;",
    "li": "margin:8px 0;font-size:15px;line-height:1.75;color:#374151;",
    "hr": "margin:30px 0;border:none;height:1px;background:#e5e7eb;",
    "link": "color:#2563eb;text-decoration:none;border-bottom:1px solid #93c5fd;",
    "table_wrap": "margin:16px 0;overflow-x:auto;",
    "table": (
        "width:100%;border-collapse:collapse;font-size:13px;line-height:1.6;"
        "table-layout:auto;word-break:break-word;"
    ),
    "th": (
        "border:1px solid #d1d5db;padding:8px 10px;text-align:left;"
        "background:#f3f4f6;color:#111827;font-weight:700;vertical-align:top;"
    ),
    "td": (
        "border:1px solid #d1d5db;padding:8px 10px;text-align:left;"
        "background:#ffffff;color:#374151;vertical-align:top;"
    ),
}

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_UL_RE = re.compile(r"^\s*[-*+]\s+(.+)$")
_OL_RE = re.compile(r"^\s*\d+[.)]\s+(.+)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")


def _inline(text: str) -> str:
    """渲染行内 Markdown：先暂存代码/链接，避免被再加粗或转义。"""
    tokens: list[str] = []

    def stash(fragment: str) -> str:
        tokens.append(fragment)
        return f"\x00{len(tokens) - 1}\x00"

    text = re.sub(
        r"`([^`\n]+)`",
        lambda m: stash(f'<code style="{S["code"]}">{html.escape(m.group(1), quote=False)}</code>'),
        text,
    )
    text = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)\)",
        lambda m: stash(
            f'<a href="{html.escape(m.group(2), quote=True)}" style="{S["link"]}">'
            f"{html.escape(m.group(1), quote=False)}</a>"
        ),
        text,
    )
    text = re.sub(
        r"<(https?://[^>\s]+)>",
        lambda m: stash(
            f'<a href="{html.escape(m.group(1), quote=True)}" style="{S["link"]}">'
            f"{html.escape(m.group(1), quote=False)}</a>"
        ),
        text,
    )
    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", lambda m: f'<strong style="{S["strong"]}">{m.group(1)}</strong>', text)
    for idx, fragment in enumerate(tokens):
        text = text.replace(f"\x00{idx}\x00", fragment)
    return text


def _split_table_row(line: str) -> list[str]:
    """按 GFM 表格规则切分一行，保留行内代码里的 ``|`` 与转义的 ``\\|``。"""
    core = line.strip()
    if core.startswith("|"):
        core = core[1:]
    if core.endswith("|") and not core.endswith("\\|"):
        core = core[:-1]

    cells: list[str] = []
    buf: list[str] = []
    in_code = False
    i = 0
    while i < len(core):
        ch = core[i]
        if ch == "\\" and i + 1 < len(core) and core[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            buf.append(ch)
        elif ch == "|" and not in_code:
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _is_table_start(lines: list[str], i: int) -> bool:
    if i + 1 >= len(lines):
        return False
    if "|" not in lines[i] or "|" not in lines[i + 1]:
        return False
    return bool(_TABLE_SEP_RE.match(lines[i + 1]))


def _render_table(lines: list[str], i: int) -> tuple[str, int]:
    headers = _split_table_row(lines[i])
    i += 2  # 跳过表头和分隔行
    rows: list[list[str]] = []
    while i < len(lines) and "|" in lines[i] and lines[i].strip():
        rows.append(_split_table_row(lines[i]))
        i += 1
    width = max([len(headers)] + [len(row) for row in rows])
    out = [f'<section style="{S["table_wrap"]}"><table style="{S["table"]}"><thead><tr>']
    for cell in (headers + [""] * width)[:width]:
        out.append(f'<th style="{S["th"]}">{_inline(cell)}</th>')
    out.append("</tr></thead><tbody>")
    for row in rows:
        normalized = (row + [""] * width)[:width]
        out.append("<tr>")
        for cell in normalized:
            out.append(f'<td style="{S["td"]}">{_inline(cell)}</td>')
        out.append("</tr>")
    out.append("</tbody></table></section>")
    return "".join(out), i


def _render_list(lines: list[str], i: int, ordered: bool) -> tuple[str, int]:
    pattern = _OL_RE if ordered else _UL_RE
    tag = "ol" if ordered else "ul"
    items: list[str] = []
    while i < len(lines):
        m = pattern.match(lines[i])
        if not m:
            break
        items.append(m.group(1).strip())
        i += 1
    body = "".join(f'<li style="{S["li"]}">{_inline(item)}</li>' for item in items)
    return f'<{tag} style="{S[tag]}">{body}</{tag}>', i


def _render_blockquote(lines: list[str], i: int) -> tuple[str, int]:
    parts: list[str] = []
    while i < len(lines) and lines[i].lstrip().startswith(">"):
        parts.append(re.sub(r"^\s*>\s?", "", lines[i]))
        i += 1
    inner = '<br>'.join(_inline(line) for line in parts)
    block = (
        f'<blockquote style="{S["blockquote"]}"><p style="margin:0;font-size:15px;'
        f'line-height:1.75;color:#374151;">{inner}</p></blockquote>'
    )
    return block, i


def _render_code(lines: list[str], i: int) -> tuple[str, int]:
    i += 1  # 跳过开头的 ```lang
    code_lines: list[str] = []
    while i < len(lines) and not lines[i].lstrip().startswith("```"):
        code_lines.append(lines[i])
        i += 1
    if i < len(lines):
        i += 1  # 跳过结尾 ```
    code = html.escape("\n".join(code_lines), quote=False)
    return f'<pre style="{S["pre"]}"><code style="{S["pre_code"]}">{code}</code></pre>', i


def _render_paragraph(lines: list[str], i: int) -> tuple[str, int]:
    parts: list[str] = []
    while i < len(lines) and lines[i].strip():
        line = lines[i]
        if parts and (
            _HEADING_RE.match(line)
            or line.lstrip().startswith("```")
            or _HR_RE.match(line)
            or _UL_RE.match(line)
            or _OL_RE.match(line)
            or line.lstrip().startswith(">")
            or _is_table_start(lines, i)
        ):
            break
        parts.append(line.strip())
        i += 1
    text = " ".join(parts)
    return f'<p style="{S["p"]}">{_inline(text)}</p>', i


def _is_block_start(lines: list[str], i: int) -> bool:
    line = lines[i]
    return bool(
        _HEADING_RE.match(line)
        or line.lstrip().startswith("```")
        or _HR_RE.match(line)
        or _UL_RE.match(line)
        or _OL_RE.match(line)
        or line.lstrip().startswith(">")
        or _is_table_start(lines, i)
    )


def _extract_title(lines: list[str]) -> str:
    """取第一个 H1 作为浏览器标题；没有则返回默认标题。"""
    for line in lines:
        m = _HEADING_RE.match(line)
        if m and len(m.group(1)) == 1:
            return m.group(2).strip()
    return "未命名文章"


def _render_heading(line: str, strip_first_h1: bool, stripped_h1: bool) -> tuple[str | None, bool]:
    """渲染标题行；若为需剥离的首个 H1 返回 (None, True)。"""
    m = _HEADING_RE.match(line)
    if not m:
        return None, stripped_h1
    level = len(m.group(1))
    heading_text = m.group(2).strip()
    if level == 1 and strip_first_h1 and not stripped_h1:
        return None, True
    if level == 2 and heading_text.startswith("——"):
        return f'<p style="{S["subtitle"]}">{_inline(heading_text)}</p>', stripped_h1
    tag = f"h{min(level, 4)}"
    return f'<{tag} style="{S[tag]}">{_inline(heading_text)}</{tag}>', stripped_h1


def _copy_button_parts() -> tuple[str, str]:
    """返回（工具栏 HTML，一键复制脚本），供公众号导出页装配。"""
    toolbar = (
        '<div class="toolbar" style="max-width:677px;margin:0 auto;padding:16px 20px 0;'
        'display:flex;align-items:center;gap:12px;flex-wrap:wrap;">'
        '<button id="copyBtn" style="padding:8px 14px;border:1px solid #2563eb;border-radius:6px;'
        'background:#2563eb;color:#fff;font-size:14px;cursor:pointer;">一键复制排版</button>'
        '<span id="copyTip" style="font-size:13px;color:#6b7280;">复制后在公众号编辑器正文区 Ctrl+V 粘贴</span>'
        "</div>"
    )
    script = """<script>
(function () {
  var btn = document.getElementById('copyBtn');
  var tip = document.getElementById('copyTip');
  var article = document.getElementById('article');
  if (!btn || !article) return;
  btn.addEventListener('click', async function () {
    var html = article.innerHTML;
    var plain = article.innerText;
    try {
      if (window.ClipboardItem && navigator.clipboard && navigator.clipboard.write) {
        await navigator.clipboard.write([
          new ClipboardItem({
            'text/html': new Blob([html], {type: 'text/html'}),
            'text/plain': new Blob([plain], {type: 'text/plain'})
          })
        ]);
      } else {
        var range = document.createRange();
        range.selectNodeContents(article);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        document.execCommand('copy');
        sel.removeAllRanges();
      }
      btn.textContent = '已复制 ✓';
      tip.textContent = '去公众号编辑器粘贴即可';
      setTimeout(function () { btn.textContent = '一键复制排版'; }, 2500);
    } catch (err) {
      tip.textContent = '自动复制失败：请手动全选正文 Ctrl+C';
    }
  });
})();
</script>"""
    return toolbar, script


def markdown_to_wechat_html(
    markdown: str,
    *,
    title: str | None = None,
    strip_first_h1: bool = True,
    include_copy_button: bool = True,
) -> str:
    """把 Markdown 转成公众号友好的内联样式 HTML 文档。

    Args:
        markdown: Markdown 原文。
        title: 浏览器标题；省略时取第一个 H1，若没有则用「未命名文章」。
        strip_first_h1: 为 True 时移除第一个 H1（公众号标题在编辑器顶部单独填写）。
        include_copy_button: 是否在页面顶部放「一键复制排版」按钮。
    """
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    page_title = title or _extract_title(lines)

    out: list[str] = []
    i = 0
    stripped_h1 = False
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.lstrip().startswith("```"):
            chunk, i = _render_code(lines, i)
            out.append(chunk)
            continue
        if _is_table_start(lines, i):
            chunk, i = _render_table(lines, i)
            out.append(chunk)
            continue
        if _HEADING_RE.match(line):
            chunk, stripped_h1 = _render_heading(line, strip_first_h1, stripped_h1)
            if chunk:
                out.append(chunk)
            i += 1
            continue
        if _HR_RE.match(line):
            out.append(f'<hr style="{S["hr"]}">')
            i += 1
            continue
        if line.lstrip().startswith(">"):
            chunk, i = _render_blockquote(lines, i)
            out.append(chunk)
            continue
        if _UL_RE.match(line):
            chunk, i = _render_list(lines, i, ordered=False)
            out.append(chunk)
            continue
        if _OL_RE.match(line):
            chunk, i = _render_list(lines, i, ordered=True)
            out.append(chunk)
            continue
        chunk, i = _render_paragraph(lines, i)
        out.append(chunk)

    article_html = "\n".join(out)
    toolbar, script = _copy_button_parts() if include_copy_button else ("", "")

    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(page_title)}</title>\n"
        "</head>\n"
        '<body style="margin:0;padding:0;background:#ffffff;">\n'
        f"{toolbar}\n"
        f'<article id="article" style="{S["article"]}">\n{article_html}\n</article>\n'
        f"{script}\n"
        "</body>\n</html>\n"
    )


def export_wechat_html(
    markdown_path: str | Path,
    html_path: str | Path,
    *,
    title: str | None = None,
    strip_first_h1: bool = True,
    include_copy_button: bool = True,
) -> Path:
    """读取 Markdown 文件并写出公众号 HTML，返回输出路径。"""
    src = Path(markdown_path)
    dst = Path(html_path)
    md = src.read_text(encoding="utf-8")
    page = markdown_to_wechat_html(
        md,
        title=title,
        strip_first_h1=strip_first_h1,
        include_copy_button=include_copy_button,
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(page, encoding="utf-8")
    return dst


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Markdown → 微信公众号内联样式 HTML")
    p.add_argument("source", help="Markdown 源文件路径")
    p.add_argument("output", help="输出 HTML 路径")
    p.add_argument("--title", default=None, help="页面标题（默认取第一个 H1）")
    p.add_argument("--keep-h1", action="store_true", help="保留正文中的第一个 H1（默认移除，避免和公众号标题重复）")
    p.add_argument("--no-button", action="store_true", help="不生成一键复制按钮")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        out = export_wechat_html(
            args.source,
            args.output,
            title=args.title,
            strip_first_h1=not args.keep_h1,
            include_copy_button=not args.no_button,
        )
    except OSError as exc:
        print(f"wechat_export: {exc}", file=sys.stderr)
        return 2
    size_kb = out.stat().st_size / 1024
    print(f"已导出公众号 HTML：{out}（{size_kb:.1f} KB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())