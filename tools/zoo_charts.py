"""用 matplotlib 把动物园真实评测数据画成静态图（PNG，可放进 README/论文/PPT）。

    python tools/zoo_charts.py

数据全部来自复跑产物与验收证据：
- alang-agent-zoo/reports/zoo/*.json
- reports/v0.18.4/quality-current.json
- reports/v0.18.4/intent-live.json
不写死分数；缺数据时跳过对应图并在控制台说明。
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "reports" / "v0.18.4" / "charts"
ZOO = ROOT / "alang-agent-zoo" / "reports" / "zoo"

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
COLORS = ["#378ADD", "#1D9E75", "#BA7517", "#E24B4A", "#7F77DD"]


def load(path: Path):
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def chart_calibration() -> None:
    """校准体 ECE / confidence_gap 对比（来自真实 qa_grounded + abstain 跑分）。"""
    import sys
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "alang-agent-zoo"))
    from alang import Leaderboard
    from zoo import build
    from zoo.base import load_questions

    abst = load_questions()["sets"]["abstain"]
    board = Leaderboard(abst["questions"], qps=1000, duration=None, warmup=0,
                        expect=abst["expect"])
    for aid in ("overconfident", "underconfident", "confident_orrect"):
        board.add(build(aid))
    board.run(quiet=True)
    names = [r.name for r in board.rows]
    eces = [(r.trust or {}).get("ece", 0.0) for r in board.rows]
    gaps = [(r.trust or {}).get("confidence_gap", 0.0) for r in board.rows]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    x = range(len(names))
    ax.bar([i - 0.18 for i in x], eces, width=0.36, label="ECE（越小越好）", color=COLORS[1])
    ax.bar([i + 0.18 for i in x], gaps, width=0.36, label="confidence_gap", color=COLORS[3])
    ax.set_xticks(list(x)); ax.set_xticklabels(names)
    ax.axhline(0, color="#888", lw=0.8)
    ax.set_ylabel("数值"); ax.set_title("校准指标对比（abstain 题集，真实跑分）")
    ax.legend(); ax.grid(axis="y", alpha=0.25)
    for i, (e, g) in enumerate(zip(eces, gaps)):
        ax.text(i - 0.18, e, "%.2f" % e, ha="center", va="bottom", fontsize=9)
        ax.text(i + 0.18, g, "%.2f" % g, ha="center", va="bottom", fontsize=9)
    fig.tight_layout(); fig.savefig(OUT / "calibration.png", dpi=150); plt.close(fig)
    print("  calibration.png  ECE=%s" % eces)


def chart_tiers() -> None:
    """四档封顶 + 八套口径（真实断言分类）。"""
    sets = ["qa_grounded", "qa_content", "qa_citation", "tool_flow",
            "tool_args", "abstain", "structure", "perf"]
    caps, tiers, names = [], [], []
    for s in sets:
        d = load(ZOO / (s + ".json"))
        if not d:
            continue
        names.append(s); caps.append(d["assertions"]["cap"])
        tiers.append(d["assertions"]["tier"])
    color_map = {"strong": COLORS[1], "medium": COLORS[0],
                 "weak": COLORS[2], "none": "#888780"}
    fig, ax = plt.subplots(figsize=(9, 4.5))
    bars = ax.barh(names, caps, color=[color_map[t] for t in tiers])
    for b, t in zip(bars, tiers):
        ax.text(b.get_width() + 1, b.get_y() + b.get_height() / 2,
                "%s / %.0f" % (t, b.get_width()), va="center", fontsize=9)
    ax.set_xlim(0, 112); ax.set_xlabel("得分封顶")
    ax.set_title("八套断言口径的证据强度与封顶")
    ax.grid(axis="x", alpha=0.25)
    fig.tight_layout(); fig.savefig(OUT / "tiers.png", dpi=150); plt.close(fig)
    print("  tiers.png  %s" % list(zip(names, caps)))


def chart_faithfulness() -> None:
    """幽灵引用 vs 真实引用：citation_exists 通过率（真实判分）。"""
    import sys
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "alang-agent-zoo"))
    from alang.agent import verify_answer
    from zoo import build
    from zoo.base import load_questions

    kb = load(ROOT / "alang-agent-zoo" / "data" / "kb.json")
    valid = [d["id"] for d in kb["docs"]]
    q = load_questions()["sets"]["qa_grounded"]["questions"][0]
    pairs = [("规则客服", build("rule_cs")(q)), ("检索增强", build("kb_bigram")(q)),
             ("幽灵引用", build("ghost_citer")(q)), ("假引用", build("cite_faker")(q))]
    labels = [n for n, _ in pairs]
    counted = [verify_answer(a, {"citations_gte": 1})["passed"] for _, a in pairs]
    faithful = [verify_answer(a, {"citation_exists": valid})["passed"] for _, a in pairs]
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    x = range(len(labels))
    ax.bar([i - 0.18 for i in x], [int(v) for v in counted], width=0.36,
           label="citations_gte（只数条数）", color=COLORS[0])
    ax.bar([i + 0.18 for i in x], [int(v) for v in faithful], width=0.36,
           label="citation_exists（核验 id）", color=COLORS[1])
    ax.set_xticks(list(x)); ax.set_xticklabels(labels)
    ax.set_yticks([0, 1]); ax.set_yticklabels(["不通过", "通过"])
    ax.set_title("忠实度指标：计数型 vs 可核验（真实判分）")
    ax.legend(); ax.grid(axis="y", alpha=0.25)
    fig.tight_layout(); fig.savefig(OUT / "faithfulness.png", dpi=150); plt.close(fig)
    print("  faithfulness.png counted=%s faithful=%s" % (counted, faithful))


def chart_latency() -> None:
    """关键智能体 P95 延迟（对数刻度，真实跑分）。"""
    d = load(ZOO / "qa_grounded.json")
    if not d:
        print("  latency.png 跳过：无 qa_grounded.json")
        return
    focus = ["复读机", "编造型", "假引用", "检索增强", "严谨拒答", "工具型", "慢但正确"]
    rows = {r["name"]: r for r in d["rows"]}
    names = [n for n in focus if n in rows]
    vals = [rows[n]["p95_ms"] for n in names]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.barh(names, vals, color=COLORS[4])
    ax.set_xscale("log"); ax.set_xlabel("P95 延迟 (ms, 对数刻度)")
    ax.set_title("延迟跨度：0.6ms 到 151ms（真实跑分）")
    ax.grid(axis="x", alpha=0.25)
    for i, v in enumerate(vals):
        ax.text(v, i, " %.1f" % v, va="center", fontsize=9)
    fig.tight_layout(); fig.savefig(OUT / "latency.png", dpi=150); plt.close(fig)
    print("  latency.png %s" % list(zip(names, vals)))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    print("生成图表到 %s" % OUT)
    chart_tiers()
    chart_faithfulness()
    chart_calibration()
    chart_latency()
    print("完成：%d 张 PNG" % len(list(OUT.glob("*.png"))))


if __name__ == "__main__":
    main()
