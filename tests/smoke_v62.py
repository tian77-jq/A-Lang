"""smoke_v62 —— observe 报告固化来源元数据（格式/输入类型/是否适配）。

背景：真实案例归档里既有实机跑出的原生 trace，也有上游 issue 的导入快照
（smolagents / Google ADK / OTLP / OpenAI Agents / LangGraph）。旧报告不记录
实际识别成了什么格式、是不是经过适配，外部读者容易把导入快照当成实机数据。
本 smoke 验证：
1) 原生 list/dict 输入标记 alang/原生；
2) 文件自动识别 Google ADK 快照标记 google-adk/已适配；
3) JSONL 原生文件标记 layout=jsonl；
4) 空输入/None 不崩且标明 empty/none；
5) to_dict 与 Markdown 报告均包含来源信息；
6) _parse_text/_load_source 旧的三元组调用保持兼容。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.observe import (  # noqa: E402
    ObserveReport, _load_source, _parse_text, observe,
)

PASS = 0
FIXTURE = ROOT / "tests" / "fixtures" / "trace_adapters" / "google_adk_events.json"


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def span(sid: str = "s1") -> dict:
    return {"trace_id": "t1", "span_id": sid, "parent_id": "",
            "name": "agent.turn", "kind": "TURN",
            "start_ns": 0, "end_ns": 10_000_000, "attributes": {},
            "status": {"code": "OK", "message": ""}, "events": []}


def main() -> int:
    # 原生 list 输入
    rep_list = observe([span()], name="native-list")
    prev = rep_list.provenance
    ok("原生 list 输入来源元数据",
       prev == {"trace_format": "alang", "source_kind": "list",
                "layout": "list", "adapted": False}, str(prev))
    ok("原生 list 报告不标已适配",
       "格式 alang（原生）" in rep_list.to_markdown()
       and "已适配" not in rep_list.to_markdown())

    # 自动识别 Google ADK 文件快照
    rep_adk = observe(FIXTURE, trace_format="auto")
    padk = rep_adk.provenance
    ok("Google ADK 快照自动识别并标记已适配",
       padk.get("trace_format") == "google-adk" and padk.get("adapted") is True
       and padk.get("source_kind") == "file" and padk.get("layout") == "json", str(padk))
    md = rep_adk.to_markdown()
    ok("Markdown 展示来源与格式适配状态",
       "数据来源" in md and "file（json）" in md and "格式 google-adk（已适配）" in md)
    ok("to_dict 包含 provenance 且可 JSON 序列化",
       rep_adk.to_dict().get("provenance") == padk
       and bool(json.dumps(rep_adk.to_dict(), ensure_ascii=False)))

    # JSONL 原生文件
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "native.jsonl"
        p.write_text("\n".join([json.dumps(span("a")), json.dumps(span("b"))]) + "\n",
                     encoding="utf-8")
        rep_jsonl = observe(p, trace_format="auto")
        ok("JSONL 原生文件标记 layout=jsonl",
           rep_jsonl.provenance.get("layout") == "jsonl"
           and rep_jsonl.provenance.get("trace_format") == "alang"
           and rep_jsonl.provenance.get("adapted") is False
           and rep_jsonl.span_count == 2, str(rep_jsonl.provenance))

        # 空文件
        empty = Path(td) / "empty.jsonl"
        empty.write_text("  \n", encoding="utf-8")
        rep_empty = observe(empty)
        ok("空文件来源标记 empty 且有 warning",
           rep_empty.provenance.get("layout") == "empty"
           and rep_empty.provenance.get("trace_format") == "none"
           and bool(rep_empty.warnings))

    rep_none = observe(None)
    ok("None 输入不崩且标 source_kind=none",
       rep_none.provenance.get("source_kind") == "none"
       and rep_none.provenance.get("adapted") is False)

    # 旧调用兼容
    parsed, bad, warnings = _parse_text('{"name":"x","start_ns":0,"end_ns":1}')
    ok("_parse_text 仍返回旧三元组", isinstance(parsed, list) and isinstance(bad, int)
       and isinstance(warnings, list))
    items, bad2, warns2 = _load_source([span()])
    ok("_load_source 仍返回旧三元组", len(items) == 1 and bad2 == 0 and warns2 == [])

    default = ObserveReport()
    ok("手工构造 ObserveReport 默认 provenance 为空且可序列化",
       default.provenance == {} and "provenance" in default.to_dict())

    print(f"smoke_v62: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())