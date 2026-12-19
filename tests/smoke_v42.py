"""微信公众号 HTML 导出回归（v0.19.10 增补，2026-12-19）。

验证 tools/wechat_export.py：
1. 默认剥离第一个 H1，但页面 <title> 使用它；
2. 标题/副标题/段落/加粗/行内代码/代码块/表格/列表/引用/链接/分割线均生成内联样式；
3. 用户文本正确 HTML 转义，不把 `<script>` 原样带入；
4. 表格列数不齐时自动补齐，不崩；
5. 一键复制按钮与 Clipboard API 脚本存在；
6. 文件导出与 CLI 入口可用；
7. 真实技术报告可导出且正文含关键章节。

跑法：python tests/smoke_v42.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from wechat_export import export_wechat_html, main as wechat_main, markdown_to_wechat_html  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


SAMPLE = """# 文章大标题

## ——副标题

## 1. 第一节

这是 **加粗** 和 `inline_code` 段落，还有 [链接](https://example.com)。

> 引用一行

- 无序一
- 无序二

1. 有序一
2. 有序二

| 列A | 列B |
|---|---|
| a1 | b1 |
| 多一列 | b2 | 多出来 |

```python
print("<hello>")
```

<https://example.com/auto>

---

<section>用户文本</section>
"""


def t_basic() -> None:
    page = markdown_to_wechat_html(SAMPLE)
    check("输出完整 HTML 文档", page.startswith("<!DOCTYPE html>") and "</html>" in page)
    check("title 取第一个 H1", "<title>文章大标题</title>" in page)
    check("正文默认剥离第一个 H1", '>文章大标题</h1>' not in page and "文章大标题" in page)
    check("副标题渲染为弱化段落", "——副标题" in page and "font-weight:500" in page)
    check("H2 带左侧色条样式", "border-left:4px solid #2563eb" in page)
    check("加粗带内联样式", "font-weight:700" in page and "<strong" in page)
    check("行内代码已渲染", "<code style=" in page and "inline_code" in page)
    check("链接已渲染", 'href="https://example.com"' in page)
    check("自动链接已渲染", 'href="https://example.com/auto"' in page)
    check("引用块已渲染", "<blockquote" in page and "引用一行" in page)
    check("无序列表已渲染", "<ul" in page and "无序一" in page and "无序二" in page)
    check("有序列表已渲染", "<ol" in page and "有序一" in page and "有序二" in page)
    check("分割线已渲染", "<hr" in page)
    check("代码块内容被转义", 'print("&lt;hello&gt;")' in page)
    check("用户 raw HTML 被转义", "&lt;section&gt;用户文本&lt;/section&gt;" in page)
    check("表格补齐列数", ">多出来</td>" in page and "<td" in page)
    check("复制按钮与 Clipboard 脚本存在", "一键复制排版" in page and "ClipboardItem" in page)
    check("文章正文包裹 article#article", 'id="article"' in page and "<article" in page)


def t_options() -> None:
    page = markdown_to_wechat_html("# T\n\n正文", strip_first_h1=False, include_copy_button=False)
    check("keep h1 时保留标题", "<h1" in page and ">T</h1>" in page)
    check("no button 时不输出复制按钮", "一键复制排版" not in page and "copyBtn" not in page)


def t_table_pipes() -> None:
    md = """| 写法 | 含义 |
|---|---|
| `a|b` | 代码里的竖线 |
| x \\| y | 转义竖线 |
"""
    page = markdown_to_wechat_html(md)
    check("表格行内代码里的竖线不切列", ">a|b</code>" in page and ">a</code>" not in page)
    check("表格转义竖线被还原", ">x | y</td>" in page)
    check("表格仍为两列", page.count("</th>") == 2 and page.count("<td") == 4)


def t_export_and_cli() -> None:
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in.md"
        dst = Path(td) / "out.html"
        src.write_text(SAMPLE, encoding="utf-8")
        out = export_wechat_html(src, dst)
        check("export_wechat_html 写出文件", out.exists() and out.stat().st_size > 500)

        dst2 = Path(td) / "sub" / "out2.html"
        rc = wechat_main([str(src), str(dst2), "--no-button"])
        check("CLI 返回 0 且自动建目录", rc == 0 and dst2.exists())

        rc_bad = wechat_main([str(Path(td) / "missing.md"), str(Path(td) / "x.html")])
        check("源文件不存在返回 2", rc_bad == 2)


def t_real_report() -> None:
    report = ROOT / "docs" / "TECH_REPORT_A_LANG.md"
    if not report.exists():
        check("技术报告文件存在", False, str(report))
        return
    page = markdown_to_wechat_html(report.read_text(encoding="utf-8"))
    check("真实报告导出成功", len(page) > 10000)
    check("真实报告标题正确", "<title>智能体评测的下一层：从一个「打分器」到一套「修改器」</title>" in page)
    check("真实报告含断言阶梯章节", "断言阶梯" in page)
    check("真实报告含表格且已渲染", "<table" in page and "L5" in page)
    check("真实报告无残留 Markdown 表格分隔行", "|---|" not in page)
    check("真实报告无残留代码围栏", "```" not in page)


def main() -> int:
    t_basic()
    t_options()
    t_table_pipes()
    t_export_and_cli()
    t_real_report()
    print()
    if FAILS:
        print(f"❌ {len(FAILS)} 项失败：")
        for f in FAILS:
            print("  -", f)
        return 1
    print("✅ 全部通过（wechat_export）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())