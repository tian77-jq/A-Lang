"""smoke_v21 —— 排行榜（leaderboard）：多服务同题跑分。

覆盖：
- 4 个 ALP 服务（快 / 中 / 慢 / 必错）批量接入 → 同一套题 → 排名符合直觉
- 打分：有断言时算通过率并计入得分；无断言时只按「快 + 稳」排
- 导出：markdown / json / html（含奖牌），不支持的扩展名如实报错
- 一行式入口 leaderboard()
"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

from alang import Leaderboard, alp_serve, leaderboard


def _mk(delay: float, decision: str = "ANSWER"):
    def agent(q, turns=None, session=None):
        if delay > 0:
            time.sleep(delay)
        return {"text": "答：" + q, "decision": decision, "intent": "answer"}
    return agent


def _boom(q, turns=None, session=None):
    raise RuntimeError("后端崩了")


def _servers():
    made = [
        alp_serve(_mk(0.0), port=0, name="快服务"),
        alp_serve(_mk(0.004), port=0, name="中服务"),
        alp_serve(_mk(0.02), port=0, name="慢服务"),
        alp_serve(_boom, port=0, name="必错服务"),
    ]
    return made


def test_ranking_without_assert():
    servers = _servers()
    try:
        board = Leaderboard(["q1", "q2", "q3"], qps=1000, duration=None)
        for s in servers:
            board.add(s.url)
        board.run()
    finally:
        for s in servers:
            s.shutdown()

    assert len(board.rows) == 4, board.rows
    assert [r.rank for r in board.rows] == [1, 2, 3, 4]
    assert board.winner.name == "快服务", board.winner
    # 分数单调不增
    scores = [r.score for r in board.rows]
    assert scores == sorted(scores, reverse=True), scores
    # 必错服务应当垫底，且错误率 100%
    bad = board.rows[-1]
    assert bad.name == "必错服务", bad.name
    assert bad.error_rate == 1.0, bad.error_rate
    # 全错的服务得分必须为 0（不能靠"崩得快"拿到及格分）
    assert bad.score == 0.0, bad.score
    assert not bad.asserted
    # 没设断言时不该凭空给通过率
    assert bad.pass_rate == 0.0 and "通过率" in board.to_markdown()

    md = board.to_markdown()
    assert "智能体排行榜" in md and "快服务" in md and "榜首" in md
    html = board.to_html()
    assert "🥇" in html and "🥈" in html and "智能体排行榜" in html


def test_ranking_with_assert():
    """设了断言：答错的（CLARIFY 而非 ANSWER）应当掉队。"""
    servers = [
        alp_serve(_mk(0.0, "ANSWER"), port=0, name="答对快"),
        alp_serve(_mk(0.001, "CLARIFY"), port=0, name="反问慢"),
    ]
    try:
        board = Leaderboard(["q1", "q2"], qps=1000, duration=None,
                            expect={"decision": "ANSWER", "no_error": True})
        for s in servers:
            board.add(s.url)
        board.run()
    finally:
        for s in servers:
            s.shutdown()

    top, bottom = board.rows[0], board.rows[-1]
    assert top.name == "答对快" and top.pass_rate == 1.0, top
    assert bottom.pass_rate == 0.0, bottom
    assert all(r.asserted for r in board.rows)
    assert board.to_dict()["scoring"].startswith("100*(0.5*pass_rate")


def test_exports_and_errors():
    servers = [alp_serve(_mk(0.0), port=0, name="A"),
               alp_serve(_mk(0.003), port=0, name="B")]
    try:
        board = leaderboard(servers[0].url, servers[1].url,
                            questions=["q1", "q2"], qps=1000, duration=None)
        board.run()
    finally:
        for s in servers:
            s.shutdown()

    with tempfile.TemporaryDirectory() as td:
        p_json = board.save(Path(td) / "b.json")
        data = json.loads(p_json.read_text(encoding="utf-8"))
        assert data["protocol"] == "alp/1"
        assert len(data["rows"]) == 2 and data["rows"][0]["rank"] == 1
        assert data["rows"][0]["name"] in ("A", "B")

        p_html = board.save(Path(td) / "b.html")
        assert p_html.stat().st_size > 800
        p_md = board.save(Path(td) / "b.md")
        assert "智能体排行榜" in p_md.read_text(encoding="utf-8")

        try:
            board.save(Path(td) / "b.txt")
        except ValueError as exc:
            assert "不支持" in str(exc)
        else:
            raise AssertionError("不支持的扩展名应当报错")


def test_guards():
    # 空题集 / qps<=0 / 没有参赛者 → 如实报错，不静默跑出空榜
    try:
        Leaderboard([])
    except ValueError as exc:
        assert "题集" in str(exc), exc
    else:
        raise AssertionError("空题集应当报错")

    try:
        Leaderboard(["q"], qps=0)
    except ValueError as exc:
        assert "qps" in str(exc), exc
    else:
        raise AssertionError("qps<=0 应当报错")

    try:
        Leaderboard(["q"]).run()
    except ValueError as exc:
        assert "参赛者" in str(exc), exc
    else:
        raise AssertionError("没有参赛者时 run() 应当报错")


def main():
    test_ranking_without_assert()
    test_ranking_with_assert()
    test_exports_and_errors()
    test_guards()
    print("smoke_v21: PASS (4 组：无断言排名 / 有断言排名 / 导出与报错 / 参数守卫)")


if __name__ == "__main__":
    main()
