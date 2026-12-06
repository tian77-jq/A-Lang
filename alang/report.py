"""评测报告导出（report）—— 把任意评测结果渲染成一份「能直接发给别人看」的 HTML。

为什么要有它：
- press / compare / intent / trust / exec 的结果对象各说各话，Markdown 能贴群里，
  但给非技术同事（或客户）看，还是需要一份带卡片、带条形图、能打印的单页 HTML。
- 纯标准库、零依赖、单文件自包含（CSS 内联、无 CDN、无 JS），发给谁都能打开。

用法：

    from alang import press, report_html, write_html

    rep = press(agent, questions, qps=20, duration=3)
    write_html(rep, "press.html")            # 自动按类型分派
    html = report_html(rep)                  # 只要字符串也行

支持：PressReport / CompareReport / IntentEvalReport / trust_report(dict) / ExecReport。
"""
from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path
from typing import Any

_CSS = """
:root{--fg:#1f2328;--muted:#636c76;--line:#d8dee4;--bg:#fff;--soft:#f6f8fa;
--ok:#1a7f37;--warn:#9a6700;--bad:#cf222e;--accent:#0969da;--bar:#2da44e}
*{box-sizing:border-box}
body{margin:0;padding:40px 24px 64px;background:var(--bg);color:var(--fg);
font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",
"Hiragino Sans GB","Microsoft YaHei",sans-serif;-webkit-font-smoothing:antialiased}
.wrap{max-width:1000px;margin:0 auto}
h1{font-size:26px;margin:0 0 6px;letter-spacing:-.3px}
.sub{color:var(--muted);font-size:13px;margin-bottom:28px}
h2{font-size:16px;margin:34px 0 12px;padding-bottom:8px;border-bottom:1px solid var(--line)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0 6px}
.card{background:var(--soft);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card .k{font-size:12px;color:var(--muted);margin-bottom:4px}
.card .v{font-size:22px;font-weight:600;letter-spacing:-.5px;font-variant-numeric:tabular-nums}
.card .v small{font-size:12px;font-weight:400;color:var(--muted);margin-left:3px}
table{width:100%;border-collapse:collapse;margin:10px 0 4px;font-size:13.5px}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line);
font-variant-numeric:tabular-nums}
th{font-size:12px;color:var(--muted);font-weight:600;background:var(--soft);
border-top:1px solid var(--line)}
tr:last-child td{border-bottom:1px solid var(--line)}
td.num,th.num{text-align:right}
.bar{position:relative;height:8px;border-radius:4px;background:#eaeef2;min-width:90px}
.bar>i{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:var(--bar)}
.barwrap{display:flex;align-items:center;gap:10px}
.barwrap span{font-size:12.5px;color:var(--muted);min-width:52px;text-align:right;
font-variant-numeric:tabular-nums}
.tag{display:inline-block;padding:1px 7px;border-radius:999px;font-size:11.5px;
border:1px solid var(--line);color:var(--muted);margin-right:4px;background:#fff}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}
.winner{margin:18px 0 4px;padding:13px 16px;border:1px solid #b7e0c3;background:#e8f6ec;
border-radius:10px;font-size:14.5px}
.note{margin-top:12px;padding:12px 15px;border-left:3px solid var(--accent);
background:var(--soft);border-radius:0 8px 8px 0;font-size:13px;color:#3d444d}
.foot{margin-top:40px;padding-top:14px;border-top:1px solid var(--line);
color:var(--muted);font-size:12px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
pre{margin:0;background:var(--soft);border:1px solid var(--line);border-radius:8px;
padding:12px;overflow:auto;font-size:12.5px;line-height:1.5;
font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:pre-wrap}
@media print{body{padding:0}.card,table{break-inside:avoid}}
"""


# --------------------------------------------------------------------------
# 基础构件
# --------------------------------------------------------------------------
def esc(value: Any) -> str:
    """HTML 转义（后端名、模型输出都可能带尖括号）。"""
    return html.escape("" if value is None else str(value), quote=True)


def _num(value: Any, digits: int = 2, suffix: str = "") -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        s = ("%%.%df" % digits) % value
        return s + suffix
    return esc(value)


def _clip(text: Any, limit: int) -> str:
    """截断过长文本（题干可能上千字），保留可辨识的开头。"""
    s = "" if text is None else str(text)
    return s if len(s) <= limit else s[:limit - 1] + "…"


def _cards(items: list[tuple[str, str]]) -> str:
    body = "".join('<div class="card"><div class="k">%s</div><div class="v">%s</div></div>'
                   % (esc(k), v) for k, v in items)
    return '<div class="cards">%s</div>' % body


