"""逐题断言回归（v0.19.10 新增：`expect_by_question` + `citation_supports` 加固）。

这一版改了三处，都是「口径本身可能在骗人」的地方，所以每条都要有测试钉住：

1. `press(expect_by_question=...)`：同一批题里每道题判自己的事实。
   全局断言打底、逐题覆盖同名键——否则逐题只补一条 `contains`，就会把全局的
   `decision`/`citation_supports` 静默丢掉，而报告上看不出来。
2. 通过率分母改成「真正判过的题数」。以前是 `passed / n`：逐题断言只覆盖一部分题时，
   没判的题会被算成不通过，分数凭空变低。
3. `citation_supports`：`min_span` 越界必须拒绝（0 等于关掉这条断言）、
   失败说明必须能看出「差多少」，以及「够长就停」不能被优化成错判。

跑法：python tests/smoke_v34.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import Agent, Answer, Leaderboard  # noqa: E402
from alang.agent import _chk_citation_supports, _lcs_len  # noqa: E402
from alang.press import _expect_for, press  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def fixed(mapping: dict[str, str], name: str = "fixed", cite: str | None = None) -> Agent:
    """按题给固定答案的智能体。

    注意必须走 `backend`：Agent.ask 调的是 `self._backend(...)`，直接覆写 answer()
    不会被压测路径调用——这也是上一版测试「全挂却看不出原因」的坑。
    """
    def backend(question: str, **_: object) -> Answer:
        cites = [cite] if cite else None
        return Answer(text=mapping.get(question, "不知道"), citations=cites,
                      decision="ANSWER")

    return Agent(backend, name=name, version="1.0.0", thread_safe=True)


DOC = "西夏陵位于宁夏回族自治区银川市西夏区贺兰山东麓，是西夏王朝的皇家陵寝。"
CORPUS = {"doc#xixia": DOC}


def t_expect_merge() -> None:
    """逐题断言必须「全局打底 + 逐题覆盖」，不能整体替换。"""
    glob = {"decision": "ANSWER", "no_error": True, "contains": "占位"}
    merged = _expect_for("Q1", glob, {"Q1": {"contains": "0.19.9"}})
    check("逐题断言：全局键保留", merged["decision"] == "ANSWER" and merged["no_error"] is True,
          repr(merged))
    check("逐题断言：同名键被逐题覆盖", merged["contains"] == "0.19.9", repr(merged))
    check("逐题断言：未命中的题回落全局", _expect_for("Q2", glob, {"Q1": {"x": 1}}) is glob)
    check("逐题断言：两者皆无则 None", _expect_for("Q2", None, None) is None)


def t_press_denominator() -> None:
    """只判一半的题时，分母是「判过的题数」，不是总请求数（旧实现会凭空扣分）。"""
    agent = fixed({"Q1": "版本 0.19.9", "Q2": "随便说说"})
    partial = press(agent, ["Q1", "Q2"], duration=None, qps=1000.0,
                    expect_by_question={"Q1": {"contains": "0.19.9"}})
    check("press：只有 1 题有判据时按 1 题算（不是 1/2）",
          partial.pass_rate == 1.0, "pass_rate=%r" % (partial.pass_rate,))
    both = press(agent, ["Q1", "Q2"], duration=None, qps=1000.0,
                 expect_by_question={"Q1": {"contains": "0.19.9"},
                                     "Q2": {"contains": "0.19.9"}})
    check("press：两题都判、只过一题 = 50%", both.pass_rate == 0.5,
          "pass_rate=%r" % (both.pass_rate,))
    nothing = press(agent, ["Q1"], duration=None, qps=1000.0)
    check("press：完全没有判据时不报通过率", nothing.pass_rate is None,
          "pass_rate=%r" % (nothing.pass_rate,))


def t_board_per_question() -> None:
    """只给逐题断言时，榜单也必须按「有断言」算，不能退化成性能榜。"""
    board = Leaderboard(["Q1", "Q2"], expect={"decision": "ANSWER"},
                        expect_by_question={"Q1": {"contains": "0.19.9"}},
                        qps=1000.0, duration=None, warmup=0)
    check("榜单：逐题断言也算有断言", board.asserted is True)
    # 并集里最强的是 contains（中断言），所以是 medium/88；关键是别落成 none/55
    check("榜单：强度按并集判（不落到无断言 55）",
          board.coverage.tier == "medium" and board.coverage.cap == 88,
          "%s/%s" % (board.coverage.tier, board.coverage.cap))
    board.add(fixed({"Q1": "版本 0.19.9", "Q2": "答"}, name="甲"), name="甲").run(quiet=True)
    board2 = Leaderboard(["Q1"], expect={"decision": "ANSWER"}, qps=1000.0,
                         duration=None, warmup=0).add(fixed({"Q1": "答"}), name="乙").run(quiet=True)
    check("榜单：add(name=...) 的标签生效", board.rows[0].name == "甲", board.rows[0].name)
    check("榜单：模型自带 name 仍可用", board2.rows[0].name == "乙", board2.rows[0].name)
    try:
        Leaderboard(["Q1"], expect_by_question={"不存在的题": {"contains": "x"}})
    except ValueError as e:
        check("榜单：题干对不上直接报错", "不在题集" in str(e), str(e))
    else:
        check("榜单：题干对不上直接报错", False, "没有抛错")


def t_citation_supports() -> None:
    ans_ok = Answer(text="西夏陵位于银川市西夏区贺兰山东麓。", citations=["doc#xixia"])
    ans_bad = Answer(text="2025 年 7 月列入《世界遗产名录》。", citations=["doc#xixia"])
    exp = {"corpus": CORPUS, "min_span": 0.4}
    ok, _ = _chk_citation_supports(ans_ok, exp)
    check("支持性：真支持通过", ok is True)
    bad, detail = _chk_citation_supports(ans_bad, exp)
    check("支持性：张冠李戴被拒", bad is False, detail)
    check("支持性：失败说明含「差多少」", "最长连续匹配" in detail, detail)
    ok0, d0 = _chk_citation_supports(ans_ok, {"corpus": CORPUS, "min_span": 0})
    check("支持性：min_span=0 被拒（等于关掉断言）", ok0 is False and "min_span" in d0, d0)
    ok1, d1 = _chk_citation_supports(ans_ok, {"corpus": CORPUS, "min_span": 1.5})
    check("支持性：min_span>1 被拒", ok1 is False and "min_span" in d1, d1)
    okc, dc = _chk_citation_supports(ans_ok, {"corpus": {}, "min_span": 0.4})
    check("支持性：空 corpus 被拒", okc is False and "corpus" in dc, dc)
    oku, _ = _chk_citation_supports(Answer(text="啥也没说", citations=["doc#ghost"]),
                                    {"corpus": CORPUS, "min_span": 0.4})
    check("支持性：引用全不在 corpus 被拒", oku is False)
    # 数字是最硬的锚：正文里的数字必须出现在文档里
    okn, dn = _chk_citation_supports(
        Answer(text="西夏陵位于银川，含 9 座帝陵。", citations=["doc#xixia"]),
        {"corpus": {"doc#xixia": "西夏陵位于银川，含 12 座帝陵。"}, "min_span": 0.3})
    check("支持性：数字对不上被拒", okn is False and "数字" in dn, dn)


def t_lcs_shortcut() -> None:
    """「够长就停」的提前返回不能改变判定：只要够 need 就返回 >= need。"""
    a = "西夏陵位于银川市西夏区贺兰山东麓" * 3
    b = "前缀" + "西夏陵位于银川市西夏区贺兰山东麓" + "后缀"
    full = _lcs_len(a, b)
    for need in (1, 5, len(b) - 4, full + 1):
        got = _lcs_len(a, b, need)
        check("LCS：need=%d 时结果一致" % need,
              (got >= need) == (full >= need) and got <= full, "got=%d full=%d" % (got, full))


def main() -> int:
    t_expect_merge()
    t_press_denominator()
    t_board_per_question()
    t_citation_supports()
    t_lcs_shortcut()
    print()
    if FAILS:
        print("❌ %d 项失败：" % len(FAILS))
        for f in FAILS:
            print("   - " + f)
        return 1
    print("✅ 逐题断言回归全过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
