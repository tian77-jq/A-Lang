"""阶梯门禁 + 跨厂商横评回归（v0.19.10 增补）。

两件事各有各的坑：

1. `pipeline --require-level`：默认 `{"no_error": true}` 只到 L1。如果门禁写成
   "看总体分"，0.8 分的管线会假装自己合格——这里钉住"分再高也得被拦"。
2. `tools/xvendor.py` 的统计口径：τ 用整数反转对算、p 用 8! 精确枚举双侧。
   这两个数一漂移，论文表 6 就对不上了。

跑法：python tests/smoke_v36.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.verify import ITEMS, LEVELS, level_of  # noqa: E402
from tools.xvendor import kendall, summarize  # noqa: E402

FAILS: list[str] = []


def ok(cond: bool, msg: str) -> None:
    print(("✅ " if cond else "❌ ") + msg)
    if not cond:
        FAILS.append(msg)


# 1) 门禁：默认断言只到 L1，L4 必须拦住
ok(level_of({"no_error": True})["level"] == "L1", "默认断言 → L1")
ok(level_of({"citation_contains": "doc#7"})["level"] == "L4", "引用断言 → L4")

with tempfile.TemporaryDirectory() as tmp:
    proc = subprocess.run(
        [sys.executable, "-m", "alang", "pipeline", "--stage", "harness",
         "--duration", "0.2", "--out", tmp, "--require-level", "L4"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    out = (proc.stdout or "") + (proc.stderr or "")
    ok(proc.returncode == 1, "L1 断言过 L4 门禁时退出码 1（实际 %s）" % proc.returncode)
    ok("门禁：未通过" in out, "输出里明写「门禁：未通过」")
    ok("要 L4" in out, "输出里写明要求哪一级")

    # --cap-score：总分必须从 100 压到 72（weak 封顶），否则"总分"仍会被误读
    proc = subprocess.run(
        [sys.executable, "-m", "alang", "pipeline", "--stage", "harness",
         "--duration", "0.2", "--out", tmp, "--cap-score"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    out = (proc.stdout or "") + (proc.stderr or "")
    ok("**总分 72.0 / 100" in out, "weak 断言下总分被封顶到 72.0")
    ok("原始 100.0 → 72.0" in out, "输出里保留原始分与被截断的事实")

    # 门禁通过：强断言应拿到 L4，且明确写"门禁：通过"
    proc = subprocess.run(
        [sys.executable, "-m", "alang", "pipeline", "--stage", "harness",
         "--duration", "0.2", "--out", tmp, "--expect",
         '{"citation_contains":"doc#1"}', "--require-level", "L4"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    out = (proc.stdout or "") + (proc.stderr or "")
    ok("断言阶梯：L4" in out and "门禁：通过" in out, "强断言拿到 L4 且门禁通过")

# 2) 跨厂商：论文 8 个模型的结果必须能离线复算
paper = json.loads((ROOT / "tools" / "data" / "xvendor_paper.json").read_text(
    encoding="utf-8"))
rows = paper["models"]
ok(len(rows) == 8, "缓存里有 8 个模型")
ok(len(ITEMS) == 38, "题量 38")
ok(len(rows) * len(ITEMS) * paper["reps"] == 912, "调用量 8×38×3 = 912")

rep = summarize(rows)
ok(rep["tau_L1_L5"] == [0.6429, 0.0312], "τ(L1,L5)=0.6429，双侧 p=0.0312（实际 %s）"
   % (rep["tau_L1_L5"],))
ok(rep["discordant_pairs"] == 5 and rep["pairs_total"] == 28, "反转 5/28 对")
ok(rep["min_drop_pts"] == 15.35 and rep["max_drop_pts"] == 29.39, "掉落区间 15.35–29.39")
ok(rep["all_drop_positive"], "8 个模型 L1→L5 全部为正掉落")
ok(rep["rank_L1"][0] == 1 and rep["rank_L5"][5] == 2, "qwen-long 从第 5 升到第 2（排名被改写）")

tau, p, d = kendall([1, 2, 3, 4], [1, 2, 3, 4])
ok((tau, d) == (1.0, 0) and p <= 1.0, "完全一致时 τ=1")
tau, p, d = kendall([1, 2, 3, 4], [4, 3, 2, 1])
ok((tau, d) == (-1.0, 6), "完全相反时 τ=−1")

# 并列：名次取平均、τ 用 τ-b；否则 6 模型里两组同分会被算成"不同名次"
tied = [{"family": "Q", "model": "a", "L1": 90, "L5": 50},
        {"family": "Q", "model": "b", "L1": 80, "L5": 40},
        {"family": "Q", "model": "c", "L1": 80, "L5": 30},
        {"family": "Q", "model": "d", "L1": 70, "L5": 20}]
r_tied = summarize(tied)
ok(r_tied["rank_L1"] == [1, 2.5, 2.5, 4], "并列名次取平均：%s" % (r_tied["rank_L1"],))

# 3) 阶梯层级本身
ok(LEVELS == ["L0", "L1", "L2", "L3", "L4", "L5"], "六级顺序未被改")

print()
if FAILS:
    print("❌ 门禁/横评回归失败 %d 项" % len(FAILS))
    raise SystemExit(1)
print("✅ 门禁与跨厂商横评回归全过")