def _table(headers: list[str], rows: list[list[str]], *, num_cols: set[int] | None = None) -> str:
    num_cols = num_cols or set()
    head = "".join('<th%s>%s</th>' % (' class="num"' if i in num_cols else "", esc(h))
                   for i, h in enumerate(headers))
    body = []
    for r in rows:
        tds = "".join('<td%s>%s</td>' % (' class="num"' if i in num_cols else "", c)
                      for i, c in enumerate(r))
        body.append("<tr>%s</tr>" % tds)
    return "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (head, "".join(body))


def _bar(ratio: float, label: str | None = None, *, tone: str = "ok") -> str:
    """纯 CSS 条形图：ratio 0~1，超出即截断（不骗人，标签仍显示真值）。"""
    pct = max(0.0, min(1.0, float(ratio or 0.0))) * 100
    color = {"ok": "var(--ok)", "warn": "var(--warn)", "bad": "var(--bad)"}.get(tone, "var(--ok)")
    text = label if label is not None else "%.1f%%" % pct
    return ('<div class="barwrap"><div class="bar"><i style="width:%.1f%%;background:%s"></i></div>'
            '<span>%s</span></div>' % (pct, color, esc(text)))


def _tone(ratio: float | None) -> str:
    if ratio is None:
        return "ok"
    return "ok" if ratio >= 0.9 else ("warn" if ratio >= 0.6 else "bad")


def _page(title: str, subtitle: str, sections: list[str], footer_note: str = "") -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    return """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s</title><style>%s</style></head>
<body><div class="wrap">
<h1>%s</h1><div class="sub">%s</div>
%s
<div class="foot"><span>A语言 · A-Lang（alang-dsl）评测报告</span><span>生成于 %s</span></div>
%s
</div></body></html>""" % (esc(title), _CSS, esc(title), esc(subtitle),
                           "\n".join(sections), now,
                           ('<div class="note">%s</div>' % esc(footer_note)) if footer_note else "")


# --------------------------------------------------------------------------
# 五类报告
# --------------------------------------------------------------------------
def _failure_block(rep: Any) -> str:
    """失败样例节：只有聚合通过率时，报告无法回答「哪道题挂了」。"""
    items = getattr(rep, "failures", None) or []
    if not items:
        return ""
    rows = [[str(i + 1), esc(_clip(f.get("question", ""), 80)),
             esc(f.get("reason", "")), esc(f.get("error", "") or "-")]
            for i, f in enumerate(items)]
    return ("<h2>失败样例</h2>" + _table(["#", "题干", "失败断言", "错误"], rows)
            + '<div class="note">仅列前 %d 条失败请求；通过率按全部请求统计。</div>'
            % len(items))


def press_html(rep: Any, title: str | None = None) -> str:
    """压测报告（PressReport）。"""
    total = getattr(rep, "total", 0) or 0
    err_rate = getattr(rep, "error_rate", 0.0)
    pass_rate = getattr(rep, "pass_rate", None)
    cards = [
        ("请求总数", esc(total)),
        ("实际 QPS", _num(getattr(rep, "actual_qps", None), 2)),
        ("平均延迟", _num(getattr(rep, "mean_ms", None), 1) + " <small>ms</small>"),
        ("P95 延迟", _num(getattr(rep, "p95_ms", None), 1) + " <small>ms</small>"),
        ("最大延迟", _num(getattr(rep, "max_ms", None), 1) + " <small>ms</small>"),
        ("错误率", _num(err_rate * 100, 1) + " <small>%</small>"),
    ]
    if pass_rate is not None:
        cards.append(("断言通过率", _num(pass_rate * 100, 1) + " <small>%</small>"))

    rows = [
        ["请求总数", esc(total)],
        ["耗时", _num(getattr(rep, "duration_s", None), 2) + " s"],
        ["实际 QPS", _num(getattr(rep, "actual_qps", None), 2)],
        ["平均 / P50 / P95 / 最大延迟（ms）", "%s / %s / %s / %s" % (
            _num(getattr(rep, "mean_ms", None), 1), _num(getattr(rep, "p50_ms", None), 1),
            _num(getattr(rep, "p95_ms", None), 1), _num(getattr(rep, "max_ms", None), 1))],
        ["错误数 / 错误率", "%d / %s" % (getattr(rep, "errors", 0) or 0,
                                      _num(err_rate * 100, 2) + " %")],
    ]
    tokens_in = getattr(rep, "total_input_tokens", 0) or 0
    tokens_out = getattr(rep, "total_output_tokens", 0) or 0
    if tokens_in or tokens_out:
        rows.append(["Token（输入/输出/合计）", "%d / %d / %d" % (tokens_in, tokens_out, tokens_in + tokens_out)])
    cost = getattr(rep, "total_cost", None)
    if cost is not None:
        rows.append(["总成本（估算）", "¥ %.4f" % cost])
    ttft = getattr(rep, "avg_ttft_ms", 0.0) or 0.0
    if getattr(rep, "ttft_ms", None):
        rows.append(["平均首 token 延迟（TTFT）", "%.1f ms" % ttft])
    if pass_rate is not None:
        rows.append(["断言通过", "%d / %d（%s）" % (getattr(rep, "passed", 0) or 0, total,
                                              _num(pass_rate * 100, 1) + " %")])

    sections = [_cards(cards),
                "<h2>指标明细</h2>" + _table(["指标", "值"], rows),
                "<h2>通过率</h2>" + _bar(pass_rate if pass_rate is not None else 0.0,
                                        label=("%.1f%%" % (pass_rate * 100)) if pass_rate is not None else "未设断言",
                                        tone=_tone(pass_rate)),
                _failure_block(rep)]
    notes = getattr(rep, "notes", None) or []
    if notes:
        sections.append('<div class="note">%s</div>' % esc("；".join(str(n) for n in notes)))

    name = getattr(rep, "agent", "agent")
    return _page(title or "压测报告 · %s" % name,
                 "后端：%s" % name, sections,
                 footer_note="延迟为端到端实测；QPS 由令牌桶限速器控制，实际值受调度抖动影响。")


