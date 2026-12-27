"""smoke_v69 —— 内联 suite DSL 用例 id 冲突必须在声明期报错。

对应上游复盘（mastra-ai/mastra #34607）：调用方传入的命名键若在 keyed map 中
重复，不能静默后者覆盖前者。A-Lang 的 suite.json 加载期已校验重复 case id，
但内联 `suite(...)` 构建器此前不校验：显式重复 id 会进入 run()/report()，
自动生成的 Cxxx 也可能与显式 id 撞车。本测试锁定声明期 fail-closed 与自动跳号。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import SuiteConfigError, suite  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def main() -> int:
    print("== 1. 显式重复 case id 在声明期报错，且不污染套件 ==")
    with suite("dup_explicit", version="1.0") as s:
        s.case("第一条", id="same", decision="ANSWER")
        raised = None
        try:
            s.case("第二条", id="same", decision="ANSWER")
        except SuiteConfigError as exc:
            raised = str(exc)
        ok("重复显式 id 抛出 SuiteConfigError", raised is not None)
        ok("错误信息包含重复 id 与套件名",
           raised is not None and "'same'" in raised and "dup_explicit" in raised,
           raised or "")
        ok("报错后没有追加半条用例", len(s) == 1, "len=%d" % len(s))
        ok("已声明的第一条用例保持不变",
           [c.id for c in s] == ["same"] and s.questions() == ["第一条"])

    print("== 2. 自动 id 跳过被显式占用的 Cxxx ==")
    with suite("auto_skip", version="1.0") as s2:
        s2.case("显式占 C001", id="C001", decision="ANSWER")
        s2.case("自动第一条", decision="ANSWER")
        s2.case("自动第二条", decision="ANSWER")
    ids = [c.id for c in s2]
    ok("自动 id 跳号且全唯一", ids == ["C001", "C002", "C003"], str(ids))
    ok("自动 id 不复用另一个显式 id 的位置", len(ids) == len(set(ids)))

    print("== 3. 显式 id 可占用未来自动位，自动生成继续后移 ==")
    with suite("reserve_future", version="1.0") as s3:
        s3.case("第一条自动", decision="ANSWER")
        s3.case("显式 C003", id="C003", decision="ANSWER")
        s3.case("第二条自动", decision="ANSWER")
    ids3 = [c.id for c in s3]
    ok("自动从 C004 继续，不覆盖 C003", ids3 == ["C001", "C003", "C004"], str(ids3))

    print("== 4. 正常唯一 id 保持原行为，可落盘与重载 ==")
    with suite("normal_ids", version="1.0") as s4:
        s4.case("q1", id="QA_1", decision="ANSWER")
        s4.case("q2", id="QA_2", decision="ANSWER")
        s4.case("q3", decision="ANSWER")
    ok("正常显式/自动 id 顺序不变",
       [c.id for c in s4] == ["QA_1", "QA_2", "C003"],
       str([c.id for c in s4]))
    with tempfile.TemporaryDirectory() as td:
        path = s4.save(Path(td) / "normal" / "suite.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        ok("落盘 suite.json 保留 3 条唯一 id",
           [c["id"] for c in data["cases"]] == ["QA_1", "QA_2", "C003"],
           str([c["id"] for c in data["cases"]]))

    print("== 5. to_suite 原生对象同样无重复 id ==")
    native = s2.to_suite()
    native_ids = [c.id for c in native.cases]
    ok("to_suite 用例 id 唯一且顺序一致",
       native_ids == ["C001", "C002", "C003"], str(native_ids))

    print(f"smoke_v69: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())