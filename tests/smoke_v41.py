"""observe 可观测性体检回归（v0.19.10 增补，2026-12-19）。

评测要看结果，可观测性要看「运行时到底发生了什么」：

1. 演示 trace：3 trace / 15 span → 错 3 span / 2 trace、失败聚类归一、根因候选、tool.search 循环告警、
   token/成本按模型与环节归因、7 维评分（96.0 A）、状态 failing、P0 建议在前。
2. 健壮性：空输入不崩（empty / 0 分 / D）；JSONL 坏行与非对象跳过并计数；OTel 风格字段
   （start_time_unix_nano / status_code / attributes key-value 列表）可解析；未结束、孤立、
   重复 span_id、负耗时都能识别；JSON 数组 / 内存 dict / Span 对象三种 source 都支持；
   非文件路径类型抛 TypeError。
3. SLO：超过 P95 目标与错误率目标各给 P1 建议；干净 trace 达标且判 healthy。
4. 评分逻辑：没有状态字段/没有 token 属性时对应维度低分并在报告里明确说缺什么。
5. CLI：--demo 落盘 md/json；缺 --trace 退出 2；文件不存在退出 2；全坏行文件仍给出空报告；
   --slo-p95-ms 显示未达标。
6. NL：「分析 trace 的可观测性」→ action=observe；带「演示」返回演示报告；带真实路径可读文件。

跑法：python tests/smoke_v41.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import nl  # noqa: E402
from alang.observe import ObserveReport, demo_trace, observe  # noqa: E402
from alang.trace import Span  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def t_demo() -> None:
    rep = observe(demo_trace(), name="demo")
    check("演示 trace 规模 3 trace / 15 span",
          rep.trace_count == 3 and rep.span_count == 15,
          "%d/%d" % (rep.trace_count, rep.span_count))
    check("错误统计：3 个错误 span / 2 条出错 trace",
          rep.error_spans == 3 and rep.error_traces == 2, "%d/%d" % (rep.error_spans, rep.error_traces))
    check("状态判 failing", rep.status == "failing" and "出错" in rep.status_text, rep.status)
    lat = rep.latency_ms
    check("延迟统计字段齐全且 p50<=p95<=p99",
          all(k in lat for k in ("p50", "p90", "p95", "p99", "max", "mean"))
          and lat["p50"] <= lat["p95"] <= lat["p99"], str(lat))
    check("trace 端到端延迟已计算", rep.trace_latency_ms.get("max", 0) >= 1400.0,
          str(rep.trace_latency_ms))
    check("失败聚类按签名归一（含 N，不再带具体数字）",
          rep.failure_clusters and any("timeout: HTTP N for request N" == r["message"]
                                       for r in rep.failure_clusters), str(rep.failure_clusters))
    causes = {r["name"] for r in rep.root_causes}
    check("根因候选落在叶子失败节点（tool.search / llm.answer）",
          "tool.search" in causes and "llm.answer" in causes, str(causes))
    check("循环告警识别 tool.search × 4",
          rep.loops and rep.loops[0]["name"] == "tool.search" and rep.loops[0]["count"] == 4,
          str(rep.loops))
    check("最慢 span 与自身耗时排名非空",
          len(rep.slowest_spans) == 5 and rep.self_time
          and rep.self_time[0]["name"] == "llm.answer", str(rep.self_time[:2]))
    check("关键路径覆盖 3 条 trace 且含 2 个以上节点",
          len(rep.critical_paths) == 3 and all(len(c["path"]) >= 2 for c in rep.critical_paths))
    check("token 合计 5200、覆盖 27%",
          rep.tokens["total_tokens"] == 5200 and abs(rep.tokens["coverage"] - 4 / 15) < 0.01,
          str(rep.tokens.get("total_tokens")))
    check("token 按模型与环节归因",
          rep.tokens["by_model"] and rep.tokens["by_model"][0]["model"] == "demo-llm"
          and len(rep.tokens["by_name"]) == 2)
    check("评分 7 维且权重合计 100",
          len(rep.scorecard) == 7 and sum(r["weight"] for r in rep.scorecard) == 100)
    check("可观测性成熟度 96.0 / A",
          rep.observability_score == 96.0 and rep.grade == "A"
          and rep.grade_label == "优秀", "%s/%s" % (rep.observability_score, rep.grade))
    check("建议 P0 在最前，含循环 P1 与成本 P2",
          rep.advice and rep.advice[0].priority == "P0"
          and any(it.area == "循环与重复调用" and it.priority == "P1" for it in rep.advice)
          and any(it.area == "成本可见性" and it.priority == "P2" for it in rep.advice))
    md = rep.to_markdown()
    for sec in ("# 可观测性体检", "## 一、先看结论", "## 二、哪里慢、哪里错",
                "### 最慢的 span", "### 自身耗时排名", "### 最长链路（关键路径）",
                "### 失败聚类", "### 根因候选", "### 重复调用", "## 三、Token 与成本去向",
                "## 四、可观测性成熟度评分（7 维）", "## 五、数据质量与完整性提醒",
                "## 六、优化建议（按优先级）", "## 七、下一步命令"):
        check("Markdown 含：%s" % sec, sec in md)
    data = rep.to_dict()
    check("to_dict 可 JSON 序列化且字段一致",
          isinstance(json.dumps(data, ensure_ascii=False), str)
          and data["span_count"] == 15 and len(data["scorecard"]) == 7
          and data["advice"][0]["priority"] == "P0")


def t_robustness() -> None:
    empty = observe([])
    check("空输入：empty / 0 分 / D / 不崩",
          empty.span_count == 0 and empty.status == "empty" and empty.observability_score == 0.0
          and empty.grade == "D" and empty.advice)
    check("空输入报告可读", "无数据" in empty.to_markdown() and "没有可分析的 span" in empty.status_text)
    lines = [
        json.dumps({"trace_id": "t1", "span_id": "s1", "parent_id": "", "name": "root",
                    "start_time_unix_nano": 0, "end_time_unix_nano": 100_000_000,
                    "status_code": 2, "error_message": "boom 123",
                    "attributes": [{"key": "total_tokens", "value": {"intValue": 100}}]}),
        json.dumps({"trace_id": "t1", "span_id": "s2", "parent_id": "s1", "name": "tool",
                    "start_ns": 0, "end_ns": 50_000_000, "status": {"code": "OK"}}),
        json.dumps({"trace_id": "t1", "span_id": "s3", "parent_id": "missing", "name": "orphan",
                    "start_ns": 10_000_000, "end_ns": 20_000_000, "status": {"code": "OK"}}),
        json.dumps({"trace_id": "t1", "span_id": "s2", "parent_id": "s1", "name": "dup",
                    "start_ns": 0, "end_ns": 5_000_000}),
        json.dumps({"trace_id": "t2", "span_id": "u1", "parent_id": "", "name": "never_end",
                    "start_ns": 0}),
        json.dumps({"trace_id": "t2", "span_id": "n1", "parent_id": "", "name": "negative",
                    "start_ns": 100, "end_ns": 50}),
        "{bad json line",
        "12345",
    ]
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "dirty.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        rep = observe(path)
    a = rep.anomalies
    check("坏行/非对象被跳过并计数为 2", a["bad_lines"] == 2 and any("第 7 行" in w for w in rep.warnings),
          str(rep.warnings))
    check("解析有效 span 6 个，分为 2 条 trace", rep.span_count == 6 and rep.trace_count == 2,
          "%d/%d" % (rep.span_count, rep.trace_count))
    check("OTel 风格字段：错误 + 耗时 100ms + 100 tokens 解析成功",
          rep.error_spans == 1 and rep.tokens["total_tokens"] == 100
          and rep.latency_ms["max"] >= 100.0, str(rep.latency_ms))
    check("识别孤立 span=1、重复 span_id=1、未结束=1、负耗时=1",
          a["orphans"] == 1 and a["duplicates"] == 1 and a["unfinished"] == 1
          and a["negative_duration"] == 1, str(a))
    check("错误消息里的数字被归一成 N",
          rep.failure_clusters and rep.failure_clusters[0]["message"] == "boom N",
          str(rep.failure_clusters))
    advice_areas = {it.area for it in rep.advice}
    check("脏数据触发对应建议（链路完整性/关联完整性/数据质量）",
          {"链路完整性", "关联完整性", "数据质量"} <= advice_areas, str(advice_areas))
    # Span 对象 / JSON 数组 / dict 列表
    spans = [Span(trace_id="x", span_id="1", parent_id=None, name="root", kind="TURN",
                  start_ns=0, end_ns=2_000_000, status={"code": "OK", "message": ""}),
             Span(trace_id="x", span_id="2", parent_id="1", name="child", kind="TOOL",
                  start_ns=0, end_ns=1_000_000, status={"code": "OK", "message": ""})]
    rep_obj = observe(spans)
    check("直接接受 Span 对象列表", rep_obj.span_count == 2 and rep_obj.trace_count == 1
          and rep_obj.status == "healthy")
    with tempfile.TemporaryDirectory() as td:
        arr = Path(td) / "arr.json"
        arr.write_text(json.dumps([s.to_dict() for s in spans]), encoding="utf-8")
        rep_arr = observe(arr)
    check("接受 JSON 数组文件", rep_arr.span_count == 2 and rep_arr.observability_score > 0)
    check("非法 source 类型抛 TypeError",
          _raises_type(lambda: observe(123)) is True)


def _raises_type(fn) -> bool:
    try:
        fn()
        return False
    except TypeError:
        return True


def t_slo_and_scores() -> None:
    rep = observe(demo_trace(), slo_p95_ms=500, slo_error_rate=0.01)
    check("SLO 超线：p95_ok=False 且 error_rate_ok=False",
          rep.slo.get("p95_ok") is False and rep.slo.get("error_rate_ok") is False, str(rep.slo))
    check("SLO 超线生成对应 P1 建议",
          any(it.area == "时延 SLO" and it.priority == "P1" for it in rep.advice)
          and any(it.area == "错误率 SLO" and it.priority == "P1" for it in rep.advice))
    md = rep.to_markdown()
    check("Markdown 结论含 SLO 未达标", "未达标" in md and "SLO" in md)
    clean = [{"trace_id": "ok", "span_id": "1", "parent_id": "", "name": "root",
              "start_ns": 0, "end_ns": 100_000_000, "status": {"code": "OK", "message": ""},
              "attributes": {"total_tokens": 10, "cost_usd": 0.001}},
             {"trace_id": "ok", "span_id": "2", "parent_id": "1", "name": "child",
              "start_ns": 0, "end_ns": 50_000_000, "status": {"code": "OK", "message": ""},
              "attributes": {"total_tokens": 5}}]
    good = observe(clean, slo_p95_ms=200, slo_error_rate=0.1)
    check("干净 trace + 宽松 SLO → healthy 且 SLO 达标",
          good.status == "healthy" and good.slo.get("p95_ok") is True
          and good.slo.get("error_rate_ok") is True, "%s %s" % (good.status, good.slo))
    bare = observe([{"trace_id": "b", "span_id": "1", "name": "bare",
                     "start_ns": 0, "end_ns": 1_000_000}])
    sc = {r["key"]: r["score"] for r in bare.scorecard}
    check("无状态字段 → 错误可见性 0 分；无 token → 成本 25 分",
          sc["error"] == 0 and sc["cost"] == 25, str(sc))
    md2 = bare.to_markdown()
    check("无 token 时明确提示缺成本层", "没有 token / cost 属性" in md2)
    check("无状态字段给出 P1 建议（错误可见性）",
          any(it.area == "错误可见性" for it in bare.advice))


def t_cli() -> None:
    py = sys.executable
    with tempfile.TemporaryDirectory() as td:
        md_path, js_path = Path(td) / "obs.md", Path(td) / "obs.json"
        r = subprocess.run([py, "-X", "utf8", "-m", "alang", "observe", "--demo",
                            "--md", str(md_path), "--json", str(js_path)],
                           cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        ok = (r.returncode == 0 and md_path.exists() and js_path.exists()
              and "## 一、先看结论" in md_path.read_text(encoding="utf-8"))
        data = json.loads(js_path.read_text(encoding="utf-8")) if ok else {}
        check("CLI `observe --demo --md --json` 退出 0 并落盘",
              ok and data.get("span_count") == 15 and len(data.get("scorecard", [])) == 7,
              r.stderr[-300:])
        empty = subprocess.run([py, "-X", "utf8", "-m", "alang", "observe"], cwd=str(ROOT),
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("CLI 无参数提示用法并退出 2",
              empty.returncode == 2 and "--trace" in empty.stdout and "--demo" in empty.stdout)
        missing = subprocess.run([py, "-X", "utf8", "-m", "alang", "observe",
                                  "--trace", str(Path(td) / "nope.jsonl")],
                                 cwd=str(ROOT), capture_output=True, text=True,
                                 encoding="utf-8", errors="replace")
        check("CLI 文件不存在：友好报错并退出 2（无 traceback）",
              missing.returncode == 2 and "读取 trace 失败" in missing.stdout
              and "Traceback" not in missing.stderr, missing.stderr[-300:])
        bad = Path(td) / "bad.jsonl"
        bad.write_text("not json\nstill not json\n", encoding="utf-8")
        rb = subprocess.run([py, "-X", "utf8", "-m", "alang", "observe", "--trace", str(bad)],
                            cwd=str(ROOT), capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
        check("CLI 全坏行文件：仍出报告（empty + 警告）而非崩溃",
              rb.returncode == 0 and "第 1 行不是合法 JSON" in rb.stdout
              and "无数据" in rb.stdout, rb.stderr[-300:])
        slo = subprocess.run([py, "-X", "utf8", "-m", "alang", "observe", "--demo",
                              "--slo-p95-ms", "500"], cwd=str(ROOT), capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
        check("CLI `--slo-p95-ms` 显示 SLO 未达标",
              slo.returncode == 0 and "P95" in slo.stdout and "未达标" in slo.stdout)
        rv_missing = subprocess.run([py, "-X", "utf8", "-m", "alang", "review",
                                     "--profile", str(Path(td) / "nope.json")],
                                    cwd=str(ROOT), capture_output=True, text=True,
                                    encoding="utf-8", errors="replace")
        check("CLI review 画像文件不存在：友好报错退出 2（无 traceback）",
              rv_missing.returncode == 2 and "读取画像失败" in rv_missing.stdout
              and "Traceback" not in rv_missing.stderr, rv_missing.stderr[-300:])
        bad_json = Path(td) / "broken.json"
        bad_json.write_text("{not json", encoding="utf-8")
        rv_bad = subprocess.run([py, "-X", "utf8", "-m", "alang", "review",
                                 "--profile", str(bad_json)], cwd=str(ROOT), capture_output=True,
                                text=True, encoding="utf-8", errors="replace")
        check("CLI review 画像 JSON 损坏：友好报错退出 2（无 traceback）",
              rv_bad.returncode == 2 and "读取画像失败" in rv_bad.stdout
              and "Traceback" not in rv_bad.stderr, rv_bad.stderr[-300:])
        rv_pat = subprocess.run([py, "-X", "utf8", "-m", "alang", "review",
                                 "--pattern", "no_such_pattern"], cwd=str(ROOT),
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("CLI review 未知架构：友好报错退出 2（无 traceback）",
              rv_pat.returncode == 2 and "评审失败" in rv_pat.stdout
              and "未知架构" in rv_pat.stdout and "Traceback" not in rv_pat.stderr,
              rv_pat.stdout[-200:] + rv_pat.stderr[-200:])


def t_nl() -> None:
    it = nl.parse_intent("帮我分析这个 trace 的可观测性，看看慢在哪", use_cloud=False)
    check("NL 意图「trace 可观测性」→ observe", it.action == "observe", repr(it))
    rep = nl.run("用演示 trace 分析可观测性", use_cloud=False)
    check("NL run「演示 trace」返回 ObserveReport（15 span / failing）",
          isinstance(rep, ObserveReport) and rep.span_count == 15 and rep.status == "failing",
          getattr(rep, "status", repr(rep)))
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "one.jsonl"
        path.write_text(json.dumps(demo_trace()[0]) + "\n", encoding="utf-8")
        rep2 = nl.run("分析 %s 的 trace 可观测性" % path, use_cloud=False)
    check("NL 带真实路径读取 trace 文件",
          isinstance(rep2, ObserveReport) and rep2.trace_count == 1 and rep2.span_count == 1,
          getattr(rep2, "trace_count", repr(rep2)))
    err = None
    try:
        nl.run("分析 trace 的可观测性", use_cloud=False)
    except ValueError as exc:
        err = str(exc)
    check("NL 没有路径也没有演示词：给出可操作的 ValueError",
          err is not None and "trace" in err, str(err))


def t_press_trace() -> None:
    from alang import load, press, tracer

    tracer.clear()
    agent = load("mock")
    rep = press(agent, ["hello", "hi"], qps=10, duration=0.2, concurrency=2)
    spans = tracer.export()
    press_sp = next((s for s in spans if s["name"] == "press"), None)
    asks = [s for s in spans if s["name"] == "agent.ask"]
    check("press 批次内请求共享 press trace_id 并挂在 press 根 span 下",
          press_sp is not None and rep.total >= 1 and bool(asks)
          and all(s["trace_id"] == press_sp["trace_id"]
                  and s["parent_id"] == press_sp["span_id"] for s in asks),
          str([(s.get("trace_id"), s.get("parent_id")) for s in spans]))
    o = observe(spans, name="press")
    check("observe(press trace)：单 trace、有父子层级、不误报循环",
          o.trace_count == 1 and bool(o.critical_paths) and o.loops == [],
          "%d %s %s" % (o.trace_count, o.critical_paths, o.loops))
    tracer.clear()
    roots = [{"trace_id": "batch", "span_id": "r%d" % i, "parent_id": "", "name": "agent.ask",
              "kind": "TURN", "start_ns": i * 1_000_000, "end_ns": i * 1_000_000 + 500_000,
              "status": {"code": "OK", "message": ""}} for i in range(5)]
    o2 = observe(roots)
    md2 = o2.to_markdown()
    check("同 trace 多个并列根 span 不误报循环", o2.loops == [], str(o2.loops))
    check("毫秒级窗口不再被格式化成 0.0 秒",
          "观测窗口 0.0 秒" not in md2 and "观测窗口 0.00" in md2)


def main() -> int:
    print("== smoke_v41：observe 可观测性体检 ==")
    t_demo()
    t_robustness()
    t_slo_and_scores()
    t_cli()
    t_nl()
    t_press_trace()
    if FAILS:
        print("\nsmoke_v41: FAIL %d 项" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("\nsmoke_v41: 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())