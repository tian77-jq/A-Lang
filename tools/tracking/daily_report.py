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
        for key, ep in [("referrers", "traffic/popular/referrers"),
                        ("paths", "traffic/popular/paths")]:
            try:
                d = _get(f"{base}/{ep}", token)
                out[key] = [{
                    "label": x.get("referrer") or x.get("path") or "",
                    "title": x.get("title") or "",
                    "count": x.get("count"),
                    "uniques": x.get("uniques"),
                } for x in d[:10]]
            except Exception as exc:  # noqa: BLE001
                out[key] = {"error": "%s: %s" % (type(exc).__name__, exc)}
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
    try:
        meta = _get("https://pypi.org/pypi/" + PYPI_PKG + "/json")
        out["latest_version"] = (meta.get("info") or {}).get("version")
    except Exception as exc:  # noqa: BLE001
        out["latest_version_error"] = "%s: %s" % (type(exc).__name__, exc)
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


def _row(label: str, now: Any, prev: Any) -> str:
    """概览表一行：今日值 + 较上次变化。"""
    return "| %s | %s | %s |" % (label, _fmt_v(now), delta(now, prev))


def _traffic_row(label: str, data: Any) -> str:
    """流量类指标（views / clones）：结构异常或带 error 时如实写 N/A。"""
    if isinstance(data, dict) and "error" not in data:
        return "| %s | %s 次（%s 独立） |" % (
            label, _fmt_v(data.get("count")), _fmt_v(data.get("uniques")))
    return "| %s | N/A |" % label


def _section_overview(rec: dict[str, Any], prev: dict[str, Any] | None) -> list[str]:
    g = rec.get("github", {})
    p = rec.get("pypi", {})
    pg = (prev or {}).get("github", {})
    pp = (prev or {}).get("pypi", {})
    recent = p.get("recent", {})
    prev_recent = pp.get("recent") or {}
    L = ["## 一、今日概览", "", "| 指标 | 今日 | 较上次 |", "|---|---:|---:|"]
    L.append(_row("GitHub Star", g.get("stars"), pg.get("stars")))
    L.append(_row("GitHub Fork", g.get("forks"), pg.get("forks")))
    L.append(_row("GitHub Watch", g.get("watchers"), pg.get("watchers")))
    L.append(_row("Open Issues", g.get("open_issues"), pg.get("open_issues")))
    for label, key in (("近1天", "last_day"), ("近7天", "last_week"), ("近30天", "last_month")):
        L.append(_row("PyPI %s下载" % label, recent.get(key), prev_recent.get(key)))
    L.append("")
    if prev:
        L.append("> 对比基准：%s（历史中最近一条非今日记录）" % prev.get("date"))
    else:
        L.append("> 首次记录，暂无对比基准。")
    L.append("")
    return L


def _section_github(g: dict[str, Any]) -> list[str]:
    L = ["## 二、GitHub 详情", "", "| 项目 | 数值 |", "|---|---|"]
    L.append("| 仓库可见性/默认分支 | %s |" % _fmt_v(g.get("default_branch")))
    L.append("| 仓库大小 | %s KB |" % _fmt_v(g.get("size_kb")))
    L.append("| 创建日期 | %s |" % (g.get("created_at") or "-")[:10])
    L.append("| 最近推送 | %s |" % (g.get("pushed_at") or "-")[:10])
    L.append("| License | %s |" % _fmt_v(g.get("license")))
    L.append("| Tags / Releases / 贡献者 | %s / %s / %s |" % (
        _fmt_v(g.get("tags_count")), _fmt_v(g.get("releases_count")),
        _fmt_v(g.get("contributors_count"))))
    L.append("| 最新 Tag | %s |" % _fmt_v(g.get("latest_tag")))
    L.append(_traffic_row("近14天访问量", g.get("views", {})))
    L.append(_traffic_row("近14天克隆量", g.get("clones", {})))
    refs = g.get("referrers")
    if isinstance(refs, list):
        if refs:
            L += ["", "**近14天外部引荐来源**：", "",
                  "| 来源 | 访问 | 独立 |", "|---|---:|---:|"]
            for x in refs:
                L.append("| %s | %s | %s |" % (
                    _fmt_v(x.get("label")), _fmt_v(x.get("count")),
                    _fmt_v(x.get("uniques"))))
        else:
            L += ["", "**近14天外部引荐来源**：无记录（GitHub 仅保留近 14 天且样本过小时可能为空）"]
    paths = g.get("paths")
    if isinstance(paths, list) and paths:
        L += ["", "**近14天热门路径**：", ""]
        for x in paths[:5]:
            L.append("- `%s`：%s 次（%s 独立）" % (
                x.get("label"), _fmt_v(x.get("count")), _fmt_v(x.get("uniques"))))
    for key, note in (("base_error", "> ⚠️ GitHub 基础指标获取失败：%s"),
                      ("traffic_note", "> 说明：%s")):
        if g.get(key):
            L += ["", note % g[key]]
    L.append("")
    return L


