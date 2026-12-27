"""smoke_v71 —— json_field 支持结构化 contains，且保持 equals 兼容与 fail-closed。

对应上游复盘（mastra-ai/mastra #34614）：一次 tool-approval 拒绝会同时影响
存储状态、流式 chunk 与下一轮 prompt 三个独立位置。如果评测只能对整段
observed 做 equals，要么断言被无关字段变化打碎，要么只能退化成整串子串匹配。
本 smoke 验证：
1) json_field.contains 对 list/tuple 做按值成员匹配，不做 str 化子串匹配；
2) str 做子串匹配，dict 按 key 匹配；
3) 缺失路径、None、标量一律失败（fail-closed）；
4) equals 旧行为与嵌套 path 保持兼容；
5) 同时给 equals/contains 或都不给会被明确拒绝；
6) run_suite / load_suite 端到端可通过 json_field.contains 判分。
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
    print("== 1. list/tuple 按值成员匹配 ==")
    raw = {"stored": ["guarded:output-denied", "client:call"]}
    ok("list 包含完整成员通过",
       _op_json_field(raw, {"path": "stored", "contains": "guarded:output-denied"})[0] is True)
    ok("list 不做子串匹配：半截词失败",
       _op_json_field(raw, {"path": "stored", "contains": "guarded:output"})[0] is False)
    ok("list 不存在的成员失败",
       _op_json_field(raw, {"path": "stored", "contains": "guarded:call"})[0] is False)
    ok("tuple 同 list 按值成员匹配",
       _op_json_field({"pair": ("a", "b")}, {"path": "pair", "contains": "b"})[0] is True)

    print("== 2. str 子串与 dict key 匹配 ==")
    ok("str 子串命中",
       _op_json_field({"reason": "Too expensive"}, {"path": "reason", "contains": "expensive"})[0] is True)
    ok("str 子串未命中失败",
       _op_json_field({"reason": "Too expensive"}, {"path": "reason", "contains": "Budget"})[0] is False)
    ok("dict 按 key 命中",
       _op_json_field({"flags": {"deniedChunk": True}}, {"path": "flags", "contains": "deniedChunk"})[0] is True)
    ok("dict 的 value 不当作 key 命中",
       _op_json_field({"flags": {"deniedChunk": True}}, {"path": "flags", "contains": True})[0] is False)

    print("== 3. 缺失与标量 fail-closed ==")
    ok("路径缺失失败",
       _op_json_field({}, {"path": "stored", "contains": "x"})[0] is False)
    ok("嵌套路径中段为 None 失败",
       _op_json_field({"a": None}, {"path": "a.b", "contains": "x"})[0] is False)
    ok("None 值失败",
       _op_json_field({"x": None}, {"path": "x", "contains": None})[0] is False)
    ok("数字标量失败",
       _op_json_field({"x": 3}, {"path": "x", "contains": 3})[0] is False)
    ok("空列表失败",
       _op_json_field({"x": []}, {"path": "x", "contains": "a"})[0] is False)

    print("== 4. equals 兼容与参数合法性 ==")
    obs = {"observed": {"deniedChunk": True, "stored": ["guarded:output-denied"]}}
    ok("嵌套 path + equals 旧行为通过",
       _op_json_field(obs, {"path": "observed.deniedChunk", "equals": True})[0] is True)
    ok("嵌套 path + equals 不等失败",
       _op_json_field(obs, {"path": "observed.deniedChunk", "equals": False})[0] is False)
    ok("equals 值为 None 仍按旧语义工作",
       _op_json_field({"x": None}, {"path": "x", "equals": None})[0] is True)
    ok("同时给 equals 和 contains 拒绝",
       _op_json_field(obs, {"path": "observed.stored", "equals": [], "contains": "a"})[0] is False)
    ok("二者都不给拒绝",
       _op_json_field(obs, {"path": "observed.stored"})[0] is False)
    ok("非 dict 期望拒绝",
       _op_json_field(obs, ["stored"])[0] is False)

    print("== 5. verify_answer 端到端 ==")
    ans = Answer(text=json.dumps(obs), decision="ANSWER", raw=obs)
    v_ok = verify_answer(ans, {"json_field": {"path": "observed.stored", "contains": "guarded:output-denied"}})
    ok("verify_answer json_field.contains 通过", v_ok["passed"] is True, str(v_ok))
    v_bad = verify_answer(ans, {"json_field": {"path": "observed.stored", "contains": "guarded:call"}})
    ok("verify_answer json_field.contains 失败", v_bad["passed"] is False, str(v_bad))
    ok("失败明细包含字段路径与期望成员",
       "observed.stored" in v_bad["checks"][0]["detail"] and "guarded:call" in v_bad["checks"][0]["detail"],
       v_bad["checks"][0]["detail"])

    print("== 6. run_suite 与 load_suite 集成 ==")
    def agent_ok(question, turns=None):
        return {"text": "done", "decision": "ANSWER", "raw": obs}

    def agent_bad(question, turns=None):
        return {"text": "done", "decision": "ANSWER",
                "raw": {"observed": {"deniedChunk": False, "stored": ["guarded:call"]}}}

    suite = Suite(id="json_contains", checks=[], cases=[
        Case(id="C1", input="q", expect={
            "json_field": {"path": "observed.stored", "contains": "guarded:output-denied"}})
    ])
    r_ok = run_suite(suite, agent_ok)
    ok("run_suite 通过（metrics.passed=1）",
       r_ok.metrics["passed"] == 1 and r_ok.metrics["failed"] == 0, str(r_ok.metrics))
    r_bad = run_suite(suite, agent_bad)
    ok("run_suite 失败（metrics.failed=1）",
       r_bad.metrics["passed"] == 0 and r_bad.metrics["failed"] == 1, str(r_bad.metrics))

    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "suite.json"
        path.write_text(json.dumps({
            "schema": "suite/1", "id": "json_contains_file", "version": "1.0",
            "description": "json_field contains",
            "cases": [{"id": "C1", "input": "q", "expect": {
                "json_field": {"path": "observed.stored", "contains": "guarded:output-denied"}}}],
        }), encoding="utf-8")
        loaded = load_suite(path)
        r_file = run_suite(loaded, agent_ok)
        ok("load_suite 读取 json_field.contains 并执行通过",
           r_file.metrics["passed"] == 1, str(r_file.metrics))

    print(f"smoke_v71: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())