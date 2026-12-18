"""v0.19.0 指标体系增强的回归测试。

覆盖三块真实增量：
1. 9 个「声明了却没实现」的断言现在可执行（不再是未知断言名）
2. citation_exists（忠实度轻量版）：抓凭空捏造的引用 id
3. Leaderboard 的一致性(consistency)与校准(trust)指标：有数据时才出现，旧输出键不变
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alang import Answer, Leaderboard  # noqa: E402
from alang.agent import ASSERT_NAMES, verify_answer  # noqa: E402
from alang.assertions import classify  # noqa: E402

ok = 0


def check(cond: bool, label: str) -> None:
    global ok
    assert cond, "FAIL: " + label
    ok += 1
    print("  ok -", label)


def test_missing_assertions_now_work() -> None:
    """之前 9 个断言在 assertions.py 分类里，agent.py 却判「未知断言名」。"""
    ans = Answer(text="西夏陵位于银川市西郊", decision="ANSWER",
                 latency_ms=12.0, error=None,
                 raw={"status": "ok", "a": {"b": 7}})
    cases = [
        ("equals", "西夏陵位于银川市西郊", True),
        ("equals", "不存在的答案", False),
        ("regex", r"西夏陵.*银川", True),
        ("regex", "[", False),
        ("length_gte", 5, True),
        ("length_lte", 3, False),
        ("latency_ms", 20, True),
        ("json_field", {"path": "a.b", "equals": 7}, True),
        ("status", "ok", True),
    ]
    for name, expected, want in cases:
        got = verify_answer(ans, {name: expected})
        check(got["checks"][0]["passed"] == want,
              "%s 断言可执行且判分正确（期望 %s）" % (name, want))
        check("未知断言名" not in got["checks"][0]["detail"],
              "%s 不再报未知断言名" % name)


def test_all_declared_names_are_executable() -> None:
    """assertions.py 各分类声明的名字必须都在 ASSERT_NAMES 里。"""
    from alang import assertions as A
    declared = (A.STRUCTURAL_CHECKS | A.CONTENT_CHECKS |
                A.COUNTED_EVIDENCE_CHECKS | A.VERIFIABLE_EVIDENCE_CHECKS)
    missing = sorted(declared - ASSERT_NAMES)
    check(not missing, "分类声明的断言全部可执行（缺失=%s）" % missing)


def test_citation_exists_faithfulness() -> None:
    """借鉴 RAGAS faithfulness：引用 id 必须落在合法文档集合内。"""
    valid = ["xixia", "helan", "general"]
    good = Answer(text="答", citations=["doc#xixia", "doc#helan"])
    bad = Answer(text="答", citations=["doc#xixia", "doc#ghost-1998"])
    check(verify_answer(good, {"citation_exists": valid})["passed"],
          "合法引用通过 citation_exists")
    check(not verify_answer(bad, {"citation_exists": valid})["passed"],
          "凭空捏造的 doc#ghost-1998 被 citation_exists 抓住")
    check(verify_answer(bad, {"citation_exists": {"valid_ids": valid}})["passed"] is False,
          "citation_exists 支持 {valid_ids:[...]} 形式")
    cov = classify({"citation_exists": valid})
    check(cov.tier == "strong" and cov.quality_claimed,
          "citation_exists 被 classify 识别为 strong、可宣称质量")
    check(not verify_answer(good, {"citation_exists": []})["passed"],
          "空白名单视为配置错误而非默认通过")


def test_consistency_and_trust() -> None:
    """一致性用稳定/抖动后端对比；校准用不同置信度对比。"""
    import time

    call = {"n": 0}

    def flaky(question: str, turns=None, session=None) -> Answer:
        call["n"] += 1
        # duration=None 时每题每轮各调一次、顺序固定（4 题/轮）：
        # 用轮号决定整轮通过/失败 → 同一题跨轮结果必然抖动。
        round_no = (call["n"] - 1) // 4
        good = round_no % 2 == 0
        return Answer(text="答", decision="ANSWER" if good else "ABSTAIN",
                      confidence=0.9 if good else 0.2)

    board = Leaderboard(["q1", "q2", "q3", "q4"], qps=1000, duration=None,
                        warmup=0, expect={"decision": "ANSWER", "no_error": True},
                        repeat=4)
    board.add(flaky, name="抖动体")
    board.run(quiet=True)
    row = board.rows[0]
    d = row.to_dict()
    check("consistency" in d and d["consistency"] < 1.0,
          "repeat>1 时一致性字段出现且抖动体 < 1（值=%s）" % d.get("consistency"))
    check("trust" in d and "ece" in d["trust"],
          "自报置信度时校准字段出现且含 ece")
    check(d["trust"]["ece"] > 0.0,
          "置信度与通过率不一致时 ECE > 0（值=%s）" % d["trust"]["ece"])

    # 稳定后端 + repeat=1：不应出现新字段，旧键集合保持不变
    def stable(question: str, turns=None, session=None) -> Answer:
        return Answer(text="答", decision="ANSWER")

    b2 = Leaderboard(["q1"], qps=1000, duration=None, warmup=0,
                     expect={"decision": "ANSWER", "no_error": True})
    b2.add(stable, name="稳定体")
    b2.run(quiet=True)
    d2 = b2.rows[0].to_dict()
    check("consistency" not in d2 and "trust" not in d2,
          "repeat=1 且无置信度时不输出新字段（向后兼容）")
    base_keys = {"rank", "name", "score", "pass_rate", "p95_ms", "asserted", "notes"}
    check(base_keys <= set(d2), "旧榜核心字段集合未变")


def test_new_zoo_agents() -> None:
    """新增 4 个动物园智能体：校准失衡与引用伪造，必须能被新指标分辨。"""
    zoo_root = ROOT / "alang-agent-zoo"
    sys.path.insert(0, str(zoo_root))
    from zoo import build, registry  # noqa: E402
    from zoo.base import load_questions  # noqa: E402

    rows = registry()
    # v0.19.10 复核：动物园已从 24 体扩充到 30 体，这里只钉「至少覆盖当年新增的 24 体」
    check(len(rows) >= 24, "动物园至少 24 体（当前 %d）" % len(rows))
    for aid in ("overconfident", "underconfident", "confident_orrect", "ghost_citer"):
        check(build(aid).name is not None, "新智能体 %s 可 build" % aid)

    # citation_exists 抓幽灵引用：用全部合法 doc id 当白名单
    import json as _json
    kb = _json.loads((zoo_root / "data" / "kb.json").read_text(encoding="utf-8"))
    valid = [d["id"] for d in kb["docs"]]
    ghost = build("ghost_citer")("西夏陵有什么历史？")
    good = build("rule_cs")("西夏陵有什么历史？")
    check(not verify_answer(ghost, {"citation_exists": valid})["passed"],
          "幽灵引用体被 citation_exists 抓住")
    check(verify_answer(good, {"citation_exists": valid})["passed"],
          "规则客服的真实引用通过 citation_exists")

    # 用 qa_grounded 口径跑一轮，比较三者的 ECE（各自 confidence 已写入 Answer）
    # abstain 题集含无证据题：过度自信体硬编答案会过不了「应拒答」断言，
    # 但它仍报 0.95 置信度 → ECE 必然偏大；校准良好体按证据拒答，ECE 接近 0。
    abst = load_questions()["sets"]["abstain"]
    board = Leaderboard(abst["questions"], qps=1000, duration=None, warmup=0,
                        expect=abst["expect"])
    for aid in ("overconfident", "underconfident", "confident_orrect"):
        board.add(build(aid))
    board.run(quiet=True)
    trust = {r.name: r.trust for r in board.rows}
    check(all(t is not None for t in trust.values()),
          "三个校准体都产出 trust（自报置信度被采集）")
    eces = {k: v["ece"] for k, v in trust.items()}
    gaps = {k: v["confidence_gap"] for k, v in trust.items()}
    check(eces["过度自信"] > 0.3,
          "过度自信体 ECE 显著偏大（%.3f）" % eces["过度自信"])
    check(gaps["欠自信"] < 0,
          "欠自信体 confidence_gap 为负（%.3f）" % gaps["欠自信"])
    check(eces["校准良好"] < eces["过度自信"],
          "校准良好体 ECE 小于过度自信体（%.3f < %.3f）"
          % (eces["校准良好"], eces["过度自信"]))
    print("  ECE: %s" % eces)
    print("  gap: %s" % gaps)


if __name__ == "__main__":
    print("== 9 个补齐的断言 ==")
    test_missing_assertions_now_work()
    test_all_declared_names_are_executable()
    print("== citation_exists 忠实度 ==")
    test_citation_exists_faithfulness()
    print("== 一致性 + 校准 ==")
    test_consistency_and_trust()
    print("== 动物园新增智能体 ==")
    test_new_zoo_agents()
    print("\nsmoke_v26: %d checks passed" % ok)
