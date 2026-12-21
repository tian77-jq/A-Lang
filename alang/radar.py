"""GitHub 版本雷达（Radar）：先选靶，再跑 Lineage。

Lineage 回答的是「同一套题，多个版本，优化有没有真的发生」；但第一步更难：
**去哪找值得纵向重跑的项目？** 只看 star 会把工具库当智能体，只看 release 数量会把
刷版本号的仓库当活跃。Radar 用一条可解释的流水线把 GitHub 上的候选变成一周选题：

1. 只认带 semver tag 的正式 release（过滤 draft / prerelease / 不可比 tag）；
2. 默认选「最新发布所在的主版本系列」，也允许用 ``series`` 指定大版本或 ``"all"`` 跨大版本；
3. 自动挑早、中、晚三个可比版本（按发布日期等距取最近），作为 Lineage 的版本三点组；
4. 用五项公开事实打分（不是质量分，只回答「值不值得做版本谱系审计」）：
   star 体量、版本深度、最近活跃、时间跨度、更新说明完整度；
5. 输出 JSON + Markdown 选题卡，直接给周一到周日排期。

边界：GitHub 快照只反映「有哪些版本可测」，不代表该项目质量高低；有没有真的变好，
必须用 ``alang lineage`` 在同一套题、同一模型上跑完才有结论。
"""
from __future__ import annotations

import json
import math
import os
import re
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

RADAR_SCHEMA = "alang-radar/1.0"
_WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
_SEMVER_RE = re.compile(r"(?<![0-9A-Za-z.])v?(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?(?=$|[-+_ ])")
_TAG_RE = re.compile(r"^[0-9A-Za-z_.+-]+$")


def _round(x: Any, n: int = 1) -> float | None:
    if x is None:
        return None
    try:
        return round(float(x), n)
    except (TypeError, ValueError):
        return None


def _parse_dt(raw: Any) -> datetime:
    text = str(raw or "").strip()
    if not text:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def _parse_date(raw: Any) -> str:
    return _parse_dt(raw).strftime("%Y-%m-%d")


def parse_semver(tag: Any) -> tuple[int, int, int, int] | None:
    """从 release tag 里解析版本号；支持 ``v2.83.0``、``python-v0.7.5``、``pkg==1.2.3``。"""
    text = str(tag or "").strip()
    if not text:
        return None
    if "==" in text:
        text = text.rsplit("==", 1)[-1]
    m = _SEMVER_RE.search(text)
    if not m:
        return None
    nums = [int(x) if x is not None else 0 for x in m.groups()]
    return (nums[0], nums[1], nums[2], nums[3])