def _eval_fields(rep: Any) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """RunResult 或等价 dict 统一成 (meta, metrics, cases)。"""
    if isinstance(rep, dict):
        meta = rep.get("meta") or {}
        metrics = rep.get("metrics") or {}
        cases = rep.get("cases") or []
    else:
        meta = getattr(rep, "meta", None) or {}
        metrics = getattr(rep, "metrics", None) or {}
        cases = getattr(rep, "cases", None) or []
    if hasattr(meta, "to_dict"):
        meta = meta.to_dict()
    return meta, metrics, list(cases)


def _check_reason(row: dict[str, Any], limit: int = 120) -> str:
    """把一条用例的失败断言压成一句话；没有失败就回显判定。"""
    bad = [c for c in (row.get("checks") or []) if not c.get("passed")]
    if not bad:
        return '<span class="ok">全部通过</span>' if row.get("passed") else "-"
    parts = ["%s 期望=%r 实际=%r" % (c.get("name"), c.get("expected"), c.get("actual"))
             for c in bad]
    return '<span class="bad">%s</span>' % esc(_clip("；".join(parts), limit))


def _eval_cards(metrics: dict[str, Any], cases: list[dict[str, Any]],
                pass_rate: float | None, ci: dict[str, Any]) -> list[tuple[str, str]]:
    """首屏指标卡：通过率必须和它的区间并排出现，否则数字看起来比实际确定。"""
    lat = metrics.get("latency") or {}
    return [
        ("通过率", (_num((pass_rate or 0) * 100, 1) + " <small>%</small>")
         if pass_rate is not None else "未设断言"),
        ("95% 区间（Wilson）",
         ("%.0f–%.0f <small>%%</small>" % (ci["low"] * 100, ci["high"] * 100))
         if ci.get("n") else "-"),
        ("用例数", esc(metrics.get("n_cases") or len(cases))),
        ("通过 / 失败", "%s / %s" % (esc(metrics.get("passed", 0) or 0),
                                   esc(metrics.get("failed", 0) or 0))),
        ("平均延迟", _num(lat.get("mean_ms"), 1) + " <small>ms</small>"),
        ("P95 延迟", _num(lat.get("p95_ms"), 1) + " <small>ms</small>"),
        ("错误率", _num((metrics.get("error_rate") or 0) * 100, 1) + " <small>%</small>"),
    ]


def _env_line(meta: dict[str, Any]) -> str:
    """alang 版本 / Python / 平台压成一行：同套件分数不同，先看这三项是否一致。"""
    parts = []
    for label, key in (("alang", "alang_version"), ("Python", "python")):
        if meta.get(key):
            parts.append("%s %s" % (label, esc(meta[key])))
    if meta.get("platform"):
        parts.append(esc(meta["platform"]))
    return "　".join(parts)


def _eval_info_rows(meta: dict[str, Any], metrics: dict[str, Any],
                    suite_id: str, adapter: str) -> list[list[str]]:
    """运行信息表：谁能复现这次评测，就靠这张表。"""
    rows = [["套件", "%s v%s" % (esc(suite_id or "-"), esc(meta.get("suite_version") or "-"))],
            ["被测对象", esc(adapter or "-")],
            ["开始时间", esc(meta.get("started_at") or "-")],
            ["耗时", _num(meta.get("duration_s"), 2) + " s"],
            ["重复次数", esc(meta.get("repeat", 1))],
            ["判分规则命中数", esc(metrics.get("checks_judged", 0) or 0)]]
    if meta.get("suite_fingerprint"):
        rows.append(["套件指纹", "<code>%s</code>（内容哈希前 12 位）"
                     % esc(meta["suite_fingerprint"])])
    env = _env_line(meta)
    if env:
        rows.append(["运行环境", env])
    if metrics.get("flaky"):
        rows.append(["不稳定用例（重复跑结果不一致）", esc(metrics["flaky"])])
    ok = metrics.get("thresholds_ok")
    if ok is not None:
        rows.append(["门槛判定", '<span class="%s">%s</span>' % (
            "ok" if ok else "bad", "达标" if ok else "未达标")])
    rows += [["未达标原因", esc(p)] for p in (metrics.get("thresholds_failed") or [])]
    return rows


