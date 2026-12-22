"""A-Lang 测试总台账：校验 JSON 数据库并生成人读 Markdown。

    python alang-agent-zoo/test_records.py --verify
    python alang-agent-zoo/test_records.py --write-md
    python alang-agent-zoo/test_records.py --summary

数据源唯一：`alang-agent-zoo/data/test_records.json`。
每次新增测试记录时：
1. 先确认证据文件已落盘（报告/JSON/测试脚本）；
2. 往 `records` 里追加一条，evidence 写仓库相对路径；
3. 跑 `--write-md` 生成 `TEST-RECORDS.md`，再跑 `--verify` 确认无断链。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ZOO_ROOT = Path(__file__).resolve().parent
REPO_ROOT = ZOO_ROOT.parent
DB_PATH = ZOO_ROOT / "data" / "test_records.json"
MD_PATH = ZOO_ROOT / "TEST-RECORDS.md"
SCHEMA = "alang-test-records/1.0"
ALLOWED_STATUS = ("passed", "failed", "needs_work", "info", "expected_fail")
REQUIRED = ("id", "date", "category", "title", "subject", "status", "command",
            "metrics", "conclusion", "limits", "evidence")


def load_db(path: Path = DB_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def compute_summary(db: dict[str, Any]) -> dict[str, Any]:
    rows = db.get("records") or []
    return {
        "total": len(rows),
        "by_status": dict(Counter(str(r.get("status")) for r in rows)),
        "by_category": dict(Counter(str(r.get("category")) for r in rows)),
    }


def verify(db: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if db.get("schema") != SCHEMA:
        errors.append("schema 必须是 %s" % SCHEMA)
    rows = db.get("records")
    if not isinstance(rows, list) or not rows:
        return errors + ["records 必须是非空列表"]
    seen: set[str] = set()
    for i, row in enumerate(rows, 1):
        label = row.get("id") or "#%d" % i
        for key in REQUIRED:
            if key not in row or row[key] in (None, "", [], {}):
                errors.append("%s 缺少字段 %s" % (label, key))
        if row.get("id") in seen:
            errors.append("重复 id：%s" % row.get("id"))
        seen.add(str(row.get("id")))
        if row.get("status") not in ALLOWED_STATUS:
            errors.append("%s status 非法：%r" % (label, row.get("status")))
        date = str(row.get("date") or "")
        if len(date) != 10 or date.count("-") != 2:
            errors.append("%s date 应为 YYYY-MM-DD：%r" % (label, date))
        metrics = row.get("metrics")
        if not isinstance(metrics, dict) or not metrics:
            errors.append("%s metrics 必须是非空对象" % label)
        evidence = row.get("evidence") or []
        if not isinstance(evidence, list) or not evidence:
            errors.append("%s evidence 必须是非空列表" % label)
            continue
        for rel in evidence:
            p = (REPO_ROOT / str(rel)).resolve()
            try:
                p.relative_to(REPO_ROOT.resolve())
            except ValueError:
                errors.append("%s evidence 越出仓库：%s" % (label, rel))
                continue
            if not p.exists():
                errors.append("%s evidence 不存在：%s" % (label, rel))
    return errors


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _fmt_metric(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return ("%.6f" % value).rstrip("0").rstrip(".")
    return str(value)


def render_md(db: dict[str, Any]) -> str:
    rows = db.get("records") or []
    summary = compute_summary(db)
    by_status = summary["by_status"]
    by_cat = summary["by_category"]
    lines = [
        "# A-Lang 测试与评测总台账",
        "",
        "> 数据源：`alang-agent-zoo/data/test_records.json`（schema `%s`）；本文件由 `test_records.py --write-md` 生成，不要手改。" % db.get("schema"),
        "> 规则：%s" % db.get("note", ""),
        "> 最后更新：%s" % db.get("updated", ""),
        "",
        "## 一、总览",
        "",
        "- 共 **%d** 条测试记录：通过 **%d**、需改进 **%d**、信息/基准 **%d**、预期失败 **%d**、失败 **%d**。" % (
            summary["total"], by_status.get("passed", 0), by_status.get("needs_work", 0),
            by_status.get("info", 0), by_status.get("expected_fail", 0), by_status.get("failed", 0)),
        "",
        "| 类别 | 条数 |",
        "|---|---:|",
    ]
    for cat, n in sorted(by_cat.items()):
        lines.append("| %s | %d |" % (cat, n))
    lines += [
        "",
        "## 二、索引（按日期）",
        "",
        "| 日期 | ID | 类别 | 测试 | 状态 | 核心结果 |",
        "|---|---|---|---|---|---|",
    ]
    for r in sorted(rows, key=lambda x: (str(x.get("date")), str(x.get("id")))):
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            _cell(r.get("date")), _cell(r.get("id")), _cell(r.get("category")),
            _cell(r.get("title")), _cell(r.get("status")), _cell(r.get("conclusion"))))
    lines += ["", "## 三、逐条记录（含证据路径与边界）", ""]
    for r in sorted(rows, key=lambda x: (str(x.get("date")), str(x.get("id")))):
        lines += [
            "### %s · %s" % (r.get("id"), r.get("title")),
            "",
            "- **日期**：%s　**类别**：`%s`　**状态**：`%s`" % (r.get("date"), r.get("category"), r.get("status")),
            "- **被测对象**：%s" % r.get("subject"),
            "- **复跑命令**：`%s`" % r.get("command"),
            "- **结论**：%s" % r.get("conclusion"),
            "- **边界**：%s" % r.get("limits"),
            "",
            "| 指标 | 值 |",
            "|---|---|",
        ]
        for k, v in (r.get("metrics") or {}).items():
            lines.append("| `%s` | %s |" % (k, _cell(_fmt_metric(v))))
        lines += ["", "**证据文件**：", ""]
        for e in r.get("evidence") or []:
            lines.append("- `%s`" % e)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="A-Lang 测试总台账校验/渲染")
    ap.add_argument("--verify", action="store_true", help="校验字段、唯一 id、证据路径存在")
    ap.add_argument("--write-md", action="store_true", help="同步 summary 并生成 TEST-RECORDS.md")
    ap.add_argument("--summary", action="store_true", help="打印统计摘要")
    args = ap.parse_args(argv)

    db = load_db()
    errors = verify(db)
    if args.summary or not (args.verify or args.write_md):
        print(json.dumps(compute_summary(db), ensure_ascii=False, indent=2))
    if args.write_md:
        db["summary"] = compute_summary(db)
        DB_PATH.write_text(json.dumps(db, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        MD_PATH.write_text(render_md(db), encoding="utf-8")
        print("已写入 %s 与 %s" % (DB_PATH, MD_PATH))
    if errors:
        print("台账校验失败，共 %d 处：" % len(errors), file=sys.stderr)
        for e in errors:
            print("  - " + e, file=sys.stderr)
        return 1
    if args.verify:
        print("台账校验通过：%d 条记录，证据全部存在。" % len(db.get("records") or []))
    return 0


if __name__ == "__main__":
    sys.exit(main())