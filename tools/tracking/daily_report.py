#!/usr/bin/env python3
"""A-Lang 项目每日运营数据抓取 + 中文日报生成。

数据源（全部真实公开 API，无伪造）：
  - GitHub REST API：Star/Fork/Watch/Issue/仓库信息；traffic 访问与克隆（需 token，从本机 git 凭据读取，不落盘明文）。
  - PyPI pypistats API：近 1/7/30 天下载、按日下载、版本分布、Python 版本/操作系统分布。

用法：
  python tools/tracking/daily_report.py            # 抓数据 + 追加历史 + 生成今日日报
  python tools/tracking/daily_report.py --no-save  # 只抓不写历史（调试）

输出：
  reports/daily/YYYY-MM-DD.md   中文 Markdown 日报
  tools/tracking/history.json   每日指标历史序列（用于计算增量）

设计要点：
  - 单个 API 失败不影响整体（该字段记 N/A，日报如实标注），保证日报每天都能产出。
  - 增量对比「历史中最近一条非今日记录」，漏跑几天也能给出累计变化。
  - 纯标准库，零依赖。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Any

REPO_OWNER = "tian77-jq"
REPO_NAME = "A-Lang"
PYPI_PKG = "alang-dsl"
UA = "alang-daily-tracker/1.0 (+https://github.com/tian77-jq/A-Lang)"

ROOT = Path(__file__).resolve().parents[2]
HISTORY = ROOT / "tools" / "tracking" / "history.json"
REPORT_DIR = ROOT / "reports" / "daily"


def _get(url: str, token: str | None = None, timeout: int = 25) -> Any:
    headers = {"User-Agent": UA, "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _gh_token() -> str | None:
    """从本机 git 凭据管理器读取 github.com token（不打印、不落盘）。"""
    try:
        p = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            capture_output=True, text=True, timeout=30,
        )
        for line in (p.stdout or "").splitlines():
            if line.startswith("password="):
                return line.split("=", 1)[1]
    except Exception:  # noqa: BLE001
        return None
    return None


def fetch_github(token: str | None) -> dict[str, Any]:
    base = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}"
    out: dict[str, Any] = {"reachable": False}
    # 基础指标（无需 token）
    try:
        d = _get(base, token)
        out.update({
            "reachable": True,
            "stars": d.get("stargazers_count"),
            "forks": d.get("forks_count"),
            "watchers": d.get("subscribers_count"),
            "open_issues": d.get("open_issues_count"),
            "size_kb": d.get("size"),
            "created_at": d.get("created_at"),
            "pushed_at": d.get("pushed_at"),
            "default_branch": d.get("default_branch"),
            "license": (d.get("license") or {}).get("spdx_id"),
        })
    except Exception as exc:  # noqa: BLE001
        out["base_error"] = "%s: %s" % (type(exc).__name__, exc)

    if token:
        for key, ep in [("views", "traffic/views"), ("clones", "traffic/clones")]:
            try:
                d = _get(f"{base}/{ep}", token)
                out[key] = {"count": d.get("count"), "uniques": d.get("uniques")}
            except Exception as exc:  # noqa: BLE001
                out[key] = {"error": "%s: %s" % (type(exc).__name__, exc)}
        for key, ep in [("releases", "releases"), ("tags", "tags"),
                        ("contributors", "contributors")]:
            try:
                d = _get(f"{base}/{ep}", token)
                out[key + "_count"] = len(d)
                if key == "tags" and d:
                    out["latest_tag"] = d[0].get("name")
                if key == "releases" and d:
                    out["latest_release"] = d[0].get("tag_name")
            except Exception:  # noqa: BLE001
                out[key + "_count"] = None
    else:
        out["traffic_note"] = "无 git 凭据，traffic 访问/克隆数据不可得"
    return out


def fetch_pypi() -> dict[str, Any]:
    base = "https://pypistats.org/api/packages/" + PYPI_PKG
    out: dict[str, Any] = {"reachable": False}
    try:
        recent = _get(base + "/recent")
        out["recent"] = recent.get("data", {})
        out["reachable"] = True
    except Exception as exc:  # noqa: BLE001
        out["recent_error"] = "%s: %s" % (type(exc).__name__, exc)

    for key, ep in [("overall", "overall"), ("versions", "versions"),
                    ("python_major", "python_major"), ("systems", "systems")]:
        try:
            out[key] = _get(base + "/" + ep).get("data")
        except Exception as exc:  # noqa: BLE001
            out[key + "_error"] = "%s: %s" % (type(exc).__name__, exc)
    return out


def load_history() -> list[dict[str, Any]]:
    if not HISTORY.exists():
        return []
    try:
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def prev_record(history: list[dict[str, Any]], today: str) -> dict[str, Any] | None:
    for rec in reversed(history):
        if rec.get("date") != today:
            return rec
    return None


def delta(now: Any, prev: Any) -> str:
    if not isinstance(now, (int, float)) or not isinstance(prev, (int, float)):
        return "-"
    d = now - prev
    return "+%d" % d if d > 0 else str(d)


def _fmt_v(v: Any) -> str:
    if v is None:
        return "N/A"
    if isinstance(v, dict) and "error" in v:
        return "N/A"
    return str(v)


def render(rec: dict[str, Any], prev: dict[str, Any] | None) -> str:
    g = rec.get("github", {})
    p = rec.get("pypi", {})
    pg = (prev or {}).get("github", {})
    pp = (prev or {}).get("pypi", {})
    today = rec["date"]

    lines: list[str] = []
    lines.append(f"# A-Lang 项目运营日报 · {today}")
    lines.append("")
    lines.append(f"> 生成时间：{rec.get('captured_at', '-')}　｜　"
                 f"GitHub：`{REPO_OWNER}/{REPO_NAME}`　｜　PyPI：`{PYPI_PKG}`")
    lines.append("")

    # 概览
    lines.append("## 一、今日概览")
    lines.append("")
    lines.append("| 指标 | 今日 | 较上次 |")
    lines.append("|---|---:|---:|")
    recent = p.get("recent", {})
    lines.append("| GitHub Star | %s | %s |" % (_fmt_v(g.get("stars")), delta(g.get("stars"), pg.get("stars"))))
    lines.append("| GitHub Fork | %s | %s |" % (_fmt_v(g.get("forks")), delta(g.get("forks"), pg.get("forks"))))
    lines.append("| GitHub Watch | %s | %s |" % (_fmt_v(g.get("watchers")), delta(g.get("watchers"), pg.get("watchers"))))
    lines.append("| Open Issues | %s | %s |" % (_fmt_v(g.get("open_issues")), delta(g.get("open_issues"), pg.get("open_issues"))))
    lines.append("| PyPI 近1天下载 | %s | %s |" % (
        _fmt_v(recent.get("last_day")), delta(recent.get("last_day"), (pp.get("recent") or {}).get("last_day"))))
    lines.append("| PyPI 近7天下载 | %s | %s |" % (
        _fmt_v(recent.get("last_week")), delta(recent.get("last_week"), (pp.get("recent") or {}).get("last_week"))))
    lines.append("| PyPI 近30天下载 | %s | %s |" % (
        _fmt_v(recent.get("last_month")), delta(recent.get("last_month"), (pp.get("recent") or {}).get("last_month"))))
    if prev:
        lines.append("")
        lines.append(f"> 对比基准：{prev.get('date')}（历史中最近一条非今日记录）")
    else:
        lines.append("")
        lines.append("> 首次记录，暂无对比基准。")
    lines.append("")

    # GitHub 详情
    lines.append("## 二、GitHub 详情")
    lines.append("")
    lines.append("| 项目 | 数值 |")
    lines.append("|---|---|")
    lines.append("| 仓库可见性/默认分支 | %s |" % _fmt_v(g.get("default_branch")))
    lines.append("| 仓库大小 | %s KB |" % _fmt_v(g.get("size_kb")))
    lines.append("| 创建日期 | %s |" % (g.get("created_at") or "-")[:10])
    lines.append("| 最近推送 | %s |" % (g.get("pushed_at") or "-")[:10])
    lines.append("| License | %s |" % _fmt_v(g.get("license")))
    lines.append("| Tags / Releases / 贡献者 | %s / %s / %s |" % (
        _fmt_v(g.get("tags_count")), _fmt_v(g.get("releases_count")), _fmt_v(g.get("contributors_count"))))
    lines.append("| 最新 Tag | %s |" % _fmt_v(g.get("latest_tag")))
    views = g.get("views", {})
    clones = g.get("clones", {})
    lines.append("| 近14天访问量 | %s 次（%s 独立） |" % (
        _fmt_v(views.get("count")), _fmt_v(views.get("uniques"))) if isinstance(views, dict) and "error" not in views
        else "| 近14天访问量 | N/A |")
    lines.append("| 近14天克隆量 | %s 次（%s 独立） |" % (
        _fmt_v(clones.get("count")), _fmt_v(clones.get("uniques"))) if isinstance(clones, dict) and "error" not in clones
        else "| 近14天克隆量 | N/A |")
    if g.get("base_error"):
        lines.append("")
        lines.append("> ⚠️ GitHub 基础指标获取失败：%s" % g["base_error"])
    if g.get("traffic_note"):
        lines.append("")
        lines.append("> 说明：%s" % g["traffic_note"])
    lines.append("")

    # PyPI 详情
    lines.append("## 三、PyPI 下载详情")
    lines.append("")
    lines.append("- 近 1 天 / 7 天 / 30 天：**%s / %s / %s**" % (
        _fmt_v(recent.get("last_day")), _fmt_v(recent.get("last_week")), _fmt_v(recent.get("last_month"))))
    overall = p.get("overall") or []
    if isinstance(overall, list) and overall:
        by_day = {}
        for row in overall:
            d = row.get("date")
            by_day.setdefault(d, {})[row.get("category")] = row.get("downloads")
        lines.append("")
        lines.append("| 日期 | 含镜像下载 | 不含镜像下载 |")
        lines.append("|---|---:|---:|")
        for d in sorted(by_day, reverse=True)[:7]:
            lines.append("| %s | %s | %s |" % (
                d, _fmt_v(by_day[d].get("with_mirrors")), _fmt_v(by_day[d].get("without_mirrors"))))
    versions = p.get("versions") or []
    if isinstance(versions, list) and versions:
        lines.append("")
        lines.append("**版本下载分布（近30天）**：")
        lines.append("")
        for row in versions[:12]:
            lines.append("- `%s`：%s" % (row.get("category"), _fmt_v(row.get("downloads"))))
    pym = p.get("python_major") or []
    if isinstance(pym, list) and pym:
        lines.append("")
        lines.append("**Python 版本分布**：" + "、".join(
            "%s=%s" % (r.get("category"), r.get("downloads")) for r in pym[:8]))
    systems = p.get("systems") or []
    if isinstance(systems, list) and systems:
        lines.append("")
        lines.append("**操作系统分布**：" + "、".join(
            "%s=%s" % (r.get("category"), r.get("downloads")) for r in systems[:6]))
    if p.get("recent_error"):
        lines.append("")
        lines.append("> ⚠️ PyPI 下载数据获取失败：%s" % p["recent_error"])
    lines.append("")

    # 小结
    lines.append("## 四、一句话小结")
    lines.append("")
    star = g.get("stars")
    ld = recent.get("last_day")
    if isinstance(star, int) and isinstance(ld, int):
        lines.append(
            "项目累计 **%d Star / %d Fork / %d Watch**，近 1 天 PyPI 下载 **%d** 次、"
            "近 30 天 **%d** 次；仓库最近推送于 %s。" % (
                star, g.get("forks", 0), g.get("watchers", 0), ld,
                recent.get("last_month", 0), (g.get("pushed_at") or "-")[:10]))
    else:
        lines.append("部分数据源不可用，已在上文如实标注 N/A；详见概览表。")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("_数据来源：GitHub REST API、PyPI pypistats API。所有数字取自实时公开接口，未做估算。_")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-save", action="store_true", help="只抓数据，不写历史、不落报告")
    args = ap.parse_args(argv)

    today = date.today().isoformat()
    token = _gh_token()
    rec = {
        "date": today,
        "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "github": fetch_github(token),
        "pypi": fetch_pypi(),
    }

    history = load_history()
    prev = prev_record(history, today)

    if args.no_save:
        print(render(rec, prev))
        return 0

    # 同日重跑：替换当天记录，避免历史重复
    history = [h for h in history if h.get("date") != today]
    history.append(rec)
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    HISTORY.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORT_DIR / (today + ".md")
    report_path.write_text(render(rec, prev), encoding="utf-8")

    print("REPORT=" + str(report_path))
    print("HISTORY=" + str(HISTORY))
    print("DATE=" + today)
    return 0


if __name__ == "__main__":
    sys.exit(main())
