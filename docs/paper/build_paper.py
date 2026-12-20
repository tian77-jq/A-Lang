#!/usr/bin/env python3
"""Build the A-Lang preprint landing page and PDF from paper.md.

The generated HTML includes Highwire Press citation meta tags so search engines
and scholarly crawlers can discover the self-archived preprint.
"""
from __future__ import annotations

import html
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
MD_PATH = HERE / "paper.md"
HTML_PATH = HERE / "index.html"
PDF_PATH = HERE / "paper.pdf"

TITLE_ZH = "智能体评测的下一层：从一个「打分器」到一套「修改器」"
TITLE_EN = "Beyond a Scorer: A-Lang, a Zero-Dependency Python DSL for Actionable LLM-Agent Evaluation"
AUTHOR_ZH = "田德盛"
AUTHOR_EN = "Desheng Tian"
DATE_ISO = "2026-12-20"
PUBLIC_BASE = "https://tian77-jq.github.io/A-Lang/paper/"
ABSTRACT_ZH = (
    "现有智能体评测工具大多停留在「给出分数」，但分数既可能被弱断言透支，也无法直接转化为工程改动。"
    "本文介绍 A-Lang（alang-dsl）0.19.10 的设计思想与实现：用零第三方依赖的 Python 内嵌 DSL "
    "统一评测、压测、诊断、知识库调参、架构评审和可观测性体检，把评测的交付物从分数变成可执行的优化建议；"
    "并通过 L0–L5 断言阶梯、Agent Zoo 判据校验、trace 可观测性以及业务/产品评审，说明如何让评测结论"
    "可解释、可复算、可落地。Rev. 2 进一步把视角从单体 Agent 扩展到多智能体组织，结合 ORGWorld、"
    "Cooperation Bench、TeamBench 与「多智能体稀释专家」等实证结果，提出角色边界、信息流（问/等/告知）、"
    "团队净增益与确定性治理四类组织级检查，并直接接入架构评审与踩坑库。"
)