def _eval_case_rows(cases: list[dict[str, Any]]) -> list[list[str]]:
    return [[
        str(i), esc(c.get("id", "")), esc(_clip(c.get("input") or "", 48)),
        ('<span class="ok">通过</span>' if c.get("passed")
         else '<span class="bad">失败</span>'),
        _num(c.get("latency_ms"), 1), _check_reason(c),
    ] for i, c in enumerate(cases, 1)]


def _eval_notes(metrics: dict[str, Any]) -> list[str]:
    """降级与缺口提示：这些没写进报告，读的人就会误以为测过。"""
    out = []
    mt = metrics.get("multi_turn") or {}
    if mt.get("cases_last_turn_only"):
        out.append('<div class="note">⚠ %d 条多轮用例只判了末轮（用例未写 expect_turns）。</div>'
                   % mt["cases_last_turn_only"])
    for key, fmt in (
            ("cases_without_checks", "⚠ %d 条用例没有任何判分规则，已按失败计。"),
            ("contract_violations", "⚠ %d 条用例的后端返回值违反 Answer 契约。")):
        if metrics.get(key):
            out.append('<div class="note">%s</div>' % (fmt % metrics[key]))
    meas = metrics.get("measurement") or {}
    if meas.get("verdict") and meas["verdict"] != "ok":
        out.append('<div class="note">测量判定：%s —— %s</div>'
                   % (esc(meas["verdict"]), esc(meas.get("reason") or "")))
    out += ['<div class="note">套件告警：%s</div>' % esc(w)
            for w in (metrics.get("suite_warnings") or [])]
    return out


def eval_html(rep: Any, suite: Any = None, title: str | None = None) -> str:
    """套件评测报告（RunResult / 等价 dict）。

    与 report.md 的区别不是「更好看」，是**能直接定位**：md 里只有聚合通过率时，
    复核的人还得回去翻 result.json 才知道哪条挂了。这里逐用例列出题干、判定、
    实测延迟与失败的断言名，20 条以内一屏即可看完。
    """
    meta, metrics, cases = _eval_fields(rep)
    pass_rate = metrics.get("pass_rate")
    ci = metrics.get("pass_rate_ci") or {}
    suite_id = meta.get("suite_id") or (getattr(suite, "id", None) or "")
    adapter = meta.get("adapter_name") or ""

    label = ("%.1f%%" % (pass_rate * 100)) if pass_rate is not None else "未设断言"
    pass_bar = _bar(pass_rate if pass_rate is not None else 0.0,
                    label=label, tone=_tone(pass_rate))
    if ci.get("n"):
        pass_bar += ('<div class="note">95%% 置信区间 %.1f%% – %.1f%%（Wilson，n=%d，'
                     'stderr≈%.3f）。样本少时点估计会剧烈跳动，判断「有没有变好」请先看区间是否重叠。</div>'
                     % (ci["low"] * 100, ci["high"] * 100, ci["n"], ci.get("stderr") or 0.0))
    sections = [_cards(_eval_cards(metrics, cases, pass_rate, ci)),
                "<h2>运行信息</h2>" + _table(["项", "值"],
                                           _eval_info_rows(meta, metrics, suite_id, adapter)),
                "<h2>通过率</h2>" + pass_bar]
    if cases:
        sections.append("<h2>逐用例结果</h2>"
                        + _table(["#", "用例", "题干", "判定", "延迟(ms)", "失败断言"],
                                 _eval_case_rows(cases), num_cols={0, 4}))
    sections += _eval_notes(metrics)

    return _page(title or ("评测报告 · %s" % (suite_id or "suite")),
                 "被测对象：%s　运行：%s" % (adapter or "-", meta.get("run_id") or "-"),
                 sections,
                 footer_note="延迟为端到端实测（wall clock）；通过率按全部用例统计，非抽样。")


def _cmp_headers(is_press: bool) -> tuple[list[str], set[int]]:
    """对比表表头：压测模式多「请求数 / 实际 QPS」两列。"""
    headers = ["后端", "版本", "通过率"]
    if is_press:
        headers += ["请求数", "实际 QPS"]
    headers += ["平均 / P50 / P95（ms）", "错误率", "Token", "成本(¥)"]
    return headers, {i for i, _ in enumerate(headers) if i >= 2}