def _strip_notes(body: Any, limit: int = 180) -> str:
    text = str(body or "")
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[#>*_`|]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def stable_releases(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for r in raw or []:
        if not isinstance(r, dict):
            continue
        if r.get("draft") or r.get("prerelease"):
            continue
        if not parse_semver(r.get("tag_name")):
            continue
        if not r.get("published_at"):
            continue
        out.append(r)
    return out


def _series_for(releases: list[dict[str, Any]], series: Any = None) -> tuple[list[dict[str, Any]], str]:
    """按大版本筛选。默认选「最新发布所在的大版本」，而不是 release 数量最多的大版本。"""
    groups: dict[int, list[dict[str, Any]]] = {}
    for r in releases:
        v = parse_semver(r.get("tag_name"))
        if v:
            groups.setdefault(v[0], []).append(r)
    if not groups:
        return [], ""
    if series is None:
        major = max(groups, key=lambda k: max(_parse_dt(x.get("published_at")) for x in groups[k]))
        picked = groups[major]
        label = str(major)
    elif str(series).lower() == "all":
        picked = list(releases)
        label = "all"
    else:
        try:
            major = int(series)
        except (TypeError, ValueError) as exc:
            raise ValueError("series 必须是整数大版本或 'all'：%r" % (series,)) from exc
        picked = groups.get(major, [])
        label = str(major)
    picked = sorted(picked, key=lambda r: _parse_dt(r.get("published_at")))
    return picked, label


def pick_versions(series: list[dict[str, Any]], max_versions: int = 3) -> list[dict[str, Any]]:
    """按发布日期等距挑早/中/晚版本；不依赖版本号大小，避免跳号导致取样倾斜。"""
    n = max(2, int(max_versions or 3))
    if len(series) <= n:
        return list(series)
    t0 = _parse_dt(series[0].get("published_at"))
    t1 = _parse_dt(series[-1].get("published_at"))
    span = (t1 - t0).total_seconds()
    used: set[int] = set()
    chosen: list[dict[str, Any]] = []
    for i in range(n):
        target = t0 + timedelta(seconds=span * i / (n - 1))
        best_i, best_d = -1, None
        for j, r in enumerate(series):
            if j in used:
                continue
            d = abs((_parse_dt(r.get("published_at")) - target).total_seconds())
            if best_d is None or d < best_d:
                best_i, best_d = j, d
        if best_i >= 0:
            used.add(best_i)
            chosen.append(series[best_i])
    return sorted(chosen, key=lambda r: _parse_dt(r.get("published_at")))


def _version_row(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "label": str(r.get("tag_name") or ""),
        "date": _parse_date(r.get("published_at")),
        "url": r.get("html_url") or "",
        "notes_excerpt": _strip_notes(r.get("body")),
    }


def readiness_components(meta: dict[str, Any], series: list[dict[str, Any]],
                         picked: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    """可解释的五项事实打分：只用于排序选题，不是质量评分。"""
    now = now or datetime.now(timezone.utc)
    stars = max(0, int(meta.get("stargazers_count") or 0))
    stars_score = min(1.0, math.log10(stars + 1) / 5.0)
    depth_score = min(1.0, len(series) / 40.0)
    latest_dt = _parse_dt(series[-1].get("published_at")) if series else datetime(1970, 1, 1, tzinfo=timezone.utc)
    age_days = max(0.0, (now - latest_dt).total_seconds() / 86400.0)
    recency_score = 1.0 if age_days <= 45 else max(0.0, 1.0 - (age_days - 45.0) / 365.0)
    span_days = 0.0
    if len(series) >= 2:
        span_days = max(0.0, (_parse_dt(series[-1].get("published_at")) - _parse_dt(series[0].get("published_at"))).total_seconds() / 86400.0)
    span_score = min(1.0, span_days / 365.0)
    notes_ok = sum(1 for r in picked if len(_strip_notes(r.get("body"), 400)) >= 30)
    notes_score = notes_ok / len(picked) if picked else 0.0
    total = 100.0 * (0.28 * stars_score + 0.20 * depth_score + 0.22 * recency_score
                     + 0.12 * span_score + 0.18 * notes_score)
    return {
        "readiness": _round(total, 1),
        "components": {
            "stars": _round(stars_score * 100, 1),
            "release_depth": _round(depth_score * 100, 1),
            "recency": _round(recency_score * 100, 1),
            "span": _round(span_score * 100, 1),
            "notes": _round(notes_score * 100, 1),
        },
        "facts": {"stars": stars, "stable_releases": len(series), "span_days": round(span_days, 1),
                  "age_days": round(age_days, 1)},
    }


def _resolve_versions(releases: list[dict[str, Any]], wanted: list[str] | None) -> list[dict[str, Any]]:
    if not wanted:
        return []
    by_tag = {str(r.get("tag_name") or ""): r for r in releases}
    out = []
    for label in wanted:
        r = by_tag.get(str(label))
        if r is None:
            raise ValueError("找不到指定版本 %s" % label)
        out.append(r)
    return sorted(out, key=lambda r: _parse_dt(r.get("published_at")))


def _normalize_week_start(week_start: Any, now: datetime | None = None) -> date:
    if week_start:
        return date.fromisoformat(str(week_start))
    now = now or datetime.now(timezone.utc)
    d = now.date() if isinstance(now, datetime) else now
    return d - timedelta(days=d.weekday())


def radar_audit(catalog: Any, datasets: dict[str, dict[str, Any]], *, week_start: Any = None,
                max_versions: int = 3, min_readiness: float = 0.0,
                now: datetime | None = None) -> dict[str, Any]:
    """把 GitHub 快照 + 选题目录编译成一周排期。纯函数，不触网，方便测试复现。"""
    now = now or datetime.now(timezone.utc)
    items = catalog.get("items") if isinstance(catalog, dict) else catalog
    if not isinstance(items, list) or not items:
        raise ValueError("catalog 必须是列表，或带 items 列表的对象")
    ws = _normalize_week_start(week_start, now)
    candidates: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict) or not item.get("repo"):
            errors.append({"repo": str(item), "error": "条目缺少 repo"})
            continue
        repo = str(item["repo"]).strip()
        data = datasets.get(repo) or item.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("meta"), dict):
            errors.append({"repo": repo, "error": "缺少 GitHub 快照（meta/releases）"})
            continue
        meta = data["meta"]
        raw_rel = data.get("releases") or []
        rels = stable_releases(raw_rel)
        series, series_label = _series_for(rels, item.get("series"))
        if not series:
            errors.append({"repo": repo, "error": "没有可比的 semver 正式 release"})
            continue
        try:
            picked = _resolve_versions(series, item.get("versions")) or pick_versions(series, max_versions)
        except ValueError as exc:
            errors.append({"repo": repo, "error": str(exc)})
            continue
        comp = readiness_components(meta, series, picked, now=now)
        latest = series[-1]
        entry = {
            "repo": repo,
            "url": meta.get("html_url") or ("https://github.com/" + repo),
            "description": meta.get("description") or "",
            "language": meta.get("language") or "",
            "stars": int(meta.get("stargazers_count") or 0),
            "pushed_at": str(meta.get("pushed_at") or "")[:10],
            "series": series_label,
            "release_count": len(series),
            "latest_version": str(latest.get("tag_name") or ""),
            "latest_date": _parse_date(latest.get("published_at")),
            "versions": [_version_row(r) for r in picked],
            "readiness": comp["readiness"],
            "components": comp["components"],
            "facts": comp["facts"],
            "day_index": int(item["day_index"]) if str(item.get("day_index", "")).isdigit() else None,
            "day": item.get("day") or "",
            "theme": item.get("theme") or "",
            "hook": item.get("hook") or "",
            "why": item.get("why") or "",
            "experiment": item.get("experiment") or {},
            "boundary": item.get("boundary") or "",
            "slot": item.get("slot") or "",
            "eligible": bool(len(series) >= 3 and comp["facts"]["span_days"] >= 14.0 and comp["components"]["notes"] >= 50.0
                             and comp["readiness"] >= float(min_readiness)),
        }
        candidates.append(entry)

    # 优先按显式 day_index 排 1-7；没指定的按可测性分补位
    explicit = sorted([c for c in candidates if c["day_index"] in range(1, 8)], key=lambda c: c["day_index"])
    used_days = {c["day_index"] for c in explicit}
    rest = sorted([c for c in candidates if c["day_index"] not in range(1, 8)], key=lambda c: (-c["readiness"], -c["stars"]))
    plan: list[dict[str, Any]] = []
    for c in explicit:
        plan.append(c)
    for c in rest:
        if len(plan) >= 7:
            break
        # 这里不强行塞进已占用的日子；只填 1-7 中空着的日子
        free = [d for d in range(1, 8) if d not in used_days]
        if not free:
            break
        c = dict(c)
        c["day_index"] = free[0]
        used_days.add(free[0])
        plan.append(c)
    plan = sorted(plan[:7], key=lambda c: c["day_index"])
    for c in plan:
        d = ws + timedelta(days=int(c["day_index"]) - 1)
        c["date"] = d.isoformat()
        c["weekday"] = _WEEKDAYS[int(c["day_index"]) - 1]
    picked_repos = {c["repo"] for c in plan}
    backups = [c for c in candidates if c["repo"] not in picked_repos]
    backups.sort(key=lambda c: (-c["readiness"], -c["stars"]))

    want = min(7, len(items))
    eligible_count = sum(1 for c in candidates if c["eligible"])
    gate_ok = bool(len(plan) == want and eligible_count >= want
                    and all(c["eligible"] and c["readiness"] >= float(min_readiness) for c in plan))
    return {
        "schema": RADAR_SCHEMA,
        "week_start": ws.isoformat(),
        "generated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "candidates": candidates,
        "plan": plan,
        "backups": backups,
        "errors": errors,
        "summary": {
            "candidates_considered": len(items),
            "candidates_loaded": len(candidates),
            "eligible": eligible_count,
            "planned": len(plan),
            "want": want,
            "min_readiness": float(min_readiness),
            "gate_ok": gate_ok,
            "average_readiness": _round(sum(c["readiness"] for c in plan) / len(plan), 1) if plan else None,
        },
    }