CSS = r"""
:root {
  --ink: #172033;
  --muted: #5b6476;
  --line: #dbe2ee;
  --accent: #1f5eff;
  --soft: #f4f7fc;
}
* { box-sizing: border-box; }
html { background: #e9eef6; }
body {
  margin: 0;
  color: var(--ink);
  background: #e9eef6;
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", SimSun, Georgia, serif;
  font-size: 15.5px;
  line-height: 1.85;
}
.paper-shell {
  max-width: 900px;
  margin: 28px auto;
  padding: 52px 64px 60px;
  background: #fff;
  border: 1px solid #e4eaf4;
  box-shadow: 0 18px 55px rgba(19, 42, 82, .10);
}
.brandbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 18px;
  margin-bottom: 30px;
  border-bottom: 2px solid var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
  font-size: 13px;
  color: var(--muted);
}
.brandbar a { color: var(--ink); text-decoration: none; font-weight: 700; }
.brandbar .actions { display: flex; gap: 12px; align-items: center; }
.btn {
  display: inline-block;
  padding: 7px 13px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: #fff;
  color: var(--ink) !important;
  font-weight: 650;
}
.btn-primary { background: var(--accent); border-color: var(--accent); color: #fff !important; }
h1, h2, h3, h4 {
  font-family: "Noto Sans SC", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, sans-serif;
  color: #111a2c;
  line-height: 1.35;
  page-break-after: avoid;
}
h1 { font-size: 30px; margin: 0 0 8px; letter-spacing: -.02em; }
h1 + h2 {
  font-size: 16px;
  font-weight: 500;
  color: var(--muted);
  margin: 0 0 6px;
  border: 0;
  padding: 0;
}
h1 + h2 + h3 {
  font-size: 13.5px;
  font-weight: 500;
  color: var(--muted);
  margin: 0 0 22px;
}
h2 {
  font-size: 21px;
  margin: 40px 0 14px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--line);
}
h3 { font-size: 17px; margin: 28px 0 10px; }
h4 { font-size: 15.5px; margin: 22px 0 8px; }
p { margin: 0 0 13px; text-align: justify; }
a { color: #1247c9; text-decoration: none; }
a:hover { text-decoration: underline; }
strong { color: #0f1b35; }
hr { border: 0; border-top: 1px solid var(--line); margin: 28px 0; }
blockquote {
  margin: 18px 0;
  padding: 12px 16px;
  border-left: 4px solid var(--accent);
  background: var(--soft);
  color: #344057;
}
blockquote p { margin: 0; }
code {
  font-family: "JetBrains Mono", "SFMono-Regular", Consolas, monospace;
  font-size: .9em;
  background: #f1f4fa;
  border: 1px solid #e2e8f3;
  border-radius: 4px;
  padding: 1px 4px;
}
pre {
  background: #101827;
  color: #e7edf8;
  border-radius: 10px;
  padding: 16px 18px;
  overflow-x: auto;
  font-size: 12.5px;
  line-height: 1.65;
  page-break-inside: avoid;
}
pre code { background: transparent; border: 0; padding: 0; color: inherit; font-size: inherit; }
table {
  width: 100%;
  border-collapse: collapse;
  margin: 16px 0 22px;
  font-size: 13.5px;
  line-height: 1.65;
  page-break-inside: avoid;
}
th, td { border: 1px solid var(--line); padding: 8px 10px; text-align: left; vertical-align: top; }
th { background: #eef3fb; font-family: "Microsoft YaHei", sans-serif; }
tr:nth-child(even) td { background: #fafcff; }
ul, ol { padding-left: 1.55em; margin: 8px 0 15px; }
li { margin: 4px 0; }
.footer-note {
  margin-top: 42px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
  font-size: 12.5px;
}
.citation {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
  font-size: 12.5px;
  line-height: 1.65;
  background: #f7f9fc;
  border: 1px solid var(--line);
  padding: 12px 14px;
  border-radius: 8px;
  word-break: break-word;
}
@page { size: A4; margin: 17mm 18mm 18mm; }
@media print {
  html, body { background: #fff !important; }
  body { font-size: 10.2pt; line-height: 1.7; }
  .paper-shell {
    max-width: none;
    margin: 0;
    padding: 0;
    border: 0;
    box-shadow: none;
  }
  .brandbar .actions { display: none; }
  h1 { font-size: 21pt; }
  h1 + h2 { font-size: 11pt; margin-bottom: 3pt; }
  h1 + h2 + h3 { font-size: 9.5pt; margin-bottom: 14pt; }
  h2 { font-size: 14.5pt; margin-top: 24pt; }
  h3 { font-size: 12pt; }
  a { color: #1247c9; }
  pre { white-space: pre-wrap; font-size: 8.3pt; }
  table { font-size: 8.8pt; }
  .footer-note { display: none; }
}
@media (max-width: 700px) {
  .paper-shell { margin: 0; padding: 28px 20px 40px; border-left: 0; border-right: 0; }
  .brandbar { align-items: flex-start; flex-direction: column; }
  h1 { font-size: 25px; }
  h2 { font-size: 19px; }
  table { display: block; overflow-x: auto; }
}
"""


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def render_body(md_text: str) -> str:
    return markdown.markdown(
        md_text,
        extensions=["tables", "fenced_code", "sane_lists"],
        output_format="html5",
    )


def build_html(md_text: str) -> str:
    body = render_body(md_text)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(TITLE_ZH)} · A-Lang 预印本</title>