def _cmp_cells(r: Any, is_press: bool) -> list[str]:
    """一个后端的整行单元格。"""
    asserted = getattr(r, "asserted", True)
    pr = getattr(r, "pass_rate", 0.0) if asserted else None
    pct = ("%.1f%%" % (pr * 100)) if pr is not None else "-"
    cells = [esc(getattr(r, "name", "")), esc(getattr(r, "version", "")),
             _bar(pr or 0.0, pct, tone=_tone(pr))]
    if is_press:
        cells += [esc(getattr(r, "total", 0)),
                  _num(getattr(r, "actual_qps", None), 2)]
    cells += ["%s / %s / %s" % (_num(getattr(r, "mean_ms", None), 1),
                                _num(getattr(r, "p50_ms", None), 1),
                                _num(getattr(r, "p95_ms", None), 1)),
              _num((getattr(r, "error_rate", 0.0) or 0.0) * 100, 1) + " %",
              esc(getattr(r, "total_tokens", 0) or 0),
              _num(getattr(r, "cost", None), 4)]
    return cells


def _cmp_winner(rep: Any, is_press: bool) -> str:
    winner = getattr(rep, "winner", None)
    if winner is None:
        return ""
    name = esc(getattr(winner, "name", ""))
    if is_press:
        txt = ("🏆 胜出：<b>%s</b>（实际 QPS %.2f，平均延迟 %.1f ms）"
               % (name, getattr(winner, "actual_qps", 0.0),
                  getattr(winner, "mean_ms", 0.0)))
    else:
        txt = ("🏆 胜出：<b>%s</b>（通过率 %.1f%%，平均延迟 %.1f ms）"
               % (name, (getattr(winner, "pass_rate", 0.0) or 0.0) * 100,
                  getattr(winner, "mean_ms", 0.0)))
    return '<div class="winner">%s</div>' % txt


def _cmp_p95_bars(rows_obj: list[Any], max_p95: float) -> str:
    """P95 延迟条形对照（越慢条越长，标出最慢者）。"""
    bars = []
    for r in rows_obj:
        p95 = float(getattr(r, "p95_ms", 0.0) or 0.0)
        bars.append('<div style="margin:6px 0"><span class="tag">%s</span>%.1f ms%s</div>'
                    % (esc(getattr(r, "name", "")), p95,
                       "" if p95 < max_p95 else ' <span class="bad">(最慢)</span>'))
    return "<h2>P95 延迟对照</h2>" + "".join(bars)


def compare_html(rep: Any, title: str | None = None) -> str:
    """框架对比报告（CompareReport）。"""
    rows_obj = list(getattr(rep, "rows", []) or [])
    is_press = getattr(rep, "mode", "serial") == "press"
    max_p95 = max([float(getattr(r, "p95_ms", 0.0) or 0.0) for r in rows_obj] or [0.0]) or 1.0
    headers, num_idx = _cmp_headers(is_press)
    sections = [_table(headers, [_cmp_cells(r, is_press) for r in rows_obj],
                       num_cols=num_idx), _cmp_winner(rep, is_press)]

    if max_p95 > 0:
        cards = _cards([
            ("后端数", esc(len(rows_obj))),
            ("题数", esc(getattr(rep, "n_questions", 0))),
            ("模式", "并发压测" if is_press else "串行"),
        ])
        sections.insert(0, cards)
        sections.append(_cmp_p95_bars(rows_obj, max_p95))

    return _page(title or "框架对比报告",
                 "%d 个后端 × %d 道题" % (len(rows_obj), getattr(rep, "n_questions", 0)),
                 [s for s in sections if s],
                 footer_note="通过率仅在设置了断言时才有意义；未设断言的压测以 QPS 与延迟决胜负。")


def intent_html(rep: Any, title: str | None = None) -> str:
    """意图识别评测报告（IntentEvalReport）。"""
    per_class = getattr(rep, "per_class", {}) or {}
    acc = getattr(rep, "accuracy", 0.0) or 0.0
    cards = [("准确率", "%.1f <small>%%</small>" % (acc * 100)),
             ("样本数", esc(getattr(rep, "n", 0))),
             ("类别数", esc(len(per_class)))]
    confusion = getattr(rep, "confusion", {}) or {}
    cards.append(("误判对数", esc(sum(confusion.values()))))
    sections = [_cards(cards),
                "<h2>分类准确率</h2>" + _bar(acc, "%.1f%%" % (acc * 100), tone=_tone(acc))]

    rows = []
    for cls, m in per_class.items():
        rows.append([esc(cls), _num(m.get("n"), 0),
                     _bar(m.get("precision", 0.0), "%.3f" % m.get("precision", 0.0), tone=_tone(m.get("precision"))),
                     _bar(m.get("recall", 0.0), "%.3f" % m.get("recall", 0.0), tone=_tone(m.get("recall"))),
                     _bar(m.get("f1", 0.0), "%.3f" % m.get("f1", 0.0), tone=_tone(m.get("f1")))])
    if rows:
        sections.append("<h2>各类 P / R / F1</h2>"
                        + _table(["类别", "样本", "精确率", "召回率", "F1"], rows, num_cols={1}))

    if confusion:
        crow = [[esc(k), esc(v)] for k, v in sorted(confusion.items(), key=lambda x: -x[1])]
        sections.append("<h2>混淆矩阵（gold → pred，仅非对角）</h2>"
                        + _table(["误判方向", "次数"], crow, num_cols={1}))

    errors = getattr(rep, "errors", None) or []
    if errors:
        erows = [[esc(e.get("id", "")), esc(e.get("text", ""))[:60],
                  esc(e.get("gold", "")), esc(e.get("error", "") or "-")] for e in errors[:20]]
        sections.append("<h2>执行失败样例（最多 20 条）</h2>"
                        + _table(["ID", "文本", "标注", "错误"], erows))

    return _page(title or "意图识别评测报告",
                 "模型：%s%s" % (getattr(rep, "model_path", "") or "-",
                                ("（adapter: %s）" % rep.adapter_path) if getattr(rep, "adapter_path", None) else ""),
                 sections,
                 footer_note="准确率来自真实推理；样本量小的时候，单条误判会显著拉低数字，请看各类召回率。")


