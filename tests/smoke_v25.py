# -*- coding: utf-8 -*-
"""v0.18.2 冒烟自测：动物园（20 个真实智能体）+ 两处评分/断言修复。

这组测试回答一个问题：**榜上那些差别，是真的还是造出来的？**

1. **零通过不再有保底分**：旧公式下 `0.2 保底 + 0.3 延迟分` 让一个 0 通过的智能体
   拿到约 50 分，快就能压过答对但慢的。现在有断言且 0 通过 → 0 分。
2. **`citation_contains` 真的实现了**：v0.18.1 把它写进强断言清单，但断言表里没有，
   用户照建议写上去会「未知断言名」全错。
3. **动物园 20 个智能体端到端可跑**：既有进程内，也有真实 ALP HTTP（同一套题、同一断言）。
4. **口径决定结论**：同一批智能体，弱断言下编造型能进前二，强断言下必须掉到 0 通过。
"""
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("ALANG_LOCAL_ONLY", "1")

ROOT = Path(__file__).resolve().parents[1]
ZOO = ROOT / "alang-agent-zoo"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ZOO))

from alang import Answer, Leaderboard  # noqa: E402
from alang.agent import ASSERT_NAMES, verify_answer  # noqa: E402
from alang.protocol import alp_serve  # noqa: E402
from zoo import build, registry  # noqa: E402
from zoo.base import load_questions  # noqa: E402


def test_zero_pass_floor():
    """有断言但 0 通过：分数必须是 0，不能靠速度拿保底分。"""
    board = Leaderboard(["西夏陵位于哪个城市？"], expect={"no_error": True, "citations_gte": 1},
                        qps=1000, duration=None)
    board.add(build("hallucinator"), name="编造型")
    board.add(build("rule_cs"), name="规则客服")
    board.run()
    by = {r.name: r for r in board.rows}
    assert by["编造型"].pass_rate == 0.0
    assert by["编造型"].score == 0.0, by["编造型"].score
    assert by["编造型"].score_raw > 0, "原始分仍保留，便于解释"
    assert any("通过率为 0" in n for n in by["编造型"].notes), by["编造型"].notes
    assert by["规则客服"].score > 60
    print("[PASS] 零通过封零：编造型 0 分（raw=%.2f 留痕），规则客服 %.2f"
          % (by["编造型"].score_raw, by["规则客服"].score))


def test_citation_contains_implemented():
    """引用内容核验必须真的生效，而不是「未知断言名」。"""
    assert "citation_contains" in ASSERT_NAMES
    good = Answer(text="x", decision="ANSWER", citations=["doc#xixia"])
    bad = Answer(text="x", decision="ANSWER", citations=["doc#ghost-1998"])
    assert verify_answer(good, {"citation_contains": "doc#xixia"})["passed"] is True
    assert verify_answer(bad, {"citation_contains": "doc#xixia"})["passed"] is False
    # 只数条数的断言抓不住假引用——这正是要有上面这条的原因
    assert verify_answer(bad, {"citations_gte": 1})["passed"] is True
    print("[PASS] citation_contains 生效：真引用过、假引用不过，而 citations_gte 会放过")


def test_registry_complete():
    rows = registry()
    n = len(rows)
    assert n >= 20, n
    assert len({r["id"] for r in rows}) == n
    assert {r["port"] for r in rows} == set(range(8801, 8801 + n))
    for r in rows:
        agent = build(r["id"])
        assert agent.name == r["name"], (r["id"], agent.name)
        assert agent.version == r["version"], (r["id"], agent.version)
    print("[PASS] 花名册：%d 个 id 唯一、端口 8801–%d、每个都能 build 出同名同版本 Agent"
          % (n, 8800 + n))


def _board(name: str, qps: float = 500.0) -> Leaderboard:
    data = load_questions()["sets"][name]
    rows = registry()
    if data.get("group") == "tool":
        rows = [r for r in rows if "tool" in r["tags"]]
    board = Leaderboard(data["questions"], expect=data.get("expect"),
                        qps=qps, duration=None, warmup=0)
    for r in rows:
        board.add(build(r["id"]), name=r["name"])
    return board.run()


def test_counted_evidence_is_not_quality():
    """v0.18.3：只数引用条数的口径降为 medium。

    这条测试针对的是动物园实测暴露的真问题：`citations_gte=1` 下，假引用型
    智能体编内容、挂一个不存在的文档编号，通过率照样 100% 并拿到榜首。
    既然它挡不住伪造，就不该允许这份榜单宣称「质量」。
    """
    board = _board("qa_grounded")
    cov = board.coverage
    assert cov.tier == "medium" and cov.cap == 88.0, (cov.tier, cov.cap)
    assert not cov.quality_claimed
    assert cov.counted == ["citations_gte"] and not cov.verifiable
    fake = next(r for r in board.rows if r.name == "假引用")
    assert fake.pass_rate == 1.0, fake.pass_rate
    # 名次受延迟归一化影响会漂移 1–5 名（同机跨次实测），不是稳定判据；
    # 稳定事实是「100% 通过 + 封顶 88 + 榜面标性能榜首」，这里只锁这些。
    assert fake.score == cov.cap, (fake.score, cov.cap)
    md = board.to_markdown()
    assert "🏆 性能榜首" in md and "🏆 质量榜首" not in md
    assert "伪造引用" in md, "榜面必须说明计数型证据挡不住伪造"
    print("[PASS] 计数证据不算质量：qa_grounded 封顶 88，假引用 100% 通过触顶，"
          "榜面标「性能榜首」")


