"""smoke_v59 —— 失败样本结构化：签名、失败模式聚类与报告落盘。

背景：在 12 个真实上游问题档案里，失败经常表现为「补丁后仍有同类断言失败」。
旧 result.json 只有逐条 checks，没有稳定失败签名/聚类，不利于跨运行对比与
把失败样本回灌到下一轮评测设计。本 smoke 验证新增的通用能力：
1) 失败用例带 failure.signature / kind / pattern / failed_checks / summary；
2) 相同失败模式跨用例聚合进 metrics.failure_patterns；
3) 签名不依赖实际输出的小幅变化，只由用例 id + 失败断言名 + 期望值决定；
4) 通过运行不写 failure，不产生失败聚类；
5) Markdown 报告出现失败模式聚类与失败签名，result.json 可 JSON 落盘；
6) 多轮失败同样有 failure，且模式带轮次前缀 Tn.*。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.suite import Case, CheckSpec, Suite, render_run_md, run_suite  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def make_suite() -> Suite:
    return Suite(
        id="failure_signature_smoke",
        version="1.0",
        checks=[
            CheckSpec(name="status_ok", type="equals", path="resp.raw.status", expect="ok"),
            CheckSpec(name="value_ok", type="equals", path="resp.raw.value", expect=1),
        ],
        cases=[Case(id="A", input="case a", expect={}), Case(id="B", input="case b", expect={})],
        thresholds={"pass_rate": 1.0},
    )


def bad_agent(status: str, value: int):
    def agent(question, turns=None):
        return {"text": "x", "decision": "ANSWER", "raw": {"status": status, "value": value}}
    return agent


def good_agent(question, turns=None):
    return {"text": "x", "decision": "ANSWER", "raw": {"status": "ok", "value": 1}}


def main() -> int:
    suite = make_suite()
    r1 = run_suite(suite, bad_agent("fail", 2))
    ok("失败运行门禁未通过", r1.metrics["thresholds_ok"] is False)
    ok("失败用例带 failure", all(isinstance(c.get("failure"), dict) for c in r1.cases))
    first = r1.cases[0]["failure"]
    ok("failure 含 12 位稳定签名", len(first["signature"]) == 12 and all(ch in "0123456789abcdef" for ch in first["signature"]),
       str(first.get("signature")))
    ok("failure 记录失败断言与期望/实际",
       [x["name"] for x in first["failed_checks"]] == ["status_ok", "value_ok"]
       and first["failed_checks"][0]["expected"] == "ok"
       and first["failed_checks"][0]["actual"] == "fail")
    ok("failure 记录可读摘要", "status_ok" in first["summary"] and "fail" in first["summary"])
    pats = r1.metrics.get("failure_patterns") or []
    ok("failure_patterns 聚合两个用例到同一模式",
       len(pats) == 1 and pats[0]["pattern"] == "status_ok+value_ok"
       and pats[0]["count"] == 2 and pats[0]["case_ids"] == ["A", "B"], json.dumps(pats, ensure_ascii=False))

    # 实际输出变了但失败断言与期望不变 → 同一用例签名稳定。
    r2 = run_suite(suite, bad_agent("other", 3))
    ok("实际值变化不影响同用例失败签名",
       [c["failure"]["signature"] for c in r1.cases] == [c["failure"]["signature"] for c in r2.cases])
    # 失败断言集合变化 → 签名应变化。
    suite_one = Suite(id="one_check", version="1.0",
                      checks=[CheckSpec(name="status_ok", type="equals", path="resp.raw.status", expect="ok")],
                      cases=[Case(id="A", input="case a", expect={})])
    r_one = run_suite(suite_one, bad_agent("fail", 2))
    ok("失败断言集合变化会改变签名",
       r_one.cases[0]["failure"]["signature"] != first["signature"])

    md = render_run_md(r1, suite)
    ok("Markdown 报告出现失败模式聚类", "## 失败模式聚类" in md and "status_ok+value_ok" in md)
    ok("Markdown 失败用例表出现签名", first["signature"] in md)

    with tempfile.TemporaryDirectory() as td:
        r_disk = run_suite(suite, bad_agent("fail", 2), out_dir=Path(td))
        result_path = next(Path(td).rglob("result.json"))
        saved = json.loads(result_path.read_text(encoding="utf-8"))
        ok("result.json 可序列化并保留 failure",
           all("failure" in c for c in saved["cases"])
           and saved["metrics"]["failure_patterns"][0]["pattern"] == "status_ok+value_ok")
        ok("落盘路径仍是 out_dir/run_id/result.json", result_path.parent.name == r_disk.meta.run_id)

    r_ok = run_suite(suite, good_agent)
    ok("全部通过时不写 failure 且无失败聚类",
       r_ok.metrics["thresholds_ok"] is True
       and all("failure" not in c for c in r_ok.cases)
       and r_ok.metrics.get("failure_patterns") == [])

    # 多轮失败：失败模式带轮次前缀。
    mt = Suite(
        id="multi_turn_failure", version="1.0",
        checks=[CheckSpec(name="status_ok", type="equals", path="resp.raw.status", expect="ok")],
        cases=[Case(id="MT", input="q1", turns=["q1", "q2"], expect_turns=[{}, {}])],
    )
    def mt_agent(question, turns=None):
        return {"text": "x", "decision": "ANSWER", "raw": {"status": "bad" if len(turns or []) == 2 else "ok"}}
    rmt = run_suite(mt, mt_agent)
    f = rmt.cases[0].get("failure") or {}
    ok("多轮失败记录 failure 与轮次模式",
       rmt.cases[0]["passed"] is False and f.get("pattern") == "T2.status_ok"
       and f.get("kind") == "check_failed", json.dumps(f, ensure_ascii=False))
    ok("多轮 failure_patterns 含轮次模式",
       any(p["pattern"] == "T2.status_ok" and p["count"] == 1 for p in rmt.metrics.get("failure_patterns") or []))

    # 后端抛异常：即便同时触发多条断言失败，也应归类为 backend_error。
    def boom(question, turns=None):
        raise RuntimeError("backend exploded")
    rb = run_suite(suite, boom)
    fb = rb.cases[0].get("failure") or {}
    ok("后端异常归为 backend_error 而非普通断言失败",
       rb.metrics["thresholds_ok"] is False and fb.get("kind") == "backend_error"
       and fb.get("failed_checks"), json.dumps(fb, ensure_ascii=False))

    print(f"smoke_v59: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())