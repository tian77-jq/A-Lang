"""smoke_v77 —— suite 新增 `fail_closed_consistency`：显式选择器与权威来源冲突必须 fail-closed。

来源：google/adk-python #9067（Runner.run_async 的显式 invocation_id 与
FunctionResponse.id 解析出的 invocation 冲突时只 logger.warning，随后静默恢复了
另一个 invocation，应抛 ValueError）。A-Lang 把它沉淀为通用判分类型：

    CheckSpec(type="fail_closed_consistency",
              path=权威来源, other_path=显式选择器, error_path=失败信号)

冲突（或权威来源缺失）时失败信号必须为 truthy 才通过——只 warning 后静默选一个、
悄悄成功，一律判失败；一致 / 无显式选择器为通过；三路径缺一 fail-closed 判失败。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.agent import Answer  # noqa: E402
from alang.suite import Case, CheckSpec, Suite, judge, load_suite, run_suite  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def fcc(name: str, path: str, other_path: str, error_path: str,
        skip_if_missing: bool = False) -> CheckSpec:
    return CheckSpec(name=name, type="fail_closed_consistency", path=path,
                     other_path=other_path, error_path=error_path,
                     skip_if_missing=skip_if_missing)


def main() -> None:
    ctx_consistent = {"session": {"resolved_invocation_id": "inv-a",
                                  "invocation_id": "inv-a"}, "error": None}
    ctx_conflict_no_err = {"session": {"resolved_invocation_id": "inv-a",
                                       "invocation_id": "inv-b"}, "error": None}
    ctx_conflict_err = {"session": {"resolved_invocation_id": "inv-a",
                                    "invocation_id": "inv-b"},
                        "error": "ValueError: conflicting selector"}
    ctx_missing_auth_err = {"session": {"invocation_id": "inv-b"},
                            "error": "ValueError: missing authority"}
    ctx_missing_auth_no_err = {"session": {"invocation_id": "inv-b"}, "error": None}
    ctx_auth_only = {"session": {"resolved_invocation_id": "inv-a"}, "error": None}

    AUTH = "session.resolved_invocation_id"
    SEL = "session.invocation_id"
    ERR = "error"
    spec_consistent = fcc("consistent", AUTH, SEL, ERR)
    spec_conflict = fcc("conflict", AUTH, SEL, ERR)

    r = judge(spec_consistent, ctx_consistent)
    ok("01 一致 → PASS", r["passed"] is True, str(r))
    ok("02 一致不跳过", r["skipped"] is False)
    ok("03 一致 actual 回填权威来源", r["actual"]["authority"] == "inv-a", str(r["actual"]))
    ok("04 一致 actual 回填选择器", r["actual"]["selector"] == "inv-a")
    ok("05 一致 detail 写「一致」", "一致" in r["detail"], r["detail"])

    r = judge(spec_conflict, ctx_conflict_no_err)
    ok("06 冲突 + 无错误信号 → FAIL", r["passed"] is False, str(r))
    ok("07 冲突 + 无错误信号不跳过", r["skipped"] is False)
    ok("08 冲突 + 无错误信号 detail 点名冲突", "冲突" in r["detail"], r["detail"])

    r = judge(spec_conflict, ctx_conflict_err)
    ok("09 冲突 + 有错误信号 → PASS", r["passed"] is True, str(r))
    ok("10 冲突 + 有错误信号 actual.error 回填",
       r["actual"]["error"] == "ValueError: conflicting selector")

    r = judge(
        fcc("missing_auth_err", AUTH, SEL, ERR),
        ctx_missing_auth_err,
    )
    ok("11 权威来源缺失 + 有错误信号 → PASS", r["passed"] is True, str(r))
    ok("12 权威来源缺失 actual 标 <缺失>", r["actual"]["authority"] == "<缺失>")

    r = judge(
        fcc("missing_auth_no_err", AUTH, SEL, ERR),
        ctx_missing_auth_no_err,
    )
    ok("13 权威来源缺失 + 无错误信号 → FAIL", r["passed"] is False, str(r))
    ok("14 权威来源缺失 detail 点名「缺失」", "缺失" in r["detail"], r["detail"])

    r = judge(
        fcc("missing_auth_skip", AUTH, SEL, ERR, skip_if_missing=True),
        ctx_missing_auth_no_err,
    )
    ok("15 权威来源缺失 + skip_if_missing → PASS", r["passed"] is True, str(r))
    ok("16 权威来源缺失 + skip_if_missing 标 skipped", r["skipped"] is True)

    r = judge(spec_conflict, ctx_auth_only)
    ok("17 只有权威来源、无显式选择器 → PASS", r["passed"] is True, str(r))
    ok("18 无显式选择器 detail 写「仅」", "仅" in r["detail"], r["detail"])

    r = judge(
        CheckSpec(name="cfg_missing_error_path", type="fail_closed_consistency",
                  path="session.function_response.id", other_path="session.invocation_id"),
        ctx_consistent,
    )
    ok("19 配置缺 error_path → FAIL", r["passed"] is False, str(r))
    ok("20 配置缺 error_path detail 点名 error_path", "error_path" in r["detail"])

    r = judge(
        CheckSpec(name="cfg_missing_other_path", type="fail_closed_consistency",
                  path="session.function_response.id", error_path="error"),
        ctx_consistent,
    )
    ok("21 配置缺 other_path → FAIL", r["passed"] is False)

    s = CheckSpec(name="new_type", type="fail_closed_consistency",
                  path="a", other_path="b", error_path="c")
    ok("22 新类型可构造", s.type == "fail_closed_consistency")
    ok("23 other_path 字段可存", s.other_path == "b")
    ok("24 error_path 字段可存", s.error_path == "c")

    try:
        CheckSpec(name="bad", type="does_not_exist")
    except ValueError as exc:
        ok("25 未知类型仍抛 ValueError", "does_not_exist" in str(exc))
    else:
        ok("25 未知类型仍抛 ValueError", False)

    ctx_eq = {"value": 4}
    r = judge(CheckSpec(name="equals_pass", type="equals", path="value", expect=4), ctx_eq)
    ok("26 equals 回归：相等通过", r["passed"] is True)
    ok("27 equals 回归：actual 仍回填", r["actual"] == 4)

    r = judge(CheckSpec(name="equals_fail", type="equals", path="value", expect=5), ctx_eq)
    ok("28 equals 回归：不等失败", r["passed"] is False)

    r = judge(CheckSpec(name="contains_pass", type="contains", path="text", expect="world"),
              {"text": "hello world"})
    ok("29 contains 回归通过", r["passed"] is True)

    r = judge(CheckSpec(name="truthy", type="truthy", path="error"), ctx_conflict_err)
    ok("30 truthy 回归通过", r["passed"] is True)

    s_default = CheckSpec(name="x", type="equals", path="value", expect=4)
    ok("31 默认 other_path 为 None", s_default.other_path is None)
    ok("32 默认 error_path 为 None", s_default.error_path is None)

    # ---- 33. to_dict / load_suite(JSON) 读写：新字段不丢 ----
    d = s.to_dict()
    ok("33 to_dict 含 other_path", d.get("other_path") == "b", str(d))
    ok("34 to_dict 含 error_path", d.get("error_path") == "c")
    d_eq = CheckSpec(name="eq", type="equals", path="v", expect=1).to_dict()
    ok("35 普通类型 to_dict 不多写新字段", "other_path" not in d_eq and "error_path" not in d_eq)

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "suite.json"
        p.write_text(json.dumps({
            "schema": "suite/1", "id": "fcc_json", "version": "1.0",
            "cases": [{"id": "C1", "input": "q", "expect": {}}],
            "scoring": {"checks": [{
                "name": "fcc", "type": "fail_closed_consistency",
                "path": "resp.raw.authority", "other_path": "resp.raw.selector",
                "error_path": "resp.raw.error"}]},
        }, ensure_ascii=False), encoding="utf-8")
        suite = load_suite(p)
        c0 = suite.checks[0]
        ok("36 load_suite 解析 type", c0.type == "fail_closed_consistency")
        ok("37 load_suite 解析 other_path", c0.other_path == "resp.raw.selector")
        ok("38 load_suite 解析 error_path", c0.error_path == "resp.raw.error")

    # ---- 34. run_suite 端到端：冲突静默成功 → FAIL；给出错误信号 → PASS ----
    suite2 = Suite(
        id="fcc_integration", version="1.0",
        checks=[CheckSpec(name="fcc", type="fail_closed_consistency",
                          path="resp.raw.authority", other_path="resp.raw.selector",
                          error_path="resp.raw.error")],
        cases=[Case(id="CONSISTENT", input="consistent"),
               Case(id="CONFLICT_SILENT", input="conflict_silent"),
               Case(id="CONFLICT_RAISED", input="conflict_raised"),
               Case(id="NO_SELECTOR", input="no_selector")],
    )

    def backend(question: str, **_: object) -> Answer:
        payload = {
            "consistent": {"authority": "inv-a", "selector": "inv-a", "error": None},
            "conflict_silent": {"authority": "inv-a", "selector": "inv-b", "error": None},
            "conflict_raised": {"authority": "inv-a", "selector": "inv-b",
                                "error": "ValueError: conflict"},
            "no_selector": {"authority": "inv-a", "error": None},
        }[question]
        return Answer(text="", decision="ANSWER", raw=payload)

    res = run_suite(suite2, backend)
    ok("39 端到端 4 例：3 通过 1 失败",
       res.metrics["passed"] == 3 and res.metrics["failed"] == 1, str(res.metrics))
    ok("40 一致 → PASS", res.cases[0]["passed"] is True)
    ok("41 冲突但静默（error=None）→ FAIL",
       res.cases[1]["passed"] is False
       and any(c["name"] == "fcc" and not c["passed"] for c in res.cases[1]["checks"]))
    ok("42 冲突且给出 ValueError 信号 → PASS", res.cases[2]["passed"] is True)
    ok("43 无显式选择器 → PASS", res.cases[3]["passed"] is True)

    print("smoke_v77: PASS %d" % PASS)


if __name__ == "__main__":
    main()
