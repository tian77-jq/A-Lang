"""smoke_v76 —— gamedev 游戏开发循环体检（alang_gamedev_v1）。

覆盖：
1) Wallwright v6.3/v6.4 真实冻结记录：完成度、flaky 降级为 pass_with_caveat、缺 tokens 不编造；
2) 失败门禁 / 回归 / freeze 缺产物 sha256 / 预算超支 / 每权重成本；
3) 坏记录（bool、重复门禁名、非法 sha256、负成本等）不静默通过；
4) JSONL / BOM / 单对象 pretty JSON / 单行数组 / 坏行混合 / 多文件目录与重复轮次；
5) CLI：非严格 0、严格 1、缺输入 2、写入 --md/--json；
6) 顶层导出不破坏既有接口冻结。
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import alang  # noqa: E402
from alang.__main__ import main as cli_main  # noqa: E402
from alang.gamedev import (GAMEDEV_AUDIT_SCHEMA, GAMEDEV_SCHEMA,  # noqa: E402
                           evaluate_game_iteration, game_iteration_hints, gamedev_audit)

FIXTURE = ROOT / "tests" / "fixtures" / "gamedev" / "wallwright_v63_v64.alang_gamedev.jsonl"
PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def rec(*, iteration: int = 1, project: str = "demo", stage: str = "iteration",
        gates: list | None = None, regressions: list | None = None,
        artifact: dict | None = None, cost: dict | None = None,
        budget: dict | None = None) -> dict:
    out: dict = {
        "schema": GAMEDEV_SCHEMA,
        "project": project,
        "iteration": iteration,
        "stage": stage,
        "gates": gates if gates is not None else [
            {"name": "build", "passed": True},
            {"name": "e2e", "passed": True, "weight": 3},
        ],
        "regressions": regressions or [],
    }
    if artifact is not None:
        out["artifact"] = artifact
    if cost is not None:
        out["cost"] = cost
    if budget is not None:
        out["budget"] = budget
    return out


def run_cli(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            code = cli_main(argv)
    except SystemExit as exc:  # argparse 缺参等
        code = int(exc.code or 0)
    return code, buf.getvalue()


def main() -> None:
    # 1. 顶层导出与真实 Wallwright 记录
    for name in ("GAMEDEV_SCHEMA", "gamedev_audit", "gamedev_markdown",
                 "evaluate_game_iteration", "game_iteration_hints",
                 "GameDevAuditReport", "GameIterationReport"):
        ok("导出 %s" % name, hasattr(alang, name))
    ok("schema 常量", alang.GAMEDEV_SCHEMA == GAMEDEV_SCHEMA == "alang_gamedev_v1")

    rows = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]
    rep63 = evaluate_game_iteration(rows[0])
    ok("v6.3 判定 pass", rep63.verdict == "pass", rep63.verdict)
    ok("v6.3 完成度 100%", rep63.completion_rate == 1.0, rep63.completion_rate)
    ok("v6.3 无 flaky", rep63.flaky_gates == [])
    ok("v6.3 缺 tokens 不编造", rep63.tokens_per_passed_weight is None and "tokens" not in rep63.cost)
    ok("v6.3 提示补齐 tokens", any("cost.tokens" in h for h in rep63.hints))
    ok("v6.3 产物 sha 小写规范化",
       rep63.artifact and rep63.artifact["sha256"] == rows[0]["artifact"]["sha256"].lower())

    rep64 = evaluate_game_iteration(rows[1])
    ok("v6.4 判定 pass_with_caveat", rep64.verdict == "pass_with_caveat", rep64.verdict)
    ok("v6.4 flaky 点名 verify_codex", rep64.flaky_gates == ["verify_codex"], rep64.flaky_gates)
    ok("v6.4 全部门禁权重通过", rep64.passed_weight == rep64.total_weight == 12.0,
       (rep64.passed_weight, rep64.total_weight))
    ok("v6.4 flaky 提示不把 flaky 当稳定通过",
       any("verify_codex" in h and "flaky" in h for h in rep64.hints), rep64.hints)
    ok("v6.4 顶层函数提示一致", game_iteration_hints(rows[1]) == rep64.hints)

    audit = gamedev_audit(FIXTURE)
    ok("审计 schema", audit.schema == GAMEDEV_AUDIT_SCHEMA)
    ok("审计记录数 2", audit.total == 2 and audit.pass_count == 1 and audit.caveat_count == 1
       and audit.fail_count == 0 and audit.invalid_count == 0, audit.to_dict())
    ok("审计严格门禁未过（flaky）", audit.strict_ok is False
       and len(audit.strict_failures) == 1 and "wallwright#18" in audit.strict_failures[0])
    ok("审计 latest 为 v6.4", audit.latest[0]["iteration"] == 18
       and audit.latest[0]["verdict"] == "pass_with_caveat")
    ok("审计平均完成度 1.0", audit.avg_completion_rate == 1.0)
    ok("审计不编造成本", audit.total_tokens is None and audit.total_elapsed_s is None)
    ok("审计汇总提示带轮次前缀",
       any(h.startswith("wallwright#18：") and "flaky" in h for h in audit.hints))
    md = audit.to_markdown()
    ok("Markdown 含表头与严格门禁段", "# A-Lang GameDev 体检" in md and "严格门禁未通过项" in md
       and "pass_with_caveat" in md and "verify_codex" in md)
    ok("gamedev_markdown 与 to_markdown 一致", alang.gamedev_markdown(audit) == md)

    # 2. 失败门禁 / 回归 / freeze 缺产物 / 预算与每权重成本
    bad = evaluate_game_iteration(rec(gates=[
        {"name": "build", "passed": True, "weight": 2},
        {"name": "e2e", "passed": False, "weight": 3, "detail": "ending 未出现"},
        {"name": "visual", "passed": True, "weight": 1},
    ], regressions=["ending 卡重玩后残留"]))
    ok("失败门禁判定 fail", bad.verdict == "fail")
    ok("加权完成度 3/6=0.5", bad.completion_rate == 0.5, bad.completion_rate)
    ok("失败门禁点名 e2e", bad.failed_gates == ["e2e"])
    ok("失败提示带上 detail", any("e2e" in h and "ending 未出现" in h for h in bad.hints), bad.hints)
    ok("回归提示", any("ending 卡重玩后残留" in h for h in bad.hints))

    no_art = evaluate_game_iteration(rec(stage="freeze"))
    ok("freeze 缺 artifact fail", no_art.verdict == "fail"
       and any("artifact.sha256" in h for h in no_art.hints))
    ok("freeze 缺产物提示不重复", sum("artifact.sha256" in h for h in no_art.hints) == 1)
    art = {"path": "a.zip", "sha256": "A" * 64, "bytes": 12}
    ok("freeze 带 artifact pass", evaluate_game_iteration(rec(stage="freeze", artifact=art)).verdict == "pass")
    ok("iteration 无 artifact 可 pass", evaluate_game_iteration(rec()).verdict == "pass")

    cost_rep = evaluate_game_iteration(rec(cost={"tokens": 400, "elapsed_s": 12},
                                           budget={"tokens": 200, "elapsed_s": 20}))
    ok("每权重 tokens 100", cost_rep.tokens_per_passed_weight == 100.0,
       cost_rep.tokens_per_passed_weight)
    ok("预算超支提示", any("tokens=400.0" in h and "超出预算 200.0" in h for h in cost_rep.hints),
       cost_rep.hints)
    ok("未超预算不提示 elapsed", not any("elapsed_s" in h for h in cost_rep.hints))
    ok("有 tokens 不再提示补成本", not any("cost.tokens" in h for h in cost_rep.hints))

    # 3. 坏记录
    def raises(raw: dict) -> bool:
        try:
            evaluate_game_iteration(raw)
        except ValueError:
            return True
        return False

    bad_cases = [
        ("schema 错", {**rec(), "schema": "x"}),
        ("iteration bool", {**rec(), "iteration": True}),
        ("iteration 0", {**rec(), "iteration": 0}),
        ("gates 空", {**rec(), "gates": []}),
        ("passed 非 bool", rec(gates=[{"name": "a", "passed": 1}])),
        ("weight 0", rec(gates=[{"name": "a", "passed": True, "weight": 0}])),
        ("门禁重名", rec(gates=[{"name": "a", "passed": True}, {"name": "a", "passed": True}])),
        ("flaky 非 bool", rec(gates=[{"name": "a", "passed": True, "flaky": "yes"}])),
        ("负成本", rec(cost={"tokens": -1})),
        ("成本 bool", rec(cost={"tokens": True})),
        ("预算 0", rec(budget={"elapsed_s": 0})),
        ("坏 sha", rec(artifact={"sha256": "abc"})),
        ("bytes 负", rec(artifact={"sha256": "A" * 64, "bytes": -2})),
        ("regressions 空串", rec(regressions=[""])),
        ("notes 非串", {**rec(), "notes": 3}),
    ]
    for label, raw in bad_cases:
        ok("坏记录拒绝：" + label, raises(raw))

    mixed = gamedev_audit([rows[0], {"schema": "bad"}, rec(iteration=2)])
    ok("列表源混合坏记录", mixed.total == 2 and mixed.invalid_count == 1
       and mixed.strict_ok is False and any("坏记录" in x for x in mixed.strict_failures))
    ok("列表源坏记录计数继续", mixed.pass_count == 2 and len(mixed.errors) == 1)

    # 4. 解析：BOM / pretty / 单行数组 / 坏行混合 / 空文件 / 目录与重复
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        bom = t / "a.alang_gamedev.jsonl"
        bom.write_text("\ufeff" + json.dumps(rec(iteration=1), ensure_ascii=False) + "\n",
                       encoding="utf-8")
        ok("BOM JSONL 可读", gamedev_audit(bom).total == 1)

        pretty = t / "pretty.json"
        pretty.write_text(json.dumps(rec(iteration=2), ensure_ascii=False, indent=2), encoding="utf-8")
        ok("pretty 单对象可读", gamedev_audit(pretty).total == 1)

        arr = t / "arr.json"
        arr.write_text(json.dumps([rec(iteration=1), rec(iteration=2)], ensure_ascii=False),
                       encoding="utf-8")
        ok("单行数组可读", gamedev_audit(arr).total == 2)

        multi = t / "multi.json"
        multi.write_text(json.dumps([rec(iteration=1), rec(iteration=2)], ensure_ascii=False,
                                    indent=2), encoding="utf-8")
        ok("pretty 数组可读", gamedev_audit(multi).total == 2)

        broken = t / "broken.jsonl"
        broken.write_text(json.dumps(rec(iteration=1)) + "\n{oops\n" + json.dumps(rec(iteration=2)) + "\n",
                          encoding="utf-8")
        rb = gamedev_audit(broken)
        ok("坏行不丢好记录", rb.total == 2 and rb.invalid_count == 1
           and rb.errors[0]["line"] == 2 and rb.strict_ok is False)

        empty = t / "empty.jsonl"
        empty.write_text(" \n", encoding="utf-8")
        re = gamedev_audit(empty)
        ok("空文件报坏记录", re.total == 0 and re.invalid_count == 1 and "文件为空" in re.errors[0]["error"])

        sub = t / "batch"
        sub.mkdir()
        (sub / "one.alang_gamedev.jsonl").write_text(json.dumps(rec(iteration=1)) + "\n", encoding="utf-8")
        (sub / "two.alang_gamedev.jsonl").write_text(json.dumps(rec(iteration=2)) + "\n", encoding="utf-8")
        rd = gamedev_audit(sub)
        ok("目录扫描两份记录", rd.total == 2 and rd.pass_count == 2 and rd.strict_ok is True)
        ok("无记录目录报错", _expect_dir_error(t))
        ok("不存在的路径报错", _expect_value_error(str(t / "nope.jsonl")))

        dup = t / "dup"
        dup.mkdir()
        (dup / "x.alang_gamedev.jsonl").write_text(json.dumps(rec(iteration=5)) + "\n", encoding="utf-8")
        (dup / "y.alang_gamedev.jsonl").write_text(json.dumps(rec(iteration=5)) + "\n", encoding="utf-8")
        rdup = gamedev_audit(dup)
        ok("跨文件重复轮次被标记", rdup.total == 2 and any("重复记录" in w for w in rdup.warnings)
           and any("重复记录" in x for x in rdup.strict_failures))

        # 5. CLI
        md_out = t / "report.md"
        json_out = t / "report.json"
        code, out = run_cli(["gamedev", "--input", str(FIXTURE), "--md", str(md_out),
                             "--json", str(json_out), "--name", "wallwright"])
        ok("CLI 非严格退出码 0", code == 0, (code, out[:200]))
        ok("CLI 打印报告", "A-Lang GameDev 体检：wallwright" in out)
        ok("CLI 写出 md/json", md_out.exists() and json_out.exists())
        data = json.loads(json_out.read_text(encoding="utf-8"))
        ok("CLI JSON 可解析且字段完整", data["schema"] == GAMEDEV_AUDIT_SCHEMA
           and data["total"] == 2 and data["latest"][0]["iteration"] == 18)
        ok("CLI md 结尾换行", md_out.read_text(encoding="utf-8").endswith("\n"))
        code_s, _ = run_cli(["gamedev", "--input", str(FIXTURE), "--strict"])
        ok("CLI 严格模式加 flaky 退出码 1", code_s == 1)
        code_m, _ = run_cli(["gamedev"])
        ok("CLI 缺输入退出码 2", code_m == 2)
        code_n, _ = run_cli(["gamedev", "--input", str(t / "missing.alang_gamedev.jsonl")])
        ok("CLI 文件不存在退出码 2", code_n == 2)
        pass_file = t / "pass.alang_gamedev.jsonl"
        pass_file.write_text(json.dumps(rec(iteration=1, cost={"tokens": 100})) + "\n", encoding="utf-8")
        code_p, _ = run_cli(["gamedev", "--input", str(pass_file), "--strict"])
        ok("CLI 全 pass 严格模式退出码 0", code_p == 0)

    print("smoke_v76: PASS %d" % PASS)


def _expect_value_error(path: str) -> bool:
    try:
        gamedev_audit(path)
    except ValueError:
        return True
    return False


def _expect_dir_error(root: Path) -> bool:
    empty_dir = root / "no_records"
    empty_dir.mkdir(exist_ok=True)
    try:
        gamedev_audit(empty_dir)
    except ValueError:
        return True
    return False


if __name__ == "__main__":
    main()