def _section_pypi(p: dict[str, Any]) -> list[str]:
    recent = p.get("recent", {})
    L = ["## 三、PyPI 下载详情", "",
         "- 近 1 天 / 7 天 / 30 天：**%s / %s / %s**" % (
             _fmt_v(recent.get("last_day")), _fmt_v(recent.get("last_week")),
             _fmt_v(recent.get("last_month"))),
         "- PyPI 最新版本：**%s**" % _fmt_v(p.get("latest_version"))]
    overall = p.get("overall") or []
    if isinstance(overall, list) and overall:
        by_day: dict[Any, dict[Any, Any]] = {}
        for row in overall:
            by_day.setdefault(row.get("date"), {})[row.get("category")] = row.get("downloads")
        L += ["", "| 日期 | 含镜像下载 | 不含镜像下载 |", "|---|---:|---:|"]
        for d in sorted(by_day, reverse=True)[:7]:
            L.append("| %s | %s | %s |" % (
                d, _fmt_v(by_day[d].get("with_mirrors")),
                _fmt_v(by_day[d].get("without_mirrors"))))
    for key, title, limit in (("versions", "版本下载分布", 12),
                              ("python_major", "Python 大版本分布", 8),
                              ("systems", "操作系统分布", 6)):
        rows = p.get(key)
        if not (isinstance(rows, list) and rows):
            # 接口失败或返回空：如实标注 N/A，不静默省略
            err = p.get(key + "_error")
            L += ["", "**%s**：N/A%s" % (title, "（接口不可用：%s）" % err if err else "（接口无数据）")]
            continue
        # pypistats 这些接口返回「日期 × 类别」明细，需按类别聚合后再展示
        agg: dict[Any, int] = {}
        days: set[Any] = set()
        for row in rows:
            cat, dl = row.get("category"), row.get("downloads")
            days.add(row.get("date"))
            if isinstance(dl, (int, float)):
                agg[cat] = agg.get(cat, 0) + int(dl)
        if not agg:
            L += ["", "**%s**：N/A（接口无数据）" % title]
            continue
        ordered = sorted(agg.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        span = "（按 %s ~ %s 累计）" % (min(days), max(days)) if len(days) > 1 else ""
        L.append("")
        if key == "versions":
            L.append("**%s**%s：" % (title, span))
            L.append("")
            for cat, dl in ordered:
                L.append("- `%s`：%s" % (cat if cat is not None else "null", dl))
        else:
            L.append("**%s**%s：" % (title, span) + "、".join(
                "%s=%s" % (c if c is not None else "null", d) for c, d in ordered))
    if p.get("recent_error"):
        L += ["", "> ⚠️ PyPI 下载数据获取失败：%s" % p["recent_error"]]
    L.append("")
    return L


def _section_summary(rec: dict[str, Any]) -> list[str]:
    g = rec.get("github", {})
    recent = (rec.get("pypi") or {}).get("recent", {})
    pypi_version = (rec.get("pypi") or {}).get("latest_version")
    star, ld = g.get("stars"), recent.get("last_day")
    L = ["## 四、一句话小结", ""]
    if isinstance(star, int) and isinstance(ld, int):
        L.append(
            "项目累计 **%d Star / %d Fork / %d Watch**，近 1 天 PyPI 下载 **%d** 次、"
            "近 30 天 **%d** 次；仓库最近推送于 %s。" % (
                star, g.get("forks", 0), g.get("watchers", 0), ld,
                recent.get("last_month", 0), (g.get("pushed_at") or "-")[:10]))
    else:
        L.append("部分数据源不可用，已在上文如实标注 N/A；详见概览表。")
    if pypi_version and g.get("latest_tag") and pypi_version != g.get("latest_tag"):
        L.append("")
        L.append("> ⚠️ 版本提示：PyPI 为 `%s`，GitHub 最新 Tag 为 `%s`，两者未同步。" % (
            pypi_version, g.get("latest_tag")))
    L += ["", "---", "",
          "_数据来源：GitHub REST API、PyPI pypistats API。"
          "所有数字取自实时公开接口，未做估算。_"]
    return L


def render(rec: dict[str, Any], prev: dict[str, Any] | None) -> str:
    """把一条抓取记录渲染成 Markdown 日报（分四节，逐节独立可测）。"""
    today = rec["date"]
    L = ["# A-Lang 项目运营日报 · %s" % today, "",
         "> 生成时间：%s　｜　GitHub：`%s/%s`　｜　PyPI：`%s`" % (
             rec.get("captured_at", "-"), REPO_OWNER, REPO_NAME, PYPI_PKG), ""]
    L += _section_overview(rec, prev)
    L += _section_github(rec.get("github", {}))
    L += _section_pypi(rec.get("pypi", {}))
    L += _section_summary(rec)
    return "\n".join(L)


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
