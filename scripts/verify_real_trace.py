#!/usr/bin/env python3
"""真实 trace 接入验证：OpenAI Agents SDK + LangGraph → A-Lang observe。

做了什么（全部真实运行，不使用合成 fixture）：

1. 用隔离目录里的 openai-agents SDK 跑一道真实工具调用题，通过 SDK 的
   TracingProcessor 捕获原生 trace.span export；
2. 用 langgraph StateGraph 跑同一道题，通过 LangChain callback 捕获 run 记录；
3. 用 `alang observe --trace-format auto` 分别体检两份原始 trace，并验证
   auto 检测出的格式、span 数、tokens 与错误率；
4. 结果保存到 reports/trace_verify_<date>/，可复现。

用法：
    python scripts/verify_real_trace.py
    python scripts/verify_real_trace.py --case-index 0 --out-dir reports/trace_verify_2026-12-22
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.trace_adapters import adapt_trace, detect_format  # noqa: E402


def _run_worker(name: str, worker: Path, vendor: Path, raw_out: Path,
                case_index: int, model: str, timeout: float, log_path: Path) -> dict[str, Any]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + str(vendor) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    cmd = [sys.executable, str(worker), "--out", str(raw_out),
           "--case-index", str(case_index), "--model", model, "--timeout", str(timeout)]
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True,
                          text=True, encoding="utf-8")
    log_path.write_text(
        "$ " + " ".join(cmd) + "\n" + proc.stdout + "\n[stderr]\n" + proc.stderr + "\n",
        encoding="utf-8", newline="\n")
    return {"command": cmd, "returncode": proc.returncode,
            "stdout": proc.stdout[-2000:], "stderr": proc.stderr[-1000:],
            "raw_path": str(raw_out), "log_path": str(log_path)}


def _observe_via_cli(raw_path: Path, name: str, json_out: Path, md_out: Path,
                     fmt: str = "auto") -> dict[str, Any]:
    cmd = [sys.executable, "-m", "alang", "observe",
           "--trace", str(raw_path), "--trace-format", fmt,
           "--name", name, "--json", str(json_out), "--md", str(md_out), "--top", "5"]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True,
                          text=True, encoding="utf-8")
    return {"command": cmd, "returncode": proc.returncode,
            "stdout_tail": proc.stdout[-1600:], "stderr": proc.stderr[-1000:],
            "json_path": str(json_out), "md_path": str(md_out)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case-index", type=int, default=0)
    ap.add_argument("--model", default="qwen-plus")
    ap.add_argument("--timeout", type=float, default=90.0)
    ap.add_argument("--out-dir", default=None)
    args = ap.parse_args()

    outdir = Path(args.out_dir) if args.out_dir else (
        ROOT / "reports" / ("trace_verify_" + _dt.date.today().isoformat()))
    outdir.mkdir(parents=True, exist_ok=True)

    targets = [
        {
            "name": "openai-agents", "label": "OpenAI Agents SDK",
            "worker": ROOT / "scripts" / "_trace_verify_openai_agents.py",
            "vendor": ROOT / ".agent_cross_vendor" / "openai_agents",
            "expected_format": "openai-agents",
        },
        {
            "name": "langgraph", "label": "LangGraph",
            "worker": ROOT / "scripts" / "_trace_verify_langgraph.py",
            "vendor": ROOT / ".agent_cross_vendor" / "langgraph",
            "expected_format": "langgraph",
        },
    ]

    summary: dict[str, Any] = {
        "schema": "alang-real-trace-verify/1.0",
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "case_index": args.case_index,
        "model": args.model,
        "results": {},
        "checks": [],
    }
    all_ok = True

    for t in targets:
        name = t["name"]
        raw_path = outdir / f"{name}_raw.json"
        log_path = outdir / f"{name}_run.log"
        run_info = _run_worker(name, t["worker"], t["vendor"], raw_path,
                               args.case_index, args.model, args.timeout, log_path)
        res: dict[str, Any] = {"worker": run_info, "label": t["label"]}
        if run_info["returncode"] != 0 or not raw_path.is_file():
            res["ok"] = False
            all_ok = False
            summary["results"][name] = res
            summary["checks"].append({"name": f"{name}: worker 成功", "ok": False})
            continue

        raw = json.loads(raw_path.read_text(encoding="utf-8"))
        detected = detect_format(raw)
        adapted = adapt_trace(raw, fmt="auto")
        res["detected_format"] = detected
        res["adapted_span_count"] = len(adapted)
        res["framework_version"] = raw.get("framework_version")
        res["worker_latency_ms"] = raw.get("latency_ms")
        res["final_output"] = raw.get("final_output")
        res["tool_calls"] = raw.get("tool_calls")

        auto_json = outdir / f"{name}_observe_auto.json"
        auto_md = outdir / f"{name}_observe_auto.md"
        ob = _observe_via_cli(raw_path, f"{t['label']} real trace (auto)", auto_json, auto_md, "auto")
        res["observe_auto"] = ob
        report: dict[str, Any] = {}
        if ob["returncode"] == 0 and auto_json.is_file():
            report = json.loads(auto_json.read_text(encoding="utf-8"))

        # 再显式指定格式跑一遍，确认两种入口都可用
        explicit_json = outdir / f"{name}_observe_explicit.json"
        explicit_md = outdir / f"{name}_observe_explicit.md"
        ob2 = _observe_via_cli(raw_path, f"{t['label']} real trace (explicit)",
                               explicit_json, explicit_md, t["expected_format"])
        res["observe_explicit"] = ob2
        report2: dict[str, Any] = {}
        if ob2["returncode"] == 0 and explicit_json.is_file():
            report2 = json.loads(explicit_json.read_text(encoding="utf-8"))

        tok = report.get("tokens", {})
        res["trace_count"] = report.get("trace_count")
        res["span_count"] = report.get("span_count")
        res["error_spans"] = report.get("error_spans")
        res["observability_score"] = report.get("observability_score")
        res["grade"] = report.get("grade")
        res["tokens"] = {k: tok.get(k) for k in (
            "total_tokens", "prompt_tokens", "completion_tokens", "coverage",
            "has_tokens", "total_cost", "has_cost")}

        checks = [
            (f"{name}: 真实 worker 执行成功", run_info["returncode"] == 0),
            (f"{name}: auto 识别格式 = {t['expected_format']}", detected == t["expected_format"]),
            (f"{name}: adapt_trace 得到 span", len(adapted) > 0),
            (f"{name}: 输出含 34", "34" in str(raw.get("final_output") or "")),
            (f"{name}: 实际调用 kb_search",
             any(c.get("name") == "kb_search" for c in (raw.get("tool_calls") or []))),
            (f"{name}: observe auto 成功", ob["returncode"] == 0 and bool(report)),
            (f"{name}: observe explicit 成功", ob2["returncode"] == 0 and bool(report2)),
            (f"{name}: span_count > 0", (report.get("span_count") or 0) > 0),
            (f"{name}: 解析到 tokens", (report.get("tokens", {}).get("total_tokens") or 0) > 0),
            (f"{name}: 错误 span = 0", report.get("error_spans") == 0),
            (f"{name}: explicit/auto span 数一致",
             report2.get("span_count") == report.get("span_count")),
        ]
        for cname, ok in checks:
            summary["checks"].append({"name": cname, "ok": bool(ok)})
            if not ok:
                all_ok = False
        res["ok"] = all(ok for _, ok in checks)
        summary["results"][name] = res

    summary["ok"] = all_ok
    sum_path = outdir / "summary.json"
    sum_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
    print(json.dumps({
        "ok": all_ok,
        "out_dir": str(outdir),
        "summary": str(sum_path),
        "checks": summary["checks"],
        "results": {
            k: {kk: v.get(kk) for kk in (
                "ok", "detected_format", "trace_count", "span_count", "error_spans",
                "observability_score", "grade", "tokens", "final_output")}
            for k, v in summary["results"].items()
        },
    }, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())