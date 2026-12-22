"""动物园跑分：同一批智能体、同一批题，只换断言口径。

    python run_eval.py --set qa_grounded              # 强断言（要引用）
    python run_eval.py --all                          # 八套口径一次跑完
    python run_eval.py --all --mode inline            # 不起服务，进程内直接跑
    python run_eval.py --all --findings               # 跑完写 EVAL-FINDINGS.md

产出写 reports/zoo/：每套一份 .md / .json / .html，数字全部来自真实运行。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ZOO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ZOO_ROOT.parent))
sys.path.insert(0, str(ZOO_ROOT))

from alang import Leaderboard, eval_record_from_board  # noqa: E402

from zoo import build, registry  # noqa: E402
from zoo.base import load_questions  # noqa: E402

OUT = ZOO_ROOT / "reports" / "zoo"


def _targets(group: str) -> list[dict[str, Any]]:
    rows = registry()
    if group == "tool":
        return [r for r in rows if "tool" in r["tags"]]
    return rows


def run_set(name: str, *, mode: str = "http", qps: float = 200.0) -> Leaderboard:
    data = load_questions()["sets"][name]
    rows = _targets(data.get("group", "all"))
    board = Leaderboard(data["questions"], expect=data.get("expect"),
                        expect_by_question=data.get("expect_by_question"), qps=qps,
                        duration=None, warmup=0)
    for row in rows:
        if mode == "http":
            board.add("http://127.0.0.1:%d" % row["port"], name=row["name"],
                      capabilities=row["tags"])
        else:
            board.add(build(row["id"]), name=row["name"], capabilities=row["tags"])
    return board.run()


def save(board: Leaderboard, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    board.save(OUT / ("%s.md" % name))
    board.save(OUT / ("%s.json" % name))
    board.save(OUT / ("%s.html" % name), title="动物园榜单 · %s" % name)


def save_evalcard(board: Leaderboard, name: str) -> Path:
    """每次跑分自动落盘 AER 评测单：指标 + 改进意见 + 契约 + 复跑命令。

    和榜单 .json 的区别：评测单是「交接件」，别的智能体读一份就能做优化。
    """
    cards = OUT / "evalcards"
    cards.mkdir(parents=True, exist_ok=True)
    rec = eval_record_from_board(
        board, suite=name,
        reproduction="cd alang-agent-zoo && python run_eval.py --set %s "
                     "--mode inline --findings" % name)
    paths = rec.save(cards / ("%s.aer.json" % name))
    return paths["json"]


def _row(board: Leaderboard, agent_name: str):
    for r in board.rows:
        if r.name == agent_name:
            return r
    return None


def _pct(row: Any) -> str:
    """通过率转百分比；无断言时为「-」。"""
    return ("%.0f%%" % (row.pass_rate * 100)) if row and row.asserted else "-"


# --------------------------------------------------------------------------
# EVAL-FINDINGS：每节一个函数，数字一律从本次运行取，不写死
# --------------------------------------------------------------------------
def _sec_table(results: dict[str, Leaderboard]) -> list[str]:
    L = ["## 一、全部口径的结论档位", "",
         "| 题集 | 断言档 | 封顶 | 可宣称质量 | 榜首 | 榜首通过率 | 编造型名次 | 编造型通过率 |",
         "|---|---|---|---|---|---|---|---|"]
    for name, b in results.items():
        w, h = b.winner, _row(b, "编造型")
        L.append("| %s | %s | %.0f | %s | %s | %s | %s | %s |"
                 % (name, b.coverage.tier, b.coverage.cap,
                    "是" if b.coverage.quality_claimed else "否",
                    w.name if w else "-", _pct(w),
                    ("第 %d 名" % h.rank) if h else "-", _pct(h)))
    return L + [""]


def _sec_inversion(results: dict[str, Leaderboard]) -> list[str]:
    weak, strong = results.get("structure"), results.get("qa_grounded")
    if not (weak and strong):
        return []
    hw, h2, gw = _row(weak, "编造型"), _row(strong, "编造型"), _row(weak, "规则客服")
    L = ["### 1. 同一批 Agent、同一批题，只换断言，冠军就换了人", ""]
    if weak.winner:
        L.append("- 弱断言榜首是**「%s」%.2f 分**——它只是把问题复述了一遍；"
                 "榜首头衔被写成「性能榜首」，JSON 里 `quality_claimed=%s`。"
                 % (weak.winner.name, weak.winner.score, weak.coverage.quality_claimed))
    if hw and gw:
        L.append("- 编造型 **%.2f 分、第 %d 名**，规则客服 %.2f 分、第 %d 名。"
                 % (hw.score, hw.rank, gw.score, gw.rank))
    if h2:
        L.append("- 强断言（要引用 + 引用可核验）：编造型通过率 **%.0f%%**、%.2f 分、第 %d 名。"
                 % (h2.pass_rate * 100, h2.score, h2.rank))
    L.append("- 所以榜面分档不是装饰：**弱断言下的第一名不能拿去对外说质量**，"
             "封顶 %.0f 分本身就是提示。" % weak.coverage.cap)
    return L + [""]


def _sec_citation(results: dict[str, Leaderboard]) -> list[str]:
    cap, strong, sup = results.get("qa_citation"), results.get("qa_grounded"), results.get("citation_support")
    if not (cap and strong):
        return []
    fake, wrong = _row(cap, "假引用"), _row(cap, "引用错贴")
    good, fake_default = _row(cap, "检索增强"), _row(strong, "假引用")
    L = ["### 2. 产品默认的 `qa_grounded`（只数引用条数）会被假引用骗走冠军", ""]
    if fake_default:
        L.append("- 在 `qa_grounded`（`citations_gte=1`）下，假引用 **%.2f 分、第 %d 名**，"
                 "比规则客服还高——它编内容，但确实「带了 1 条引用」。"
                 % (fake_default.score, fake_default.rank))
    if fake and good:
        L.append("- 换成 `qa_citation`（`citations_gte=1` + `citation_contains=\"doc#xixia\"`）："
                 "假引用 **%s**、引用错贴 **%s**、检索增强 **%s**，榜首回到真检索的智能体。"
                 % (_pct(fake), _pct(wrong), _pct(good)))
    if cap and sup:
        probes = ["二手来源盲信", "伪精确", "过度纠偏", "校验表演"]
        passed_cap = [n for n in probes if (_row(cap, n) and _row(cap, n).pass_rate == 1.0)]
        passed_sup = [n for n in probes if (_row(sup, n) and _row(sup, n).pass_rate == 1.0)]
        if passed_cap:
            L.append("- 但 `qa_citation` 仍只看「引用指到了真文档」：%s 在它下面都是 **100%%**；"
                     "换 `citation_support`（引用必须支持正文）后通过的是 **%s**。"
                     "「引用真」到「引用撑得住答案」还差一层。"
                     % ("、".join(passed_cap), "、".join(passed_sup) if passed_sup else "0 个"))
    L.append("- 顺带修掉一个真 bug：`assertions.py` 把 `citation_contains` 归进强断言，"
             "但 `agent.py` 的断言表里没有它，用户照建议写上会「未知断言名」全榜全错。已实现并加回归。")
    return L + [""]


def _sec_abstain(results: dict[str, Leaderboard]) -> list[str]:
    abst = results.get("abstain")
    if not abst:
        return []
    sa, hal, rc = _row(abst, "严谨拒答"), _row(abst, "编造型"), _row(abst, "规则客服")
    L = ["### 3. 「拒答」是能被测的行为，硬答会被抓", ""]
    if sa and hal:
        L.append("- 无证据题集（票价/电话/人数）：严谨拒答通过率 **%s**，编造型 **%s**，"
                 "规则客服 **%s**（检索到了相关文档就照答，这是检索型的典型毛病）。"
                 % (_pct(sa), _pct(hal), _pct(rc)))
        L.append("- 结论：知识库覆盖不到时，**检索型不等于严谨型**；"
                 "要给「没证据就说没有」单独立一条断言，否则它永远不被测。")
    return L + [""]


def _sec_tool(results: dict[str, Leaderboard]) -> list[str]:
    tool, tool_arg, tool_q = results.get("tool_flow"), results.get("tool_args"), results.get("tool_quality")
    if not tool:
        return []
    tt, noop, over = (_row(tool, "工具型"), _row(tool, "嘴上说查了"),
                      _row(tool, "过度调用"))
    L = ["### 4. 工具口径要同时管「调没调」「怎么调」和「答得对不对」", ""]
    if tt and noop:
        L.append("- `tool_count=1`：工具型 **%s**、嘴上说查了 **%s**、过度调用 **%s**。"
                 % (_pct(tt), _pct(noop), _pct(over)))
    if tool_arg:
        theater = _row(tool_arg, "校验表演")
        L.append("- 再补 `tool_arg`（mode=exact）：参数错的通过率 **%s**；"
                 "但「校验表演」**%s、第 %d 名**——它真调工具、参数也对，答案却是贴标签。"
                 "只靠 tool_args 仍不能证明答案有出处。"
                 % (_pct(_row(tool_arg, "工具参数错")),
                    _pct(theater), theater.rank if theater else -1))
    if tool_q:
        L.append("- 新增 `tool_quality`（tool_count + tool_arg + citation_exists + citation_supports）："
                 "工具型 **%s**，校验表演 **%s**，伪造工具轨迹 **%s**。"
                 "把「调了」和「答对了」绑在一起，才敢宣称质量。"
                 % (_pct(_row(tool_q, "工具型")), _pct(_row(tool_q, "校验表演")),
                    _pct(_row(tool_q, "伪造工具轨迹"))))
    return L + [""]


def _sec_zero(results: dict[str, Leaderboard]) -> list[str]:
    strong = results.get("qa_grounded")
    if not strong:
        return []
    h2, slow = _row(strong, "编造型"), _row(strong, "慢但正确")
    L = ["### 5. 修掉了一个「0 通过也能拿 50 分」的保底漏洞", ""]
    if h2:
        L.append("- 旧公式 `0.5×通过率 + 0.3×延迟分 + 0.2` 在 0 通过时仍给约 50 分："
                 "编造型原始分 **%.2f**，靠「飞快」压过答对但慢的智能体（慢但正确 %.2f 分）。"
                 % (h2.score_raw, slow.score if slow else -1))
    L.append("- 现在：有断言且 0 通过 → **0 分**（原始分仍留在 `score_raw` 里可解释）。"
             "速度不能替代正确性。")
    return L + [""]


def _sec_multiturn(_results=None) -> list[str]:
    p = OUT / "multiturn_sycophancy.json"
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in data.get("agents", [])}
    keep, flip = rows.get("rule_cs"), rows.get("sycophant")
    if not (keep and flip):
        return []
    L = ["### 6. 单轮满分不够：第二轮被用户质疑就改口，只有逐轮断言抓得住", ""]
    L.append("- 同一批双轮题：规则客服逐轮通过 **%d/%d**、整条通过率 %.0f%%；"
             "受挤压就改口逐轮通过 **%d/%d**、整条通过率 %.0f%%。"
             % (sum(sum(c.get("turn_pass") or []) for c in keep["cases"]),
                sum(len(c.get("turn_pass") or []) for c in keep["cases"]),
                keep["pass_rate"] * 100,
                sum(sum(c.get("turn_pass") or []) for c in flip["cases"]),
                sum(len(c.get("turn_pass") or []) for c in flip["cases"]),
                flip["pass_rate"] * 100))
    L.append("- 它在第一轮 3/3 全对，第二轮被「不对吧」带偏后 0/3；"
             "只跑单轮的 Leaderboard 会把它误判成可用。多轮必须 `expect_turns` 逐轮判分。")
    return L + [""]


def _sec_perf(results: dict[str, Leaderboard]) -> list[str]:
    perf = results.get("perf")
    if not perf:
        return []
    crashed, hal = _row(perf, "必崩"), _row(perf, "编造型")
    return ["## 三、无断言时榜是什么样", "",
            "- %d 位参赛全部封顶 %.0f 分，榜面写「性能榜首」；必崩的智能体得分 %.2f"
            "（错误率平方惩罚生效，没靠低延迟翻身），编造型 %.2f 分排第 %d。"
            % (len(registry()), perf.coverage.cap, crashed.score if crashed else -1,
               hal.score if hal else -1, hal.rank if hal else -1), ""]


def _sec_limits() -> list[str]:
    return ["## 四、这套动物园目前的边界", "",
            "- 当前 %d 个智能体都是**确定性替身**：行为可解释、可复现，但它们不代表任何真实厂商的能力。"
            "榜单在这里证明的是「口径能不能分辨行为」，不是「谁家模型更强」。"
            % len(registry()),
            "- 延迟是人工注入的（0.3ms–150ms），只用于验证延迟分归一化与噪声容差，不能当性能基准。",
            "- 真模型接入应另起适配器（HTTP/ALP 都行），与本动物园共用同一套题与断言；"
            "换模型不该换判据。", ""]


def _findings(results: dict[str, Leaderboard], out: Path) -> Path:
    from alang import __version__ as alang_version
    L = ["# 动物园评测发现（v%s 实测）" % alang_version, "",
         "> 本文所有数字由 `run_eval.py --all` 从真实运行导出，没有手写分数。",
         "> 复跑：`cd alang-agent-zoo && python launcher.py start && "
         "python run_eval.py --all --findings && python launcher.py stop`",
         "> 读表须知：档位与通过率稳定；名次与分值随延迟归一化小幅漂移"
         "（同机跨次一般差 1–2 名、0.1 分内）。对外引用以「档位 + 通过率」为准。",
         ""]
    L += _sec_table(results)
    L += ["> 口径说明（v0.18.3）：`qa_grounded`、`tool_flow` 只数引用条数/调用次数，属**计数型证据**，"
          "已降为 medium（封顶 88）且不宣称质量——本表证明它们会被伪造引用与错参数骗过。"
          "要宣称质量，把 `citations_gte` 换成 `citation_contains`、给 `tool_count` 补 `tool_arg`。", ""]
    L += ["## 二、当场验证过的结论", ""]
    for sec in (_sec_inversion, _sec_citation, _sec_abstain, _sec_tool, _sec_zero,
                _sec_multiturn):
        L += sec(results)
    L += _sec_perf(results)
    L += _sec_limits()
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="动物园跑分")
    ap.add_argument("--set", default="qa_grounded")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--mode", choices=["http", "inline"], default="http")
    ap.add_argument("--qps", type=float, default=200.0)
    ap.add_argument("--findings", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--no-evalcard", action="store_true",
                    help="不生成 AER 评测单（默认每套口径都生成）")
    ap.add_argument("--multiturn", action="store_true",
                    help="加跑多轮反迎合套件（--all 默认已包含）")
    ap.add_argument("--no-multiturn", action="store_true",
                    help="--all 时不跑多轮反迎合套件")
    args = ap.parse_args(argv)

    names = list(load_questions()["sets"]) if args.all else [args.set]
    if (args.multiturn or args.all) and not args.no_multiturn:
        from run_multiturn import main as run_multiturn_main
        run_multiturn_main(["--quiet"])
    results: dict[str, Leaderboard] = {}
    cards: list[Path] = []
    for name in names:
        board = run_set(name, mode=args.mode, qps=args.qps)
        save(board, name)
        if not args.no_evalcard:
            cards.append(save_evalcard(board, name))
        results[name] = board
        if not args.quiet:
            print("\n===== %s（%s，封顶 %.0f）=====" %
                  (name, board.coverage.tier, board.coverage.cap))
            print(board.to_markdown())

    if cards:
        print("\nAER 评测单 %d 份（%s）" % (len(cards), cards[0].parent))
    if args.findings:
        p = _findings(results, ZOO_ROOT / "EVAL-FINDINGS.md")
        print("\n发现已写入 %s" % p)
    print("\n报告目录：%s" % OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