<meta name="description" content="{esc(ABSTRACT_ZH)}">
<meta name="author" content="{esc(AUTHOR_EN)}">
<meta name="keywords" content="智能体评测, Python 内嵌 DSL, 断言阶梯, 可观测性, LLM agent evaluation, A-Lang, alang-dsl">
<link rel="canonical" href="{PUBLIC_BASE}">
<meta property="og:type" content="article">
<meta property="og:title" content="{esc(TITLE_ZH)}">
<meta property="og:description" content="{esc(ABSTRACT_ZH[:160])}">
<meta property="og:url" content="{PUBLIC_BASE}">
<meta property="og:image" content="https://tian77-jq.github.io/A-Lang/assets/og-card.jpg">
<meta name="twitter:card" content="summary_large_image">
<!-- Highwire Press citation metadata for Google Scholar / academic crawlers -->
<meta name="citation_title" content="{esc(TITLE_ZH)}">
<meta name="citation_title" lang="en" content="{esc(TITLE_EN)}">
<meta name="citation_author" content="{esc(AUTHOR_EN)}">
<meta name="citation_publication_date" content="{DATE_ISO.replace('-', '/')}">
<meta name="citation_online_date" content="{DATE_ISO.replace('-', '/')}">
<meta name="citation_technical_report_institution" content="A-Lang Open Source Project">
<meta name="citation_technical_report_number" content="A-Lang-TR-2026-01">
<meta name="citation_doi" content="10.5281/zenodo.25436066">
<meta name="citation_language" content="zh-CN">
<meta name="citation_abstract_html_url" content="{PUBLIC_BASE}">
<meta name="citation_pdf_url" content="{PUBLIC_BASE}paper.pdf">
<meta name="citation_fulltext_html_url" content="{PUBLIC_BASE}">
<meta name="citation_keywords" content="agent evaluation; Python-embedded DSL; assertion ladder; observability; retrieval tuning; organizational evaluation">
<style>{CSS}</style>
</head>
<body>
<article class="paper-shell">
  <div class="brandbar">
    <a href="../">← A-Lang 官网</a>
    <div class="actions">
      <a class="btn btn-primary" href="paper.pdf">下载 PDF</a>
      <a class="btn" href="https://github.com/tian77-jq/A-Lang/blob/main/docs/paper/paper.md">Markdown 源稿</a>
      <a class="btn" href="https://github.com/tian77-jq/A-Lang">GitHub</a>
    </div>
  </div>
  {body}
  <div class="footer-note">
    <p><strong>如何引用（BibTeX）</strong></p>
    <div class="citation">
      @techreport{{tian2026alang,<br>
      &nbsp;&nbsp;title = {{{esc(TITLE_ZH)}}},<br>
      &nbsp;&nbsp;author = {{Tian, Desheng}},<br>
      &nbsp;&nbsp;institution = {{A-Lang Open Source Project}},<br>
      &nbsp;&nbsp;type = {{Technical Report / Preprint}},<br>
      &nbsp;&nbsp;number = {{A-Lang-TR-2026-01}},<br>
      &nbsp;&nbsp;year = {{2026}},<br>
      &nbsp;&nbsp;month = {{dec}},<br>
      &nbsp;&nbsp;note = {{Version 0.19.10 + organizational-review extension (Rev. 2); not peer-reviewed}},<br>
      &nbsp;&nbsp;url = {{{PUBLIC_BASE}}},<br>
      &nbsp;&nbsp;doi = {{10.5281/zenodo.25436066}}
      }}
    </div>
    <p>本页为 A-Lang 自存档预印本。正式发表状态：未投稿 / 未同行评审。</p>
  </div>
</article>
</body>
</html>
"""


def find_chrome() -> Path | None:
    for p in (
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ):
        if p.exists():
            return p
    return None


def build_pdf(html_path: Path, pdf_path: Path) -> bool:
    chrome = find_chrome()
    if not chrome:
        print("Chrome/Edge not found; skipped PDF generation", file=sys.stderr)
        return False
    profile = Path(tempfile.mkdtemp(prefix="alang-paper-chrome-"))
    cmd = [
        str(chrome),
        "--headless=new",
        "--disable-gpu",
        "--no-pdf-header-footer",
        "--no-sandbox",
        "--allow-file-access-from-files",
        f"--user-data-dir={profile}",
        f"--print-to-pdf={pdf_path}",
        html_path.as_uri(),
    ]
    print("Running:", " ".join(cmd[:5]), "...")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    if r.returncode != 0:
        print(r.stdout[-1500:], file=sys.stderr)
        print(r.stderr[-1500:], file=sys.stderr)
        return False
    return pdf_path.exists() and pdf_path.stat().st_size > 10000


def main() -> int:
    md_text = MD_PATH.read_text(encoding="utf-8")
    html_text = build_html(md_text)
    HTML_PATH.write_text(html_text, encoding="utf-8")
    print(f"Wrote {HTML_PATH} ({len(html_text)} chars)")
    ok = "--no-pdf" not in sys.argv and build_pdf(HTML_PATH, PDF_PATH)
    print("PDF:", "ok" if ok else "skipped/failed", PDF_PATH if PDF_PATH.exists() else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())