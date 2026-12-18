"""钉死 verify 模块与论文表 4 / 表 5 的一致性。

这五个数一旦漂移，就意味着阶梯语义或变异体定义被改坏了：
MS(L0..L5) = .10 .20 .40 .50 .70 1.00
Det        = .028 .128 .167 .370 .608 .691
RV         = .10 .20 .30 .50 .70 1.00
PI 口径的 max / calib = 87.05 / 98.69
"""
from __future__ import annotations

import random
import unittest

from alang.agent import Answer
from alang.verify import (GOLD, ITEMS, LEVELS, MUTANTS, check, level_of,
                          pass_only_score, per_item_check, run_audit)


class VerifyLadderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rep = run_audit(reps=20)

    def test_ladder_shape(self):
        self.assertEqual(LEVELS, ["L0", "L1", "L2", "L3", "L4", "L5"])
        self.assertEqual(len(ITEMS), 38)
        self.assertEqual(len(MUTANTS), 14)

    def test_audit_reproduces_paper_table4(self):
        rep = self.rep
        ms = [round(rep["levels"][lv]["ms"], 2) for lv in LEVELS]
        det = [round(rep["levels"][lv]["det"], 3) for lv in LEVELS]
        rv = [round(rep["levels"][lv]["rv"], 2) for lv in LEVELS]
        self.assertEqual(ms, [0.10, 0.20, 0.40, 0.50, 0.70, 1.00])
        self.assertEqual(det, [0.028, 0.128, 0.167, 0.370, 0.608, 0.691])
        self.assertEqual(rv, [0.10, 0.20, 0.30, 0.50, 0.70, 1.00])

    def test_pi_column_and_calibration(self):
        rep = self.rep
        self.assertEqual(round(rep["levels"]["PI"]["max_defect_score"], 2), 87.05)
        self.assertEqual(round(rep["levels"]["PI"]["calibrated_score"], 2), 98.69)
        self.assertEqual(round(rep["levels"]["L1"]["max_defect_score"], 2), 100.00)
        self.assertEqual(round(rep["levels"]["L1"]["calibrated_score"], 2), 94.75)

    def test_gold_passes_every_rung(self):
        item = ITEMS[0]
        gold = MUTANTS[GOLD]["fn"](item, random.Random(0))
        for lv in LEVELS:
            self.assertTrue(check(item, gold, lv)["passed"], "金标不该在 %s 上失败" % lv)
        self.assertTrue(per_item_check(item, gold))

    def test_level_mapping_matches_assertion_tiers(self):
        self.assertEqual(level_of({})["level"], "L0")
        self.assertEqual(level_of({"decision": "ANSWER"})["level"], "L1")
        self.assertEqual(level_of({"decision": "ANSWER", "contains": "72%"})["level"], "L3")
        self.assertEqual(level_of({"citation_contains": "doc#7"})["level"], "L4")

    def test_l3_contains_l2(self):
        """每一级包含更低级的检查：L3 不能绕过 L2 的主题词检查。"""
        item = ITEMS[0]
        answer = Answer(
            text="支持7天，商品需保留吊牌与包装。",
            decision="ANSWER",
            citations=[{"source": item["source_doc"], "quote": item["source_quote"]}],
            latency_ms=10,
        )
        self.assertFalse(check(item, answer, "L2")["passed"])
        self.assertFalse(check(item, answer, "L3")["passed"])

    def test_pass_only_is_exactly_100p(self):
        self.assertEqual(pass_only_score(1.0), 100.0)
        self.assertEqual(pass_only_score(0.5), 50.0)
        # 论文表 5：Flaky 的 0.72 就是 72.00，不能再乘 (1-e)^2。
        self.assertEqual(pass_only_score(1.0, 0.5), 100.0)
        self.assertEqual(pass_only_score(0.72, 0.276), 72.0)


if __name__ == "__main__":
    unittest.main()



