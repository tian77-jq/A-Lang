"""smoke_v72 —— json_field 路径支持列表下标，并对缺失路径 fail-closed。

对应上游复盘（huggingface/smolagents #3627）：augmented assignment 是否把目标
求值两次，需要同时看结果与副作用计数，而副作用计数常嵌在 JSON 数组里
（例如 observed.result.1）。此前 json_field.path 只能穿 dict，数组中的字段
无法精确断言；另外缺失路径遇到 equals=None 时会误通过。

本 smoke 验证：
1) dict 键与 list/tuple 非负整数下标混用；
2) 列表越界、负数、非法下标、空路径中段均失败；
3) 存在的 None 仍可与 equals=None 匹配，缺失路径则 fail-closed；
4) contains 同样支持下标定位；
5) verify_answer / run_suite / load_suite 端到端通过。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.agent import Answer, _op_json_field, verify_answer  # noqa: E402
from alang.suite import Case, Suite, load_suite, run_suite  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def main() -> int:
    print("== 1. dict 与 list/tuple 下标混用 ==")
    raw = {"observed": {"result": [[2], 1], "calls": ["obj", "key"]}}
    ok("list 下标取整数副作用计数",
       _op_json_field(raw, {"path": "observed.result.1", "equals": 1})[0] is True)
    ok("list 下标取嵌套列表",
       _op_json_field(raw, {"path": "observed.result.0", "equals": [2]})[0] is True)
    ok("list 下标后继续穿 dict",
       _op_json_field({"items": [{"x": "a"}, {"x": "b"}]},
                      {"path": "items.1.x", "equals": "b"})[0] is True)
    ok("tuple 下标可用",
       _op_json_field({"pair": (("a",), "b")}, {"path": "pair.1", "equals": "b"})[0] is True)
    ok("dict 的纯数字键仍按键处理",
       _op_json_field({"a": {"0": "zero"}}, {"path": "a.0", "equals": "zero"})[0] is True)

    print("== 2. 下标非法与越界 fail-closed ==")
    ok("列表越界失败",
       _op_json_field(raw, {"path": "observed.result.9", "equals": 1})[0] is False)
    ok("空列表下标失败",
       _op_json_field({"x": []}, {"path": "x.0", "equals": None})[0] is False)
    ok("负下标按旧语义拒绝",
       _op_json_field({"x": [1, 2]}, {"path": "x.-1", "equals": 2})[0] is False)
    ok("非数字段不索引列表",
       _op_json_field({"x": [1, 2]}, {"path": "x.first", "equals": 1})[0] is False)
    ok("列表下标穿标量失败",
       _op_json_field({"x": [1, {"y": 2}]}, {"path": "x.1.y.0", "equals": 2})[0] is False)

    print("== 3. None 与缺失路径 fail-closed ==")
    ok("存在的 None 匹配 equals=None",
       _op_json_field({"x": None}, {"path": "x", "equals": None})[0] is True)
    ok("数组中的 None 匹配 equals=None",
       _op_json_field({"x": [None]}, {"path": "x.0", "equals": None})[0] is True)
    ok("缺失路径遇 equals=None 不再误通过",
       _op_json_field({}, {"path": "x", "equals": None})[0] is False)
    ok("嵌套缺失路径遇 equals=None 失败",
       _op_json_field({"x": [{"a": None}]}, {"path": "x.0.b", "equals": None})[0] is False)

    print("== 4. contains 与参数合法性 ==")
    ok("contains 可通过下标定位字符串",
       _op_json_field(raw, {"path": "observed.calls.1", "contains": "e"})[0] is True)
    ok("contains 可通过下标定位列表成员",
       _op_json_field({"x": [[1], [2]]}, {"path": "x.1", "contains": 2})[0] is True)
    ok("同时给 equals 和 contains 拒绝",
       _op_json_field(raw, {"path": "observed.calls.0", "equals": "obj", "contains": "o"})[0] is False)
    ok("二者都不给拒绝",
       _op_json_field(raw, {"path": "observed.calls.0"})[0] is False)

    print("== 5. verify_answer / run_suite / load_suite 集成 ==")
    ans = Answer(text=json.dumps(raw), decision="ANSWER", raw=raw)
    v_ok = verify_answer(ans, {"json_field": {"path": "observed.result.1", "equals": 1}})
    ok("verify_answer 通过", v_ok["passed"] is True, str(v_ok))
    v_bad = verify_answer(ans, {"json_field": {"path": "observed.result.1", "equals": 2}})
    ok("verify_answer 失败", v_bad["passed"] is False, str(v_bad))

    def agent_ok(question, turns=None):
        return {"text": "done", "decision": "ANSWER", "raw": raw}

    def agent_bad(question, turns=None):
        return {"text": "done", "decision": "ANSWER",
                "raw": {"observed": {"result": [[2], 2]}}}

    suite = Suite(id="json_path_index", checks=[], cases=[
        Case(id="C1", input="q", expect={
            "json_field": {"path": "observed.result.1", "equals": 1}})
    ])
    r_ok = run_suite(suite, agent_ok)
    ok("run_suite 通过", r_ok.metrics["passed"] == 1 and r_ok.metrics["failed"] == 0,
       str(r_ok.metrics))
    r_bad = run_suite(suite, agent_bad)
    ok("run_suite 失败", r_bad.metrics["passed"] == 0 and r_bad.metrics["failed"] == 1,
       str(r_bad.metrics))

    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "suite.json"
        path.write_text(json.dumps({
            "schema": "suite/1", "id": "json_path_index_file", "version": "1.0",
            "description": "json_field list index path",
            "cases": [{"id": "C1", "input": "q", "expect": {
                "json_field": {"path": "observed.result.1", "equals": 1}}}],
        }), encoding="utf-8")
        loaded = load_suite(path)
        r_file = run_suite(loaded, agent_ok)
        ok("load_suite 端到端通过", r_file.metrics["passed"] == 1, str(r_file.metrics))

    print(f"smoke_v72: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())