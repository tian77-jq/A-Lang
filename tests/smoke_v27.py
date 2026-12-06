"""v0.19 评测单协议 AER 回归：生成 → 落盘 → 读回 → 导入即用 → 改进意见真实性。

跑法：python tests/smoke_v27.py
纯标准库 + alang 自身；不联网、不需要 torch。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alang import Answer  # noqa: E402
from alang import (AER_VERSION, EvalRecord, build_improvements,  # noqa: E402
                   check_contract, eval_record_from_board, load_eval_record)
from alang.leaderboard import Leaderboard  # noqa: E402

OK = 0


def check(cond: bool, msg: str) -> None:
    global OK
    assert cond, msg
    OK += 1
    print("  [PASS]", msg)


def test_from_board_and_roundtrip() -> None:
    print("== 从真实榜单生成 + 读写往返 ==")
    board = Leaderboard(["q1", "q2"], expect={"decision": "ANSWER"},
                        qps=1000, duration=None, warmup=0)
    board.add(lambda q, turns=None, session=None: Answer(text="答", decision="ANSWER"),
              name="好学生")
    board.add(lambda q, turns=None, session=None: Answer(text="答", decision="ABSTAIN"),
              name="坏学生")
    board.run(quiet=True)

    rec = eval_record_from_board(board, suite="unit")
    check(rec.protocol == AER_VERSION, "协议标识 aer/1")
    check(len(rec.metrics) == 2, "指标逐体 2 条")
    check(rec.evaluation.get("assertion_tier") is not None, "断言档位自描述存在")
    check(rec.contract.get("questions") == ["q1", "q2"], "题集内嵌到契约")
    check(rec.contract.get("expect", {}).get("decision") == "ANSWER", "断言内嵌到契约")

    d = json.loads(rec.to_json())
    check("schema" in d and "protocol" in d, "机读 JSON 含 schema 自描述")
    with tempfile.TemporaryDirectory() as td:
        paths = rec.save(Path(td) / "unit.aer.json")
        check(paths["json"].is_file() and paths["md"].is_file(),
              "落盘同时产出 .json 与 .md 双视图")
        back = load_eval_record(paths["json"])
        check(back.metrics == rec.metrics, "读回指标逐字节一致")
        check(back.contract == rec.contract, "读回契约一致")
        brief = back.to_agent_brief()
        check("改进意见" in brief and "复跑" in brief, "智能体摘要含意见与复跑")


def test_import_and_check() -> None:
    print("== 导入即用：拿评测单当契约自检 ==")
    rec = EvalRecord(
        evaluation={"quality_claimed": True, "cap": 100},
        contract={"questions": ["q1", "q2"], "expect": {"decision": "ANSWER"}},
    )
    good = check_contract(
        rec, lambda q: Answer(text="答", decision="ANSWER"))
    check(good["ok"] and good["pass_rate"] == 1.0, "合格智能体自检通过")
    bad = check_contract(
        rec, lambda q: Answer(text="答", decision="ABSTAIN"))
    check(not bad["ok"] and bad["passed"] == 0, "不合格智能体自检失败并给证据")
    check(bool(bad["cases"]), "失败用例带回显（可定位）")

    empty = check_contract(EvalRecord(), lambda q: Answer(text="x"))
    check(not empty["ok"] and "error" in empty, "无契约评测单如实报错，不假装通过")


def test_spec_shipped_in_package() -> None:
    print("== 协议规范随包分发 ==")
    root = Path(__file__).resolve().parents[1]
    for name in ("AER_SPEC.md", "ALP_SPEC.md"):
        pkg_spec = root / "alang" / "specs" / name
        check(pkg_spec.is_file(), "%s 在包目录内（装包后可读）" % name)
        check(len(pkg_spec.read_text(encoding="utf-8")) > 500,
              "%s 是完整规范而非占位" % name)


def test_improvements_are_evidence_driven() -> None:
    print("== 改进意见必须由真实数值触发 ==")
    rows = [
        {"name": "a", "pass_rate": 0.0, "error_rate": 0.0, "p95_ms": 1.0},
        {"name": "b", "pass_rate": 1.0, "error_rate": 0.0, "p95_ms": 1.0},
    ]
    items = build_improvements(rows)
    check(len(items) == 1 and items[0]["agent"] == "a",
          "只给低通过率者出意见，满分者不出")
    check(items[0]["priority"] == "P0", "0 通过判 P0")
    check("pass_rate=0%" in items[0]["evidence"], "意见带真实证据数值")
    check(bool(items[0]["action"]) and bool(items[0]["expected"]),
          "意见带可执行动作与预期收益")

    err = build_improvements([{"name": "c", "pass_rate": 1.0,
                               "error_rate": 0.5, "p95_ms": 1.0}])
    check(any("运行错误" in i["title"] for i in err),
          "高错误率单独触发意见")


if __name__ == "__main__":
    test_from_board_and_roundtrip()
    test_import_and_check()
    test_spec_shipped_in_package()
    test_improvements_are_evidence_driven()
    print("\nsmoke_v27: %d checks passed" % OK)
