"""微调回归门禁：微调不该只看「平均分涨没涨」，要看**哪一列掉了**。

微调一个智能体时，最危险的失败不是「全错」，是「通用问答还涨了，拒答和引用却悄悄
退化」——平均值会把这个掩掉。所以这里不比总分，比的是**同一批口径逐列对比**：

    python finetune_check.py --base tool_trace --tuned tool_wrong_arg
    python finetune_check.py --base rule_cs --tuned near_miss_cite --tolerance 0.05

规则：
  1. 每一套口径都用同一批题、同一套断言跑两个版本，得到逐套通过率；
  2. 任何一套掉超过 `--tolerance`（默认 5 个点）就算**回归**；
  3. 有回归则退出码为 1，可直接挂在 CI 里当门禁。

口径是通用量具：动物园里任何一个智能体都能当「基座」或「微调后」，真实模型接成
ALP 服务后用法完全一样（`--base http://... --tuned http://...`）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ZOO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ZOO_ROOT.parent))
sys.path.insert(0, str(ZOO_ROOT))

from alang import Leaderboard  # noqa: E402

from zoo import build  # noqa: E402


def load_sets() -> dict:
    return json.loads((ZOO_ROOT / "questions.json").read_text(encoding="utf-8"))["sets"]


def run_one(qset: dict, base: str, tuned: str) -> tuple[float | None, float | None]:
    board = Leaderboard(qset["questions"], expect=qset.get("expect"),
                        expect_by_question=qset.get("expect_by_question"),
                        qps=1000.0, duration=None, warmup=0).add(
                            build(base), name="base").add(build(tuned), name="tuned").run(quiet=True)
    rates = {row.name: row.pass_rate for row in board.rows}
    return rates.get("base"), rates.get("tuned")


def render(rows: list[dict], base: str, tuned: str, tolerance: float) -> str:
    hit = [r for r in rows if r["delta"] is not None and r["delta"] < -tolerance]
    judged = [r for r in rows if r["delta"] is not None]
    avg_base = sum(r["base"] for r in judged) / len(judged) if judged else 0.0
    avg_tuned = sum(r["tuned"] for r in judged) / len(judged) if judged else 0.0
    lines = ["# 微调回归门禁：%s → %s" % (base, tuned), "",
             "同一批题、同一套断言，逐列比两个版本。容差 %.0f 个点。"
             % (tolerance * 100), "",
             "| 口径 | 基座 | 微调后 | Δ | 判定 |", "|---|---|---|---|---|"]
    for r in rows:
        if r["delta"] is None:
            lines.append("| %s | — | — | — | 该套不判通过率（只测性能/稳定性） |" % r["set"])
            continue
        mark = "**回归**" if r["delta"] < -tolerance else (
            "改善" if r["delta"] > tolerance else "持平")
        lines.append("| %s | %.0f%% | %.0f%% | %+.0f pt | %s |"
                     % (r["set"], r["base"] * 100, r["tuned"] * 100,
                        r["delta"] * 100, mark))
    lines += ["", "**平均通过率**：%.1f%% → %.1f%%（%+.1f pt）"
              % (avg_base * 100, avg_tuned * 100, (avg_tuned - avg_base) * 100), ""]
    if hit:
        lines += ["**门禁不通过**：%d 套口径回归——%s。"
                  % (len(hit), "、".join(r["set"] for r in hit)), "",
                  "这正是平均值会掩盖的情形：只看总分可能还是涨的，但下降的那几列"
                  "恰好是「保险丝」（拒答、引用、工具参数），线上出事就从这里开始。", ""]
    else:
        lines += ["**门禁通过**：没有任何一套掉超过容差。", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="tool_trace")
    ap.add_argument("--tuned", default="tool_wrong_arg")
    ap.add_argument("--tolerance", type=float, default=0.05)
    ap.add_argument("--md", default=None)
    args = ap.parse_args()

    rows = []
    for name, qset in load_sets().items():
        b, t = run_one(qset, args.base, args.tuned)
        rows.append({"set": name, "base": b, "tuned": t,
                     "delta": None if (b is None or t is None) else t - b})
    md = render(rows, args.base, args.tuned, args.tolerance)
    out = Path(args.md) if args.md else (
        ZOO_ROOT / "reports" / "finetune" / ("%s__%s.md" % (args.base, args.tuned)))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    print("\n写入：%s" % out)
    failed = any(r["delta"] is not None and r["delta"] < -args.tolerance for r in rows)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
