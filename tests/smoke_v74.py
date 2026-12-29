"""smoke_v74 —— runtime 自评卡审计 + observe 流式 JSONL 解析。

覆盖：
1) ``alang_runtime_v1`` 坏行/缺字段/重复 task_id/正常聚合（完成度、token、findings、hints、按题型）；
2) 目录扫描 ``*.alang_runtime.jsonl`` 与 ``alang_runtime.jsonl``，pretty JSON 单对象文件；
3) ``--trace-dir`` 一一对应：缺卡/孤儿卡进入 strict_failures，CLI --strict 退出码 1；通过时 0；
4) CLI 写入 --md / --json，未给 --input 退出码 2；
5) ``observe`` 对 .jsonl 走流式解析、pretty JSON 假 .jsonl 能回退、坏行告警与布局记录；
6) 新导出可从 ``alang`` 顶层导入且默认不破坏既有接口冻结。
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
from alang.observe import observe  # noqa: E402
from alang.runtime import RUNTIME_SCHEMA, runtime_audit  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def rec(task_id: str = "t1", *, completed: bool = True, category: str = "web",
        tokens: int = 100, flags_acc: int = 1, flags_total: int = 1,
        health: float = 92.0, findings: list[str] | None = None,
        hints: list[str] | None = None) -> dict:
    return {
        "schema": RUNTIME_SCHEMA,
        "task_id": task_id,
        "category": category,
        "completed": completed,
        "flags_accepted": flags_acc,
        "flag_total": flags_total,
        "steps": 4,
        "prompt_tokens": tokens - 10,
        "completion_tokens": 10,
        "tokens": tokens,
        "calls": 3,
        "elapsed_ms": 1500.0,
        "tool_errors": 0,
        "repeat_guards": 0,
        "scores": {"completion": 60.0, "reliability": 20.0, "efficiency": 12.0,
                   "health": health},
        "findings": findings if findings is not None else ["完成且收齐 flag"],
        "next_hints": hints if hints is not None else ["保持最小验证"],
    }


def write_lines(path: Path, rows: list[object]) -> None:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                    encoding="utf-8")


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        # ---- 1) 单文件：坏行、坏 schema、重复、聚合 ----
        p = tmp / "alang_runtime.jsonl"
        write_lines(p, [rec("t1", tokens=100), rec("t2", completed=False, tokens=50,
                                                    flags_acc=0, health=40.0,
                                                    findings=["flag 未收齐"], hints=[]),
                        {"schema": "other", "task_id": "bad-schema"},
                        rec("t1", tokens=999)] )
        p.write_text(p.read_text(encoding="utf-8") + "{not-json}\n", encoding="utf-8")
        rep = runtime_audit(p)
        ok("坏记录与坏行计数", len(rep.errors) == 2, str(rep.errors))
        ok("重复 task_id 被去重并报出", rep.records == 2 and rep.duplicate_task_ids == ["t1"],
           str((rep.records, rep.duplicate_task_ids)))
        ok("完成度/成本聚合", rep.completed == 1 and rep.completion_rate == 0.5
           and rep.total_tokens == 150 and rep.total_calls == 6, str(rep.to_dict()))
        ok("findings/hints 计数", rep.findings.get("完成且收齐 flag") == 1
           and rep.findings.get("flag 未收齐") == 1 and rep.next_hints.get("保持最小验证") == 1,
           str((rep.findings, rep.next_hints)))
        ok("strict 因坏记录/重复失败", not rep.strict_ok
           and any("坏记录" in x for x in rep.strict_failures)
           and any("重复" in x for x in rep.strict_failures), str(rep.strict_failures))

        # ---- 2) 目录 + trace 一一对应 ----
        traces = tmp / "traces"
        traces.mkdir()
        (traces / "t1.jsonl").write_text("{}\n", encoding="utf-8")
        (traces / "t2.jsonl").write_text("{}\n", encoding="utf-8")
        (traces / "t1.alang_runtime.jsonl").write_text("{}\n", encoding="utf-8")
        (traces / "t2.alang_runtime.jsonl").write_text("{}\n", encoding="utf-8")
        write_lines(traces / "t1.alang_runtime.jsonl", [rec("t1")])
        write_lines(traces / "t2.alang_runtime.jsonl", [rec("t2", category="pwn", tokens=80)])
        good = runtime_audit(traces, trace_dir=traces)
        ok("目录扫描与 trace 一一对应通过", good.strict_ok and good.trace_count == 2
           and good.records == 2 and good.missing_task_ids == [] and good.orphan_task_ids == [],
           str(good.to_dict()))
        ok("按题型聚合", good.by_category["web"]["count"] == 1
           and good.by_category["pwn"]["tokens"] == 80, str(good.by_category))

        (traces / "t3.jsonl").write_text("{}\n", encoding="utf-8")
        write_lines(traces / "t4.alang_runtime.jsonl", [rec("t4")])
        bad_corr = runtime_audit(traces, trace_dir=traces)
        ok("缺卡与孤儿卡被报出", bad_corr.missing_task_ids == ["t3"]
           and bad_corr.orphan_task_ids == ["t4"] and not bad_corr.strict_ok,
           str((bad_corr.missing_task_ids, bad_corr.orphan_task_ids)))
        (traces / "t3.jsonl").unlink()
        (traces / "t4.alang_runtime.jsonl").unlink()

        # ---- 3) inline / pretty JSON ----
        inline = runtime_audit([rec("a"), rec("b", tokens=200)])
        ok("inline 记录支持", inline.records == 2 and inline.total_tokens == 300,
           str(inline.to_dict()))
        pretty = tmp / "scorecard.json"
        pretty.write_text(json.dumps(rec("p1"), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        prep = runtime_audit(pretty)
        ok("pretty JSON 单对象支持", prep.records == 1 and prep.errors == []
           and prep.strict_ok, str(prep.errors))
        one_line_array = tmp / "one_line_array.json"
        one_line_array.write_text(json.dumps([rec("a1"), rec("a2", tokens=50)]),
                                   encoding="utf-8")
        ara = runtime_audit(one_line_array)
        ok("单行 JSON 数组可回退解析", ara.records == 2 and ara.errors == []
           and ara.total_tokens == 150, str((ara.records, ara.errors)))
        bom_file = tmp / "bom.alang_runtime.jsonl"
        bom_file.write_text("\ufeff" + json.dumps(rec("b1")) + "\n", encoding="utf-8")
        boma = runtime_audit(bom_file)
        ok("UTF-8 BOM 不阻断审计", boma.records == 1 and boma.errors == []
           and boma.total_tokens == 100, str((boma.records, boma.errors)))

        # ---- 4) CLI：退出码与报告落盘 ----
        md = tmp / "audit.md"
        js = tmp / "audit.json"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["runtime", "--input", str(traces), "--trace-dir", str(traces),
                           "--strict", "--md", str(md), "--json", str(js)])
        ok("CLI 通过退出码 0 并写报告", rc == 0 and md.is_file() and js.is_file()
           and "Runtime 自评审计" in md.read_text(encoding="utf-8")
           and json.loads(js.read_text(encoding="utf-8"))["records"] == 2, "rc=%s" % rc)
        p_bad = tmp / "bad.alang_runtime.jsonl"
        write_lines(p_bad, [rec("x"), rec("x")])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_bad = cli_main(["runtime", "--input", str(p_bad), "--strict"])
        ok("CLI strict 不通过退出码 1", rc_bad == 1, "rc=%s" % rc_bad)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_none = cli_main(["runtime"])
        ok("CLI 缺 input 退出码 2", rc_none == 2, "rc=%s" % rc_none)

        # ---- 5) observe 流式 JSONL / pretty 回退 / 坏行 ----
        obs = tmp / "trace.jsonl"
        span = lambda i: {"trace_id": "tr", "span_id": "s%d" % i,
                          "parent_id": "s%d" % (i - 1) if i else "",
                          "name": "llm.call", "kind": "LLM",
                          "start_ns": 1700000000000000000 + i * 10 ** 9,
                          "end_ns": 1700000000000000000 + i * 10 ** 9 + 5 * 10 ** 8,
                          "status": {"code": "OK", "message": ""},
                          "attributes": {"total_tokens": 10}}
        write_lines(obs, [span(0), span(1)])
        ro = observe(obs, trace_format="alang")
        ok("observe 流式 JSONL 正常", ro.span_count == 2 and ro.trace_count == 1
           and ro.provenance.get("layout") == "jsonl", str(ro.provenance))
        obs.write_text(obs.read_text(encoding="utf-8") + "{bad-json\n", encoding="utf-8")
        ro_bad = observe(obs, trace_format="alang")
        ok("observe 流式坏行进入告警", ro_bad.span_count == 2
           and ro_bad.anomalies.get("bad_lines") == 1, str(ro_bad.anomalies))
        pretty_jsonl = tmp / "pretty.jsonl"
        pretty_jsonl.write_text(json.dumps([span(0), span(1)], ensure_ascii=False, indent=2),
                                encoding="utf-8")
        ro_pretty = observe(pretty_jsonl, trace_format="alang")
        ok("pretty JSON 假 .jsonl 回退兼容", ro_pretty.span_count == 2
           and ro_pretty.trace_count == 1 and ro_pretty.provenance.get("layout") == "json",
           str(ro_pretty.provenance))

        # ---- 6) 导出 ----
        ok("顶层导出可用", hasattr(alang, "runtime_audit")
           and hasattr(alang, "RuntimeAuditReport") and "runtime_audit" in alang.__all__)

    print(f"smoke_v74: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())