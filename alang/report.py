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
                                        tone=_tone(pass_rate))]
    notes = getattr(rep, "notes", None) or []
    if notes:
        sections.append('<div class="note">%s</div>' % esc("；".join(str(n) for n in notes)))

    name = getattr(rep, "agent", "agent")
    return _page(title or "压测报告 · %s" % name,
                 "后端：%s" % name, sections,
                 footer_note="延迟为端到端实测；QPS 由令牌桶限速器控制，实际值受调度抖动影响。")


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
    raise TypeError("report_html 不认识 %r：支持 PressReport / CompareReport / "
                    "IntentEvalReport / trust_report(dict) / ExecReport / 带 to_html 的对象"
                    % type(obj))


def write_html(obj: Any, path: str | Path, title: str | None = None) -> Path:
    """把报告写成单文件 HTML（自包含，可直接发人/打印）。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(report_html(obj, title), encoding="utf-8")
    return p