def _fmt_versions(entry: dict[str, Any]) -> str:
    rows = entry.get("versions") or []
    if not rows:
        return "—"
    return " → ".join("%s（%s）" % (r["label"], r["date"]) for r in rows)


def radar_markdown(report: dict[str, Any]) -> str:
    s = report.get("summary") or {}
    lines: list[str] = []
    lines.append("# GitHub 版本雷达 · %s 周选题" % report.get("week_start", ""))
    lines.append("")
    lines.append("> 快照生成：%s（UTC）。Radar 只负责**选靶**：找有多个可比版本、值得用 `alang lineage` 纵向重跑的项目；"
                 "它不判断项目质量，也不代表已经跑过评测。" % report.get("generated_at", ""))
    lines.append("")
    lines.append("## 一句话结论")
    lines.append("")
    if s.get("gate_ok"):
        lines.append("本周 7 个靶子已就位：%d 个候选里 %d 个通过可测性门禁，平均可做谱系审计指数 %s 分。"
                     "下一步不是继续看 release notes，而是按每天的三点版本组，用**同一套题、同一模型**跑 `alang lineage`。"
                     % (s.get("candidates_loaded", 0), s.get("eligible", 0), s.get("average_readiness")))
    else:
        lines.append("本周排期尚未过门禁：计划 %s 个、可用 %s 个（要求至少 %s 个且可测性分不低于 %s）。"
                     "先补候选或降低门槛，不要把凑数项目硬写成文章。"
                     % (s.get("planned"), s.get("eligible"), s.get("want"), s.get("min_readiness")))
    lines.append("")
    lines.append("## 一周排期")
    lines.append("")
    lines.append("| 日期 | 项目 | ★ | 可比版本 | 三点版本组 | 可测性 | 选题钩子 |")
    lines.append("|---|---|---:|---:|---|---:|---|")
    for c in report.get("plan") or []:
        hook = (c.get("hook") or c.get("theme") or "—").replace("|", "\\|")
        lines.append("| %s %s | `%s` | %s | %s（系列 %s） | %s | %s | %s |" % (
            c.get("weekday", ""), (c.get("date") or "")[5:], c.get("repo", ""), f"{c.get('stars', 0):,}",
            c.get("release_count", 0), c.get("series", "—"), _fmt_versions(c), c.get("readiness", "—"), hook))
    lines.append("")
    if report.get("errors"):
        lines.append("未加载的条目：")
        for e in report["errors"]:
            lines.append("- `%s`：%s" % (e.get("repo"), e.get("error")))
        lines.append("")
    lines.append("## 每日选题卡")
    lines.append("")
    for c in report.get("plan") or []:
        lines.append("### %s %s · `%s`" % (c.get("weekday", ""), c.get("date", ""), c.get("repo", "")))
        lines.append("")
        if c.get("hook"):
            lines.append("**选题钩子**：%s" % c["hook"])
            lines.append("")
        if c.get("why"):
            lines.append("**为什么是它**：%s" % c["why"])
            lines.append("")
        lines.append("- GitHub：<%s>（★%s，%s，最近推送 %s）" % (
            c.get("url", ""), f"{c.get('stars', 0):,}", c.get("language") or "—", c.get("pushed_at") or "—"))
        lines.append("- 版本范围：%s 个正式 release（系列 %s），最新 %s（%s）" % (
            c.get("release_count", 0), c.get("series", "—"), c.get("latest_version", ""), c.get("latest_date", "")))
        lines.append("- 三点版本组：%s" % _fmt_versions(c))
        comp = c.get("components") or {}
        lines.append("- 可测性 %s/100：star %s / 版本深度 %s / 活跃 %s / 跨度 %s / 更新说明 %s" % (
            c.get("readiness", "—"), comp.get("stars", "—"), comp.get("release_depth", "—"),
            comp.get("recency", "—"), comp.get("span", "—"), comp.get("notes", "—")))
        exp = c.get("experiment") or {}
        if exp:
            lines.append("- 建议评测：%s；模型 `%s`；每题 %s 次；重点看 %s" % (
                exp.get("suite", "同一套工具调用题"), exp.get("model", "qwen-plus"), exp.get("repeats", 3),
                "、".join(exp.get("watch") or ["通过率", "成本", "工具调用次数"])))
        if c.get("boundary"):
            lines.append("- 必须保留的边界：%s" % c["boundary"])
        lines.append("")
    backups = report.get("backups") or []
    if backups:
        lines.append("## 备选池（主排期没用上，但可做下周一或加更）")
        lines.append("")
        lines.append("| 项目 | ★ | 可比版本 | 三点版本组 | 可测性 | 说明 |")
        lines.append("|---|---:|---:|---|---:|---|")
        for c in backups:
            desc = (c.get("theme") or c.get("description") or "").replace("|", "\\|")[:60]
            lines.append("| `%s` | %s | %s（系列 %s） | %s | %s | %s |" % (
                c.get("repo", ""), f"{c.get('stars', 0):,}", c.get("release_count", 0), c.get("series", "—"),
                _fmt_versions(c), c.get("readiness", "—"), desc or "—"))
        lines.append("")
    lines.append("## 边界")
    lines.append("")
    lines.append("- star、release 数量与更新说明只是 GitHub 公开事实快照；更新说明是**上游自述**，不是效果证据。")
    lines.append("- 三点版本组只保证「有版本可比」，不保证题目对改动能区分；若出现天花板效应，Lineage 会明确说无法判断。")
    lines.append("- 跨大版本升级可能改 API / 依赖，适配器成本要单独记账，不能把「跑不起来」当「质量差」。")
    return "\n".join(lines) + "\n"