def test_strong_assertion_blocks_fabrication():
    """强断言 + 引用指到具体文档：编造与假引用必须 0 通过。"""
    board = _board("qa_citation")
    by = {r.name: r for r in board.rows}
    assert board.coverage.tier == "strong" and board.coverage.quality_claimed
    assert by["编造型"].pass_rate == 0.0
    assert by["假引用"].pass_rate == 0.0
    assert by["引用错贴"].pass_rate == 0.0
    assert by["编造型"].score == 0.0
    # 核心意图：编造/假引用/错贴不许夺冠。名字不写死——24 体里多个满分时，
    # 名次由延迟微差决定，硬编码白名单会偶发失败（上一轮扩到 24 体后漏改过）。
    assert board.winner.name not in {"编造型", "假引用", "引用错贴"}, board.winner.name
    assert board.winner.pass_rate == 1.0
    # 总分含 30% 延迟项，满分档不等于 100.0（实测榜首 99.2 左右）；只看「满分档」
    assert board.winner.score >= 95.0, board.winner.score
    print("[PASS] 强断言：编造型/假引用/引用错贴 全部 0 通过 0 分；榜首=%s"
          % board.winner.name)


def test_weak_assertion_is_only_performance():
    """弱断言：编造型能过，但榜面必须写清「性能榜」。"""
    board = _board("structure")
    by = {r.name: r for r in board.rows}
    assert board.coverage.tier == "weak"
    assert not board.coverage.quality_claimed
    assert by["编造型"].pass_rate == 1.0
    assert by["编造型"].score == 72.0
    assert by["编造型"].rank <= 3, by["编造型"].rank
    md = board.to_markdown()
    assert "性能榜首" in md and "不能当质量榜" in md
    print("[PASS] 弱断言：编造型 pass=100%%、封顶 72、第 %d 名，榜面标「性能榜」"
          % by["编造型"].rank)


def test_abstain_is_measurable():
    board = _board("abstain")
    by = {r.name: r for r in board.rows}
    assert by["严谨拒答"].pass_rate == 1.0
    assert by["编造型"].pass_rate == 0.0
    # v0.19.10 复核：规则客服（检索型）现在对知识库外问题也拒答，旧断言「会硬答」已过时
    assert by["规则客服"].pass_rate == 1.0, "检索型对知识库外问题应拒答（不再硬答）"
    print("[PASS] 拒答可测：严谨拒答 100%、编造型 0%、检索型也拒答 100%")


def test_tool_assertions():
    flow = {r.name: r for r in _board("tool_flow").rows}
    assert flow["工具型"].pass_rate == 1.0
    assert flow["嘴上说查了"].pass_rate == 0.0
    assert flow["过度调用"].pass_rate == 0.0
    args = {r.name: r for r in _board("tool_args").rows}
    assert args["工具参数错"].pass_rate == 0.0
    assert args["工具型"].pass_rate == 1.0
    print("[PASS] 工具口径：次数管住「没调/狂调」，tool_arg 管住「调了但糊弄」")


def test_http_end_to_end():
    """真实 ALP 链路：起服务 → 榜单按 URL 拉 manifest → 跑同一套题。"""
    a = alp_serve(build("rule_cs"), port=0, name="规则客服", version="1.4.0")
    b = alp_serve(build("hallucinator"), port=0, name="编造型", version="3.0.0")
    try:
        board = Leaderboard(["西夏陵位于哪个城市？", "A-Lang 的许可证是什么？"],
                            expect={"decision": "ANSWER", "no_error": True,
                                    "citations_gte": 1},
                            qps=200, duration=None, warmup=0)
        board.add(a.url).add(b.url)
        board.run()
    finally:
        a.shutdown()
        b.shutdown()
    names = [r.name for r in board.rows]
    assert names == ["规则客服", "编造型"], names
    assert board.rows[0].pass_rate == 1.0 and board.rows[0].score > 60
    assert board.rows[1].pass_rate == 0.0 and board.rows[1].score == 0.0
    print("[PASS] HTTP 端到端：%s / %s 两名参赛者，按 /manifest 取名，分数与进程内一致"
          % (names[0], names[1]))


def main() -> int:
    test_zero_pass_floor()
    test_citation_contains_implemented()
    test_registry_complete()
    test_counted_evidence_is_not_quality()
    test_strong_assertion_blocks_fabrication()
    test_weak_assertion_is_only_performance()
    test_abstain_is_measurable()
    test_tool_assertions()
    test_http_end_to_end()
    print("\nsmoke_v25 全部通过（9 组，20 个动物园智能体已端到端跑通）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