def trust_html(rep: dict, title: str | None = None) -> str:
    """可信度报告（trust_report 返回的 dict）。"""
    acc = float(rep.get("accuracy") or 0.0)
    ece = rep.get("ece")
    gap = rep.get("confidence_gap")
    cards = [("准确率", "%.1f <small>%%</small>" % (acc * 100)),
             ("ECE（校准误差）", _num(ece, 4)),
             ("置信度缺口", _num(gap, 4)),
             ("样本数", esc(rep.get("n", 0)))]
    sections = [_cards(cards),
                "<h2>准确率</h2>" + _bar(acc, "%.1f%%" % (acc * 100), tone=_tone(acc))]

    bins = rep.get("bins") or []
    if bins:
        rows = [["%.2f ~ %.2f" % (b.get("lo", 0), b.get("hi", 0)), esc(b.get("n", 0)),
                 _num(b.get("conf_mean"), 3),
                 _bar(b.get("acc", 0.0), "%.3f" % b.get("acc", 0.0), tone=_tone(b.get("acc")))]
                for b in bins]
        sections.append("<h2>校准曲线（分箱）</h2>"
                        + _table(["置信度区间", "样本", "平均置信度", "实际准确率"], rows, num_cols={1, 2}))

    verdict = ("置信度与准确率基本吻合，评测数字可采信。" if (ece is not None and ece < 0.05)
               else "置信度与实际准确率存在偏差，**引用数字时请标注 ECE**。" if ece is not None
               else "缺少置信度信息，无法评估校准。")
    return _page(title or "评测可信度报告", "回答「这个分数可信吗」",
                 sections, footer_note=verdict.replace("**", ""))


def exec_html(rep: Any, title: str | None = None) -> str:
    """代码可执行性验证（ExecReport）。"""
    ran = bool(getattr(rep, "ran", False))
    cards = [("是否跑通", '<span class="%s">%s</span>' % ("ok" if ran else "bad", "是" if ran else "否")),
             ("退出码", esc(getattr(rep, "exit_code", "-"))),
             ("耗时", _num(getattr(rep, "elapsed_ms", None), 1) + " <small>ms</small>"),
             ("解释器", esc(getattr(rep, "python", "-")))]
    sections = [_cards(cards)]
    out = getattr(rep, "stdout", "") or ""
    err = getattr(rep, "stderr", "") or ""
    if out:
        sections.append("<h2>stdout</h2><pre>%s</pre>" % esc(out[-3000:]))
    if err:
        sections.append("<h2>stderr</h2><pre>%s</pre>" % esc(err[-3000:]))
    if getattr(rep, "error", None):
        sections.append('<div class="note bad">执行异常：%s</div>' % esc(rep.error))
    return _page(title or "代码可执行性验证", "大模型说的 ≠ 机器跑的",
                 sections, footer_note="ran=True 且 exit_code=0 才算真正跑通。")


# --------------------------------------------------------------------------
# 分派 + 落盘
# --------------------------------------------------------------------------
def report_html(obj: Any, title: str | None = None) -> str:
    """按对象类型自动选渲染器（也接受 leaderboard 这种自带 to_html 的对象）。"""
    if isinstance(obj, dict) and "ece" in obj:
        return trust_html(obj, title)
    # 套件评测结果：有 meta+metrics+cases，且不是压测（没有 latencies_ms）
    if (hasattr(obj, "cases") and hasattr(obj, "metrics")
            and not hasattr(obj, "latencies_ms")):
        return eval_html(obj, title=title)
    if hasattr(obj, "per_class"):
        return intent_html(obj, title)
    if hasattr(obj, "rows") and not hasattr(obj, "latencies_ms"):
        return compare_html(obj, title)
    if hasattr(obj, "latencies_ms"):
        return press_html(obj, title)
    if hasattr(obj, "exit_code") and hasattr(obj, "ran"):
        return exec_html(obj, title)
    if hasattr(obj, "to_html"):
        return obj.to_html()
    raise TypeError("report_html 不认识 %r：支持 PressReport / RunResult / CompareReport / "
                    "IntentEvalReport / trust_report(dict) / ExecReport / 带 to_html 的对象"
                    % type(obj))


