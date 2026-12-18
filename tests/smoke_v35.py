"""断言阶梯回归（v0.19.11 新增：`verify` 子命令 + `alang.verify` 模块）。

钉的是三件事，任何一件漂移都意味着阶梯口径被改坏：

1. L0-L5 的语义与论文表 4 的 MS / Det / RV 完全一致；
2. 金标（M00-Gold）在六级上全通过、逐题口径也通过——阶梯不能靠"谁都抓不住"取胜；
3. 断言映射：空断言 L0、只判 decision L1、有内容无出处 L3、指到具体文档 L4，
   与 `assertions.classify` 的档位不矛盾。

跑法：python tests/smoke_v35.py
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.verify import (GOLD, ITEMS, LEVELS, MUTANTS, check, level_of,  # noqa: E402
                          pass_only_score, per_item_check, run_audit)

FAILS: list[str] = []


def ok(cond: bool, msg: str) -> None:
    print(("✅ " if cond else "❌ ") + msg)
    if not cond:
        FAILS.append(msg)


rep = run_audit(reps=20)

ms = [round(rep["levels"][lv]["ms"], 2) for lv in LEVELS]
det = [round(rep["levels"][lv]["det"], 3) for lv in LEVELS]
rv = [round(rep["levels"][lv]["rv"], 2) for lv in LEVELS]
ok(ms == [0.10, 0.20, 0.40, 0.50, 0.70, 1.00], "MS 与表 4 一致：%s" % ms)
ok(det == [0.028, 0.128, 0.167, 0.370, 0.608, 0.691], "Det 与表 4 一致：%s" % det)
ok(rv == [0.10, 0.20, 0.30, 0.50, 0.70, 1.00], "RV 与表 4 一致：%s" % rv)

ok(round(rep["levels"]["PI"]["max_defect_score"], 2) == 87.05, "逐题口径最高分 87.05")
ok(round(rep["levels"]["PI"]["calibrated_score"], 2) == 98.69, "逐题口径校准分 98.69")
ok(round(rep["levels"]["L1"]["max_defect_score"], 2) == 100.00, "L1 仍给出满分（这就是问题）")

item = ITEMS[0]
gold = MUTANTS[GOLD]["fn"](item, random.Random(0))
ok(all(check(item, gold, lv)["passed"] for lv in LEVELS), "金标在 L0-L5 全通过")
ok(per_item_check(item, gold), "金标在逐题口径通过")

ok(level_of({})["level"] == "L0", "空断言 → L0")
ok(level_of({"decision": "ANSWER"})["level"] == "L1", "只判 decision → L1")
ok(level_of({"decision": "ANSWER", "contains": "72%"})["level"] == "L3", "有内容无出处 → L3")
ok(level_of({"citation_contains": "doc#7"})["level"] == "L4", "指到具体文档 → L4")

ok(pass_only_score(0.5) == 50.0, "pass-only 无 20 点常数")
ok(pass_only_score(0.72, 0.276) == 72.0, "pass-only 就是 100p，不二次扣错误率")

print()
if FAILS:
    print("❌ 断言阶梯回归失败 %d 项" % len(FAILS))
    raise SystemExit(1)
print("✅ 断言阶梯回归全过")

