#!/usr/bin/env python3
"""跨框架真实 Agent 横向实测编排器。

对象：三个真实 GitHub 开源 Agent 框架（均从 PyPI 官方包隔离安装）
  - openai/openai-agents-python（openai-agents==0.29.0）
  - langchain-ai/langgraph（langgraph==1.3.5 + langchain-openai==1.8.11）
  - agno-agi/agno（agno==3.3.5）
条件：同一套 13 道工具题、同一个模型 qwen-plus、temperature=0、同一工具实现、
同一 max_steps=8、同一计价口径。原始 attempts 由各 worker 真实运行产生；
本脚本只负责调度、用 A-Lang 断言引擎统一判分、输出可核对报告。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.lineage import _mcnemar_exact, _score_attempt, lineage_audit, lineage_markdown  # noqa: E402
from scripts.agent_cross_common import parse_json_object  # noqa: E402

FRAMEWORKS: list[dict[str, Any]] = [
    {
        "key": "openai-agents",
        "label": "OpenAI Agents SDK",
        "worker": "scripts/_cross_openai_agents_worker.py",
        "vendors": [".agent_cross_vendor/openai_agents"],
        "attempts": "attempts_openai_agents.json",
        "log": "run_openai_agents.log",
    },
    {
        "key": "langgraph",
        "label": "LangGraph",
        "worker": "scripts/_cross_langgraph_worker.py",
        "vendors": [".agent_cross_vendor/langgraph"],
        "attempts": "attempts_langgraph.json",
        "log": "run_langgraph.log",
    },
    {
        "key": "agno",
        "label": "Agno",
        "worker": "scripts/_cross_agno_worker.py",
        "vendors": [".agent_cross_vendor/agno", ".agent_cross_vendor/openai_agents"],
        "attempts": "attempts_agno.json",
        "log": "run_agno.log",
    },
]


def _run_worker(fw: dict[str, Any], args: argparse.Namespace, out: Path) -> None:
    env = dict(os.environ)
    parts = [str(ROOT / v) for v in fw["vendors"]] + [str(ROOT)]
    if env.get("PYTHONPATH"):
        parts.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(parts)
    cmd = [
        sys.executable, "-X", "utf8", str(ROOT / fw["worker"]),
        "--suite", str(Path(args.suite).resolve()),
        "--out", str(out / fw["attempts"]),
        "--repeat", str(args.repeat),
        "--max-steps", str(args.max_steps),
        "--model", args.model,
        "--max-tokens", str(args.max_tokens),
    ]
    log_path = out / fw["log"]
    print("RUN %s -> %s" % (fw["label"], log_path), flush=True)
    with log_path.open("w", encoding="utf-8", newline="\n") as fh:
        proc = subprocess.run(cmd, env=env, stdout=fh, stderr=subprocess.STDOUT)
    if proc.returncode != 0:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-1600:]
        raise RuntimeError("%s worker 失败（退出码 %d）\n%s" % (fw["label"], proc.returncode, tail))


def _observations(rows: list[dict[str, Any]], pairwise: list[dict[str, Any]]) -> list[str]:
    notes: list[str] = []
    best_rate = max(r["pass_rate"] for r in rows)
    top = [r["label"] for r in rows if r["pass_rate"] == best_rate]
    notes.append("通过率最高（按 39 次 attempts）：%s（%.1f%%）；样本仅 13 题 × 3 次，先用区间和配对检验看差异是否可信。"
                 % ("、".join(top), best_rate * 100))
    best_all = max(r["pass_all_rate"] for r in rows)
    top_all = [r["label"] for r in rows if r["pass_all_rate"] == best_all]
    notes.append("三次全过率最高（13 题中三次都过）：%s（%.1f%%）；它和单次通过率不一定同一家，说明「偶尔对」和「稳定对」要分开看。"
                 % ("、".join(top_all), best_all * 100))
    costs = [r for r in rows if r.get("cost_per_success_cny") is not None]
    if costs:
        cheapest = min(costs, key=lambda r: r["cost_per_success_cny"])
        notes.append("单次成功成本最低：%s（%.6f 元）；不等于质量最高，只说明这套题上更省。"
                     % (cheapest["label"], cheapest["cost_per_success_cny"]))
    fastest = min(rows, key=lambda r: r["mean_latency_ms"])
    notes.append("平均延迟最低：%s（%.0f ms）；网络抖动与框架调度都会影响该值。"
                 % (fastest["label"], fastest["mean_latency_ms"]))
    sig = [p for p in pairwise if p["p_value"] < 0.05]
    if not sig:
        notes.append("所有框架两两配对 McNemar 检验 p 值均 ≥ 0.05：在这套小样本上，没有哪一家的通过率差异达到统计显著。")
    else:
        notes.append("达到 p<0.05 的两两差异：%s。" % "；".join(
            "%s vs %s (p=%.4f)" % (p["a"], p["b"], p["p_value"]) for p in sig))
    bad_errors = [r for r in rows if r["errors"] > 0]
    if bad_errors:
        notes.append("出现运行错误的框架：%s。" % "、".join("%s（%d 次）" % (r["label"], r["errors"]) for r in bad_errors))
    else:
        notes.append("三个框架在本轮 117 次运行中均为 0 运行错误；但「跑完」不等于「答对」，仍要看断言。")
    loops = [r for r in rows if r["repeated_tool_call_attempts"] > 0]
    if loops:
        notes.append("检测到同参重复调用 ≥3 次的工具打转：%s。" % "、".join(
            "%s（%d 次尝试）" % (r["label"], r["repeated_tool_call_attempts"]) for r in loops))
    else:
        notes.append("未检测到同一工具同参数连续重复 ≥3 次的打转现象。")
    return notes


def build_markdown(rep: dict[str, Any], data: dict[str, dict[str, Any]], suite: dict[str, Any],
                   scored: dict[str, list[dict[str, Any]]], pairwise: list[dict[str, Any]]) -> str:
    rows = rep["versions"]
    case_ids = [str(c["id"]) for c in suite["cases"]]
    tags_by_case = {str(c["id"]): list(c.get("tags") or []) for c in suite["cases"]}
    lines: list[str] = []
    lines.append("# 跨框架真实 Agent 实测（2026-12-22）")
    lines.append("")
    lines.append("> 同一套 13 道工具题 × 每个框架 3 次 = 每个框架 39 次；同一模型 `%s`；"
                 "temperature=0；同一套 11 个工具；同一 max_steps=8；统一用 A-Lang 断言引擎判分。" % rep.get("model"))
    lines.append("> 费用按 qwen-plus 中国内地标准价估算：输入 0.8 元/百万 token，输出 2.0 元/百万 token。")
    lines.append("")
    lines.append("## 一句话结论")
    lines.append("")
    lines.extend("- " + n for n in _observations(rows, pairwise))
    lines.append("")
    lines.append("## 总览")
    lines.append("")
    lines.append("| 框架 | 版本 | 通过率（95% 区间） | 全题通过率 | 单次成功成本(元) | 平均 token | 平均延迟(ms) | P95 延迟(ms) | 平均工具调用 | 平均 API 调用 | 运行错误 |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        ci = r.get("pass_rate_ci") or {}
        ci_s = "%.1f%%（%.1f–%.1f%%）" % (r["pass_rate"] * 100, ci.get("low", 0) * 100, ci.get("high", 0) * 100)
        cps = "%.6f" % r["cost_per_success_cny"] if r.get("cost_per_success_cny") is not None else "—"
        ver = str(data[r["label"]].get("framework_version") or "?")
        lines.append("| %s | %s | %s | %.1f%% | %s | %.0f | %.0f | %.0f | %.2f | %.2f | %d |" % (
            r["label"], ver, ci_s, r["pass_all_rate"] * 100, cps,
            r["avg_tokens_per_attempt"], r["mean_latency_ms"], r["p95_latency_ms"],
            r["avg_tool_calls"], r["avg_api_calls"], r["errors"]))
    lines.append("")
    lines.append("## 逐题通过情况（通过次数 / 3）")
    lines.append("")
    header = "| 题目 | " + " | ".join(r["label"] for r in rows) + " | 题型标签 |"
    lines.append(header)
    lines.append("|---|" + "|".join(["---:"] * len(rows)) + "|---|")
    for cid in case_ids:
        cells = []
        for r in rows:
            hits = [s for s in scored[r["label"]] if s["case_id"] == cid]
            cells.append("%d/%d" % (sum(1 for h in hits if h["passed"]), len(hits)))
        lines.append("| %s | %s | %s |" % (cid, " | ".join(cells), ", ".join(tags_by_case[cid])))
    lines.append("")
    lines.append("## 两两配对检验（同一题同一次重复）")
    lines.append("")
    lines.append("| A | B | A 过 B 不过 | A 不过 B 过 | McNemar 精确 p |")
    lines.append("|---|---|---:|---:|---:|")
    for p in pairwise:
        lines.append("| %s | %s | %d | %d | %.4f |" % (p["a"], p["b"], p["a_only"], p["b_only"], p["p_value"]))
    lines.append("")
    lines.append("## 按题型看通过率")
    lines.append("")
    all_tags = sorted({t for tags in tags_by_case.values() for t in tags})
    lines.append("| 标签 | " + " | ".join(r["label"] for r in rows) + " |")
    lines.append("|---|" + "|".join(["---:"] * len(rows)) + "|")
    for tag in all_tags:
        cells = []
        for r in rows:
            hits = [s for s in scored[r["label"]] if tag in tags_by_case.get(s["case_id"], [])]
            cells.append("%d/%d" % (sum(1 for h in hits if h["passed"]), len(hits)))
        lines.append("| %s | %s |" % (tag, " | ".join(cells)))
    lines.append("")
    lines.append("## 失败明细（可核对）")
    lines.append("")
    fail_any = False
    for r in rows:
        for s in scored[r["label"]]:
            if not s["passed"]:
                fail_any = True
                tools_txt = " → ".join(
                    "%s(%s)" % (t.get("name", "?"), json.dumps(t.get("arguments") or {}, ensure_ascii=False))
                    for t in s.get("tool_calls") or []
                )
                lines.append("- **%s** · `%s` · 第 %d 次 · 未过检查：%s · 回答：%s%s" % (
                    r["label"], s["case_id"], s["repeat"],
                    ", ".join(s["failed_checks"]) or "—",
                    (s["text"] or s["error"] or "").replace("\n", " ")[:180] or "（空）",
                    (" · 工具：`%s`" % tools_txt) if tools_txt else ""))
    if not fail_any:
        lines.append("- 本轮无失败 attempts。")
    lines.append("")
    lines.append("## 三个框架各自的接入摩擦（实测记录）")
    lines.append("")
    lines.append("- **OpenAI Agents SDK 0.29.0**：通过 `OpenAIChatCompletionsModel` + `AsyncOpenAI(base_url=...)` 接 DashScope；"
                 "需关闭 tracing（`RunConfig(tracing_disabled=True)`）。参数错误会作为工具输出回传，但模型不保证自行续查"
                 "（L13 第 3 次未继续补查）。")
    lines.append("- **LangGraph 1.3.5**：用 `StateGraph + ToolNode + tools_condition` 手工搭 ReAct 图；"
                 "`create_react_agent` 在 1.x 已弃用。Token 从回调的 `usage_metadata` 读取；`recursion_limit` 要按 2×步数设置。")
    lines.append("- **Agno 3.3.5**：默认把 system 指令映射成 OpenAI `developer` 角色，DashScope 会直接 400；"
                 "需显式传 `role_map` 把 `developer` 映射回 `system`。`OpenAIChat` 需额外安装 `openai` 包。")
    lines.append("")
    lines.append("## 边界（必须一起读）")
    lines.append("")
    lines.append("- 仅 13 道自建工具题、1 个模型 `qwen-plus`、1 个兼容端点、每框架 3 次；不能外推为「某框架全面更强」。")
    lines.append("- 三个框架都运行在单 Agent + 本地工具路径上；未启用 handoff、多 Agent 协作、持久记忆、云服务。")
    lines.append("- 成本为 token 估算，不含缓存折扣、免费额度、平台阶梯价；延迟包含本次网络与端点波动。")
    lines.append("- 选型建议：先看你的业务是否需要多 Agent/持久化/可观测性，再用自己的题集复跑；不要只看总分。")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="跨框架真实 Agent 实测")
    ap.add_argument("--suite", default=str(ROOT / "data" / "lineage_smolagents_suite.json"))
    ap.add_argument("--out-dir", default=str(ROOT / "reports" / "crossframework_agents_2026-12-22"))
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--max-steps", type=int, default=8)
    ap.add_argument("--max-tokens", type=int, default=1000)
    ap.add_argument("--model", default="qwen-plus")
    ap.add_argument("--skip-run", action="store_true")
    args = ap.parse_args()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    suite_path = Path(args.suite).resolve()
    suite = json.loads(suite_path.read_text(encoding="utf-8-sig"))
    if not args.skip_run:
        for fw in FRAMEWORKS:
            _run_worker(fw, args, out)

    data: dict[str, dict[str, Any]] = {}
    versions: list[dict[str, Any]] = []
    for fw in FRAMEWORKS:
        p = out / fw["attempts"]
        if not p.is_file():
            raise SystemExit("缺少 attempts：%s" % p)
        raw = json.loads(p.read_text(encoding="utf-8"))
        changed = False
        for a in raw.get("attempts") or []:
            if not isinstance(a.get("raw"), dict):
                a["raw"] = parse_json_object(str(a.get("text") or ""))
                changed = True
        if changed:
            p.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        label = "%s %s" % (fw["label"], raw.get("framework_version", "?"))
        data[label] = raw
        versions.append({
            "label": label,
            "date": "",
            "commit": "",
            "notes": "%s；%s" % (raw.get("github", ""), raw.get("price_note", "")),
            "attempts_file": fw["attempts"],
        })

    try:
        suite_rel = suite_path.relative_to(out.resolve())
    except ValueError:
        suite_rel = suite_path
    manifest = {
        "schema": "alang-lineage/1.0",
        "agent": "cross-framework-agents-2026-12-22",
        "source": "GitHub: openai/openai-agents-python, langchain-ai/langgraph, agno-agi/agno",
        "model": args.model,
        "currency": "CNY",
        "suite_file": str(suite_rel).replace("\\", "/"),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "versions": versions,
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    rep = lineage_audit(manifest, manifest_path=out / "manifest.json")
    (out / "lineage.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "lineage.md").write_text(lineage_markdown(rep) + "\n", encoding="utf-8", newline="\n")

    expects = {str(c["id"]): dict(c.get("expect") or {}) for c in suite["cases"]}
    scored: dict[str, list[dict[str, Any]]] = {}
    for label, raw in data.items():
        rows = []
        for a in raw.get("attempts") or []:
            j = _score_attempt(a, expects)
            rows.append({
                "case_id": str(a.get("case_id") or ""),
                "repeat": int(a.get("repeat") or 1),
                "passed": bool(j.get("passed")),
                "failed_checks": list(j.get("failed_checks") or []),
                "text": str(a.get("text") or ""),
                "error": str(a.get("error") or ""),
                "tool_calls": list(a.get("tool_calls") or []),
            })
        scored[label] = rows

    labels = [v["label"] for v in versions]
    pairwise: list[dict[str, Any]] = []
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            a, b = labels[i], labels[j]
            am = {(s["case_id"], s["repeat"]): s["passed"] for s in scored[a]}
            bm = {(s["case_id"], s["repeat"]): s["passed"] for s in scored[b]}
            keys = sorted(set(am) & set(bm))
            a_only = sum(1 for k in keys if am[k] and not bm[k])
            b_only = sum(1 for k in keys if not am[k] and bm[k])
            pairwise.append({"a": a, "b": b, "a_only": a_only, "b_only": b_only,
                             "p_value": round(_mcnemar_exact(a_only, b_only), 6)})

    pairwise_md = [ln for ln in build_markdown(rep, data, suite, scored, pairwise).splitlines()]
    cross_json = {
        "schema": "alang-cross-framework-report/1.0",
        "generated_at": manifest["generated_at"],
        "suite": os.path.relpath(suite_path, ROOT).replace("\\", "/"),
        "model": args.model,
        "repeat": args.repeat,
        "max_steps": args.max_steps,
        "frameworks": [
            {"label": v["label"], "github": data[v["label"]].get("github"),
             "version": data[v["label"]].get("framework_version"),
             "summary": next(r for r in rep["versions"] if r["label"] == v["label"]),
             "cases": []}
            for v in versions
        ],
        "pairwise": pairwise,
    }
    for f in cross_json["frameworks"]:
        f["cases"] = scored[f["label"]]
    (out / "crossframework.json").write_text(
        json.dumps(cross_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "crossframework.md").write_text("\n".join(pairwise_md) + "\n", encoding="utf-8", newline="\n")

    print("\n".join(_observations(rep["versions"], pairwise)))
    print("\n报告：%s" % (out / "crossframework.md"))
    for r in rep["versions"]:
        print("%-28s pass=%.1f%% all=%.1f%% cps=%s lat=%.0fms tools=%.2f calls=%.2f err=%d" % (
            r["label"], r["pass_rate"] * 100, r["pass_all_rate"] * 100,
            r.get("cost_per_success_cny"), r["mean_latency_ms"], r["avg_tool_calls"],
            r["avg_api_calls"], r["errors"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())