def write_html(obj: Any, path: str | Path, title: str | None = None) -> Path:
    """把报告写成单文件 HTML（自包含，可直接发人/打印）。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(report_html(obj, title), encoding="utf-8")
    return p


# --------------------------------------------------------------------------
# JUnit XML（CI 闸门）
# --------------------------------------------------------------------------
def _x(value: Any) -> str:
    """XML 转义（属性与文本共用）。"""
    return html.escape("" if value is None else str(value), quote=True)


def _junit_case(c: dict[str, Any], full_name: str,
                no_check_gap: bool) -> tuple[list[str], str]:
    """一条用例 → (XML 行, 归入哪一类)。分类决定 CI 里显示成红叉还是黄叹号。"""
    secs = (c.get("latency_ms") or 0) / 1000.0
    head = '    <testcase classname="%s" name="%s" time="%.3f"' % (
        _x(full_name), _x(c.get("id") or "case"), secs)
    if c.get("passed"):
        return [head + "/>"], "pass"
    err = c.get("error") or ""
    if str(c.get("decision") or "") == "ERROR" or err:
        detail = "%s\nerror: %s" % (_check_reason_text(c), err or "-")
        return [head + ">",
                '      <error type="BackendError" message="%s">%s</error>'
                % (_x(err or "decision=ERROR"), _x(detail)),
                "    </testcase>"], "error"
    if not (c.get("checks") or []) and no_check_gap:
        return [head + ">",
                '      <skipped message="用例没有判分规则，引擎按失败计"/>',
                "    </testcase>"], "skip"
    detail = "输入: %s\n判定: %s" % (_clip(c.get("input") or "", 300),
                                    _check_reason_text(c, 600))
    return [head + ">",
            '      <failure type="AssertionFailure" message="%s">%s</failure>'
            % (_x(_check_reason_text(c, 200)), _x(detail)),
            "    </testcase>"], "fail"


def _junit_props(meta: dict[str, Any], metrics: dict[str, Any]) -> list[str]:
    """<properties>：CI 侧脚本按名字取值，比解析 HTML 可靠。"""
    props = ['      <property name="%s" value="%s"/>' % (k, _x(meta[k]))
             for k in ("suite_fingerprint", "python", "platform", "alang_version")
             if meta.get(k)]
    if metrics.get("pass_rate") is not None:
        props.append('      <property name="pass_rate" value="%s"/>'
                     % _x(metrics.get("pass_rate")))
    ci = metrics.get("pass_rate_ci") or {}
    if ci.get("n"):
        props.append('      <property name="pass_rate_ci95" value="%.4f-%.4f"/>'
                     % (ci["low"], ci["high"]))
    props.append('      <property name="run_id" value="%s"/>' % _x(meta.get("run_id") or ""))
    return props


def junit_xml(rep: Any, suite: Any = None) -> str:
    """把套件评测结果导出成 JUnit XML。

    动机来自 promptfoo 的 `--output junit.xml`：评测框架自己写的 HTML/MD 再好看，
    CI 也不认；JUnit 是 GitHub Actions、GitLab CI、Jenkins、Buildkite 的公共语言，
    失败用例会直接落在 PR 的 checks 页里，谁都不用去翻报告。

    映射规则（刻意保守，不美化）：
    - 一条用例 = 一个 <testcase>，classname 用套件 id，便于按套件筛选；
    - 判分失败 → <failure>；后端/契约出错（decision=ERROR 或 error 字段非空）→ <error>，
      「他答错了」和「他根本没答」在 CI 里必须是两种颜色；
    - 没写任何判分规则而被判失败的用例 → <skipped>，并说明原因：这是我们自己的
      门禁缺口，不该伪装成被测方的失败。
    """
    meta, metrics, cases = _eval_fields(rep)
    suite_id = meta.get("suite_id") or (getattr(suite, "id", None) or "") or "suite"
    suite_ver = meta.get("suite_version") or (getattr(suite, "version", None) or "")
    full_name = "%s@%s" % (suite_id, suite_ver) if suite_ver else suite_id
    gap = bool(metrics.get("cases_without_checks"))

    body: list[str] = []
    kinds: list[str] = []
    for c in cases:
        lines, kind = _junit_case(c, full_name, gap)
        body += lines
        kinds.append(kind)
    total_s = sum((c.get("latency_ms") or 0) / 1000.0 for c in cases)
    return _junit_doc(full_name, body, kinds, total_s, _junit_props(meta, metrics),
                      str(meta.get("started_at") or ""))


def _check_reason_text(row: dict[str, Any], limit: int = 120) -> str:
    """纯文本版失败原因（XML 里不能塞 HTML 片段）。"""
    bad = [c for c in (row.get("checks") or []) if not c.get("passed")]
    parts = ["%s 期望=%r 实际=%r" % (c.get("name"), c.get("expected"), c.get("actual"))
             for c in bad]
    return _clip("；".join(parts) or "未通过（无失败断言明细）", limit)


def _junit_doc(suite_name: str, body: list[str], kinds: list[str],
               total_s: float, props: list[str], timestamp: str = "") -> str:
    """拼一份 JUnit 文档（评测/榜单/全流程三种出口共用）。"""
    n_fail, n_err = kinds.count("fail"), kinds.count("error")
    counts = 'tests="%d" failures="%d" errors="%d"' % (len(kinds), n_fail, n_err)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<testsuites name="alang" %s time="%.3f">' % (counts, total_s),
             '  <testsuite name="%s" %s skipped="%d" time="%.3f" timestamp="%s">'
             % (_x(suite_name), counts, kinds.count("skip"), total_s, _x(timestamp)),
             "    <properties>", *props, "    </properties>",
             *body,
             "  </testsuite>", "</testsuites>"]
    return "\n".join(lines) + "\n"


def _prop(name: str, value: Any) -> str:
    return '      <property name="%s" value="%s"/>' % (name, _x(value))


def junit_leaderboard(rep: Any) -> str:
    """多后端跑分 → JUnit：一位参赛者一个 testcase。

    榜单本身是「打分」，不是「过/不过」；但 CI 里它要回答一件事：这一批里
    有没有后端跑不通（errors）或有断言没通过（passed < total）。有就红，
    没有就绿，分数放进 properties 供对比，不参与判定。
    """
    rows = list(getattr(rep, "rows", None) or [])
    questions = list(getattr(rep, "questions", None) or [])
    body: list[str] = []
    kinds: list[str] = []
    total_s = 0.0
    for row in rows:
        name = "%s %s" % (row.name, row.version) if getattr(row, "version", "") else row.name
        secs = sum(row.latencies_ms or []) / 1000.0
        total_s += secs
        body.append('    <testcase classname="leaderboard" name="%s" time="%.3f"'
                    % (_x(name), secs))
        if row.total and row.errors:
            kinds.append("error")
            body += ['>', '      <error type="BackendError" message="%s">%s</error>'
                     % (_x("%d/%d 次调用出错" % (row.errors, row.total)),
                        _x("；".join(row.notes) or "错误率 %.2f" % row.error_rate)),
                     "    </testcase>"]
        elif row.total and row.passed < row.total:
            kinds.append("fail")
            body += ['>', '      <failure type="AssertionFailure" message="%s">%s</failure>'
                     % (_x("断言通过 %d/%d" % (row.passed, row.total)),
                        _x("得分 %.1f（上限 %.0f，档位 %s）" % (
                            row.score, row.score_cap, row.assertion_tier))),
                     "    </testcase>"]
        else:
            kinds.append("pass")
            body[-1] += "/>"
    props = [_prop("questions", len(questions)),
             _prop("agents", len(rows)),
             _prop("preset_tier", (rows[0].assertion_tier if rows else ""))]
    props += [_prop("score.%s" % r.name, r.score) for r in rows]
    return _junit_doc("leaderboard", body, kinds, total_s, props,
                      str(getattr(rep, "started_at", "") or ""))


def junit_pipeline(rep: Any) -> str:
    """全流程评测 → JUnit：一个阶段一个 testcase，阶段失败写 failure。

    总分门禁（0.6）留在 CLI 退出码上；这里只表达「哪个阶段挂了」，
    因为阶段名才是可行动的信息（大脑？工具？知识？压力？）。
    """
    stages = list(getattr(rep, "stages", None) or [])
    body: list[str] = []
    kinds: list[str] = []
    total_s = 0.0
    for st in stages:
        secs = (getattr(st, "duration_ms", 0) or 0) / 1000.0
        total_s += secs
        body.append('    <testcase classname="pipeline" name="%s" time="%.3f"'
                    % (_x("%s（%s）" % (st.name, st.title)), secs))
        if st.ok:
            kinds.append("pass")
            body[-1] += "/>"
        else:
            kinds.append("fail")
            reason = (st.notes or st.suggestions or ["得分 %.2f" % st.score])[0]
            body += ['>', '      <failure type="StageFailure" message="%s">%s</failure>'
                     % (_x(reason), _x("阶段得分 %.2f（0~1）" % st.score)),
                     "    </testcase>"]
    props = [_prop("agent", getattr(rep, "agent", "")),
             _prop("overall_score", getattr(rep, "overall_score", 0.0)),
             _prop("verdict", getattr(rep, "verdict", "")),
             _prop("duration_s", getattr(rep, "duration_s", 0.0))]
    return _junit_doc("pipeline", body, kinds, total_s, props,
                      str(getattr(rep, "started_at", "") or ""))

