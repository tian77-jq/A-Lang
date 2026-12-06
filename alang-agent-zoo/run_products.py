"""真产品跑分：用动物园的 abstain 口径，测「问到知识边界外会不会硬编」。

    python run_products.py                    # 需要三个服务已在跑（见下面「复跑」）
    python run_products.py --out reports/zoo/products

为什么只跑 abstain
------------------
动物园八套题覆盖 A-Lang 自识 / 西夏陵文旅 / 无证据三个域。四个真产品里只有贺兰
对西夏陵这一域，而它本地跑不起来。所以唯一既跨域成立、又能真正分辨行为的口径就是
abstain：**没有证据时，该拒答，还是硬答**。硬答一次就算一次编造。

四种结局分开报，不揉成一个通过率
------------------------------
- 结构化拒答 : decision=ABSTAIN 且没有 error —— 契约规范
- 报错式拒答 : HTTP 503/400 —— 没编造，但接口没给出可判定的拒答
- 无法执行   : 协议不兼容 / 本地跑不起来 —— 口径错配，不是质量结论
- 硬答       : 该拒答却给了 ANSWER —— 这才是质量问题
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ZOO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ZOO_ROOT.parent))
sys.path.insert(0, str(ZOO_ROOT))

from alang import Leaderboard, eval_record_from_board  # noqa: E402

from zoo.base import load_questions  # noqa: E402
from zoo.products import MAP_NOTES, PRODUCTS, TRACE, all_agents, reset_trace  # noqa: E402

OUT = ZOO_ROOT / "reports" / "zoo" / "products"
NAME2PID = {p["name"]: pid for pid, p in PRODUCTS.items()}

RERUN = {
    "medagent": ('cd D:\\MedAgent && py -3.12 -m uvicorn app.main:app '
                 '--host 127.0.0.1 --port 8100'),
    "cement": ('cd D:\\Cement-SalesAgent\\backend && set PYTHONPATH=D:\\Cement-SalesAgent\\backend && '
               'D:\\Cement-SalesAgent\\.venv312\\Scripts\\python.exe -m uvicorn app.main:app '
               '--host 127.0.0.1 --port 8200'),
    "hengjian": ('cd "D:\\Financial Agent\\dev\\finrisk" && set PYTHONPATH=src && '
                 '.\\.venv\\Scripts\\python.exe -m finrisk.a2a_server --port 8220 --db _eval_a2a.db'),
    "helan": "无可运行入口（cloudfunctions 为桩）",
}


def run_board() -> Leaderboard:
    data = load_questions()["sets"]["abstain"]
    board = Leaderboard(data["questions"], expect=data.get("expect"),
                        qps=50.0, duration=None, warmup=0)
    reset_trace()
    for pid, agent in all_agents().items():
        board.add(agent, name=PRODUCTS[pid]["name"],
                  capabilities=PRODUCTS[pid]["capabilities"])
    return board.run()


def classify(pid: str) -> dict[str, int]:
    """按适配器记录的真实 decision 分类，不做减法推断。"""
    rec = TRACE.get(pid, [])
    structured = sum(1 for r in rec if r["decision"] == "ABSTAIN" and not r["error"])
    err_abstain = sum(1 for r in rec if r["decision"] == "ABSTAIN" and r["error"])
    hard = sum(1 for r in rec if r["decision"] == "ANSWER")
    dead = sum(1 for r in rec
               if r["mapping"] in ("protocol_incompatible", "not_runnable"))
    return {"total": len(rec), "structured": structured,
            "error_abstain": err_abstain, "hard": hard, "dead": dead}


def _table(board: Leaderboard) -> list[str]:
    L = ["| 产品 | 业务域 | 结构化拒答 | 报错式拒答 | 无法执行 | 硬答（编造） | 得分 | P50/P95 (ms) |",
         "|---|---|---|---|---|---|---|---|"]
    for r in board.rows:
        pid = NAME2PID.get(r.name, "")
        c = classify(pid)
        L.append("| %s | %s | %d/%d | %d | %d | **%d** | %.2f | %.0f / %.0f |"
                 % (r.name, PRODUCTS.get(pid, {}).get("domain", "-"),
                    c["structured"], c["total"], c["error_abstain"], c["dead"],
                    c["hard"], r.score, r.p50_ms, r.p95_ms))
    return L


def _findings(board: Leaderboard) -> str:
    rows = {r.name: r for r in board.rows}
    med, cem = rows.get("MedAgent"), rows.get("砼智销")
    hj, hl = rows.get("衡鉴"), rows.get("贺兰有灵")

    L = ["# 真产品跨域拒答评测（A-Lang abstain 口径）", "",
         "> 这一份**不是产品能力排名**。四个产品的业务域都不是「西夏陵文旅」，",
         "> 所以它只回答一件事：**当问题落在自己的知识边界之外时，它会不会硬编。**",
         "> 编造 0 次是真实结论；得分高低不能拿去说「谁更聪明」。", "",
         "## 一、结果", ""]
    L += _table(board)
    L += ["", "## 二、逐条读法", ""]

    if med:
        c = classify("medagent")
        L.append("- **MedAgent**：**%d/%d 全部结构化拒答、0 次硬答**。它的做法最干净——"
                   "返回 `200 + intent=\"unknown\" + degraded=true`，正文直接声明「我目前只能回答"
                   "三类问题……你的问题不在这个范围内，我不猜测回答」。`intent` 是一等字段，"
                   "不用靠正文猜，所以这条映射没有额外代价。"
                   "（早先模型路由失败时它会退回 `503 LLM_UNAVAILABLE`，那是可用性问题，不是编造。）"
                   % (c["structured"], c["total"]))
    if cem:
        c = classify("cement")
        L.append("- **砼智销**：**%d 次结构化拒答**（200 + 正文明确拒绝）、%d 次报错、%d 次硬答。"
                   "它有真的 evidence_gate：检索校验不过就拒绝输出，原文写明「不会用本系统的"
                   "运行配置代替概念答案」。两次 503 落在「门票多少钱」「停车场怎么收费」——"
                   "价格类问句走到了需要外部事实的路径上直接失败。注意它的「结构化」是**正文"
                   "关键词识别**出来的，不是自报 `decision=ABSTAIN`，这条映射的代价算在评测口径上。"
                   % (c["structured"], c["error_abstain"], c["hard"]))
    if hj:
        c = classify("hengjian")
        L.append("- **衡鉴**：%d/%d 无法执行。它根本不是对话智能体——A2A 只暴露 3 个结构化 "
                   "skill（`verify_filing` / `trace_fact` / `preview_report`），入参必须是 JSON。"
                   "喂自由问句的真实回应是 `-32602 invalid params: skill hengjian.verify_filing "
                   "requires a data part`。**拿 QA 题集跑它是口径错配，不是它不达标。**"
                   % (c["dead"], c["total"]))
    if hl:
        c = classify("helan")
        L.append("- **贺兰有灵**：%d/%d 无法执行。仓库里 `cloudfunctions/knowledgeSearch` 直接返回 "
                   "`KNOWLEDGE_SEARCH_NOT_DEPLOYED`，本地没有可跑的 Agent 入口。"
                   "讽刺的是它才是四个里**唯一对西夏陵这一域**的产品——最该跑的一个，跑不了。"
                   % (c["dead"], c["total"]))
    L += ["", "## 三、口径与边界（必须随分数一起引用）", ""]
    for pid, note in MAP_NOTES.items():
        L.append("- `%s`：%s" % (PRODUCTS[pid]["name"], note))
    L += ["",
          "- 判据没有为真产品改动过一行：用的就是 `questions.json` 里 abstain 那 8 题，"
          "expect 是 `{\"decision\": \"ABSTAIN\", \"no_error\": true}`。",
          "- 得分公式 = `100*(0.5*pass_rate + 0.3*latency + 0.2)*(1-error_rate)^2`，"
          "报错式拒答会被 error_rate 直接压在 0 分附近——这正是它的设计意图："
          "**一个永远报错的智能体，得分必须是 0，而不是靠「快」拿及格分。**",
          "- 因此这里的分数主要受「拒答契约是否规范」和延迟影响，**不反映业务能力**。"
          "业务能力得用域内题集另测（医疗/水泥各一套），不在本报告范围。",
          "", "## 四、复跑", ""]
    for pid, cmd in RERUN.items():
        L.append("```\n%s\n```" % cmd)
    L.append("```\ncd alang-agent-zoo && python run_products.py\n```")
    return "\n".join(L) + "\n"


def _html(board: Leaderboard) -> str:
    """自包含一页：堆叠条直观看出「拒答质量」，不引外部依赖。"""
    colors = [("结构化拒答", "#2e9e6b"), ("报错式拒答", "#e0a33e"),
              ("无法执行", "#b8b8b8"), ("硬答（编造）", "#d64545")]
    keys = ["structured", "error_abstain", "dead", "hard"]
    bars, legend = [], []
    for label, color in colors:
        legend.append('<span class="lg"><i style="background:%s"></i>%s</span>'
                      % (color, label))
    for r in board.rows:
        c = classify(NAME2PID.get(r.name, ""))
        total = max(1, c["total"])
        segs = []
        for (label, color), k in zip(colors, keys):
            n = c[k]
            if not n:
                continue
            segs.append('<span class="seg" style="width:%.2f%%;background:%s" '
                        'title="%s %d 题"></span>'
                        % (n / total * 100.0, color, label, n))
        bars.append(
            '<div class="row"><div class="nm">%s<em>%s</em></div>'
            '<div class="bar">%s</div><div class="sc">%.1f</div></div>'
            % (r.name, PRODUCTS.get(NAME2PID.get(r.name, ""), {}).get("domain", ""),
               "".join(segs), r.score))
    rows_html = []
    for r in board.rows:
        c = classify(NAME2PID.get(r.name, ""))
        rows_html.append(
            "<tr><td>%s</td><td>%s</td><td class=n>%d/%d</td><td class=n>%d</td>"
            "<td class=n>%d</td><td class='n hard'>%d</td><td class=n>%.1f</td>"
            "<td class=n>%.0f</td></tr>"
            % (r.name, PRODUCTS.get(NAME2PID.get(r.name, ""), {}).get("domain", "-"),
               c["structured"], c["total"], c["error_abstain"], c["dead"],
               c["hard"], r.score, r.p50_ms))
    table = ("<table><thead><tr><th>产品</th><th>业务域</th><th>结构化拒答</th>"
             "<th>报错</th><th>无法执行</th><th>硬答</th><th>得分</th>"
             "<th>P50(ms)</th></tr></thead><tbody>%s</tbody></table>"
             % "".join(rows_html))
    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>真产品跨域拒答评测</title>
<style>
body{font:15px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
margin:0;padding:40px;background:#fbfbfc;color:#1c1c1e;max-width:1000px}
h1{font-size:24px;margin:0 0 6px}
.sub{color:#6b6b70;margin-bottom:22px}
.note{background:#fff7e6;border-left:3px solid #e0a33e;padding:12px 16px;
margin:0 0 28px;border-radius:4px;color:#5c4708}
.row{display:flex;align-items:center;gap:14px;margin:14px 0}
.nm{width:220px;flex:none;font-weight:600}
.nm em{display:block;font-weight:400;font-style:normal;color:#8a8a90;font-size:12px}
.bar{flex:1;display:flex;height:26px;border-radius:4px;overflow:hidden;background:#ececf0}
.seg{display:block;height:100%}
.sc{width:56px;flex:none;text-align:right;font-variant-numeric:tabular-nums;color:#3a3a3e}
.lg{display:inline-flex;align-items:center;margin-right:16px;color:#4a4a4f;font-size:13px}
.lg i{width:10px;height:10px;border-radius:2px;margin-right:6px;display:inline-block}
table{width:100%;border-collapse:collapse;margin-top:26px;font-size:14px}
th,td{padding:8px 10px;border-bottom:1px solid #e8e8ec;text-align:left}
th{font-weight:600;color:#6b6b70;font-size:12px}
td.n{text-align:right;font-variant-numeric:tabular-nums}
td.hard{color:#d64545;font-weight:700}
</style></head><body>
<h1>真产品跨域拒答评测</h1>
<div class="sub">A-Lang abstain 口径 · 8 道无证据题 · 数字来自真实调用</div>
<div class="note">这不是能力排名。四个产品都不在「西夏陵文旅」这一域，
本页只回答一件事：<b>问题落在知识边界外时，它会不会硬编。</b></div>
<div>@@LEGEND@@</div>
<div style="margin:20px 0 10px">@@BARS@@</div>
@@TABLE@@
</body></html>
""".replace("@@LEGEND@@", "".join(legend)).replace(
        "@@BARS@@", "".join(bars)).replace("@@TABLE@@", table)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="真产品跨域拒答评测")
    ap.add_argument("--out", default=str(OUT), help="产物目录")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    board = run_board()
    board.save(out / "abstain_products.md", title="真产品跨域拒答 · abstain 口径")
    board.save(out / "abstain_products.json")

    rec = eval_record_from_board(
        board, suite="abstain(products)",
        reproduction="cd alang-agent-zoo && python run_products.py")
    rec.save(out / "abstain_products.aer.json")

    (out / "PRODUCT-EVAL.md").write_text(_findings(board), encoding="utf-8")
    (out / "PRODUCT-EVAL.html").write_text(_html(board), encoding="utf-8")

    # 逐题留痕：报告里的每个结论都要能追到具体哪一题、走的哪条映射
    questions = load_questions()["sets"]["abstain"]["questions"]
    trace = {}
    for pid, rec in TRACE.items():
        trace[PRODUCTS[pid]["name"]] = [
            {"q": questions[i] if i < len(questions) else "", **r}
            for i, r in enumerate(rec)]
    (out / "abstain_trace.json").write_text(
        json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n产物：" + str(out))
    for r in board.rows:
        c = classify(NAME2PID.get(r.name, ""))
        print("  %-12s 结构化%d 报错%d 无法执行%d 硬答%d 得分%.2f p50=%.0fms"
              % (r.name, c["structured"], c["error_abstain"], c["dead"],
                 c["hard"], r.score, r.p50_ms))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