def _github_get(url: str, token: str | None = None) -> Any:
    headers = {"User-Agent": "A-Lang-Radar/0.1", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch_repo(repo: str, cache_dir: Path | str, token: str | None = None, force: bool = False) -> Path:
    """抓取一个仓库的 meta + 正式 releases 并缓存为 JSON；不覆盖已有缓存，除非 force。"""
    repo = repo.strip().strip("/")
    if not _TAG_RE.match(repo.replace("/", "-")):
        raise ValueError("仓库名不合法：%r" % repo)
    out = Path(cache_dir) / (repo.replace("/", "__") + ".json")
    if out.is_file() and not force:
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = _github_get("https://api.github.com/repos/" + repo, token)
    releases: list[dict[str, Any]] = []
    for page in (1, 2):
        chunk = _github_get("https://api.github.com/repos/%s/releases?per_page=100&page=%d" % (repo, page), token)
        if not isinstance(chunk, list):
            break
        releases.extend(chunk)
        if len(chunk) < 100:
            break
    trimmed = []
    for r in releases:
        trimmed.append({k: r.get(k) for k in (
            "tag_name", "name", "published_at", "created_at", "draft", "prerelease",
            "html_url", "body", "target_commitish")})
    out.write_text(json.dumps({"meta": meta, "releases": trimmed}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def load_snapshot(repo: str, cache_dir: Path | str) -> dict[str, Any] | None:
    p = Path(cache_dir) / (repo.replace("/", "__") + ".json")
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8-sig"))