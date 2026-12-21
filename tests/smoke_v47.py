"""smoke_v47：GitHub 版本雷达 Radar（先选靶，再跑 Lineage）。

不触网：用构造的 GitHub 快照，检查：
1. semver tag 解析过滤 draft/prerelease；
2. 并行维护多个大版本时，默认选最新发布所在系列，也可显式 series；
3. 自动挑早/中/晚三点版本；
4. 一周排期、门禁、备选池、缺失快照的诚实报错；
5. Markdown 先人话结论、带边界，不把「选上」说成「已评测」。
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.radar import (parse_semver, pick_versions, radar_audit, readiness_components,
                         radar_markdown, stable_releases, _series_for)  # noqa: E402

FAILS: list[str] = []
TOTAL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global TOTAL
    TOTAL += 1
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def rel(tag: str, date: str, body: str = "Release notes with enough detail to count as real notes."):
    return {"tag_name": tag, "published_at": date, "draft": False, "prerelease": False,
            "html_url": "https://example.test/" + tag, "body": body}


def snap(tags: list[tuple[str, str]], stars: int = 10000, pushed: str = "2026-12-20T00:00:00Z"):
    return {"meta": {"full_name": "demo/repo", "stargazers_count": stars, "pushed_at": pushed,
                     "html_url": "https://github.com/demo/repo", "language": "Python",
                     "description": "demo"},
            "releases": [rel(t, d) for t, d in tags]}


# 1) semver 解析与正式版过滤
check("解析 v2.83.0", parse_semver("v2.83.0") == (2, 83, 0, 0))
check("解析 python-v0.7.5", parse_semver("python-v0.7.5") == (0, 7, 5, 0))
check("解析 pkg==1.2.3", parse_semver("pkg==1.2.3") == (1, 2, 3, 0))
raw = [rel("v1.0.0", "2026-01-01T00:00:00Z"), rel("v2.0.0b1", "2026-02-01T00:00:00Z"),
       rel("v2.0.0", "2026-03-01T00:00:00Z")]
raw[1]["prerelease"] = True
stable = stable_releases(raw)
check("过滤 prerelease 且只留正式 semver", [r["tag_name"] for r in stable] == ["v1.0.0", "v2.0.0"])

# 2) 并行大版本：默认选最新发布所在系列，而不是数量最多的系列
rels = [rel("v1.%d.0" % i, "2026-01-%02dT00:00:00Z" % (i + 1)) for i in range(10)]
rels += [rel("v2.1.0", "2026-11-01T00:00:00Z"), rel("v2.2.0", "2026-12-01T00:00:00Z")]
series, label = _series_for(rels)
check("默认选最新发布所在的 v2 系列", label == "2" and [r["tag_name"] for r in series] == ["v2.1.0", "v2.2.0"])
series1, label1 = _series_for(rels, series=1)
check("可用 series 显式锁定 v1", label1 == "1" and len(series1) == 10)
allseries, label_all = _series_for(rels, series="all")
check("series=all 跨大版本", label_all == "all" and len(allseries) == 12)

# 3) 早/中/晚三点版本
sp = [rel("v2.%d.0" % i, "2026-%02d-01T00:00:00Z" % (i + 1)) for i in range(9)]
picked = pick_versions(sp, 3)
check("三点版本为 1/5/9 月", [r["tag_name"] for r in picked] == ["v2.0.0", "v2.4.0", "v2.8.0"],
      str([r["tag_name"] for r in picked]))

# 4) 门禁：7 天排期齐全才通过；缺失快照诚实报错
now = datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc)
catalog = {"items": []}
datasets = {}
for i in range(7):
    repo = "demo/repo%d" % i
    catalog["items"].append({"repo": repo, "day_index": i + 1, "hook": "hook%d" % i,
                             "why": "why%d" % i, "experiment": {"model": "qwen-plus", "repeats": 3}})
    datasets[repo] = snap([("v1.0.0", "2026-01-01T00:00:00Z"), ("v1.5.0", "2026-06-01T00:00:00Z"),
                           ("v1.9.0", "2026-12-01T00:00:00Z")], stars=10000 + i * 1000)
report = radar_audit(catalog, datasets, week_start="2026-12-21", min_readiness=0, now=now)
check("7 个靶子排满周一到周日", [c["weekday"] for c in report["plan"]] == ["周一", "周二", "周三", "周四", "周五", "周六", "周日"])
check("7 天日期连续", [c["date"] for c in report["plan"]] == ["2026-12-21", "2026-12-22", "2026-12-23",
                                                                "2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27"])
check("门禁通过", report["summary"]["gate_ok"] is True)
check("自动三点版本落在 JSON 中", len(report["plan"][0]["versions"]) == 3)

bad = dict(datasets)
bad.pop("demo/repo3")
rep_missing = radar_audit(catalog, bad, week_start="2026-12-21", min_readiness=0, now=now)
check("缺快照 → 报错且门禁红", rep_missing["summary"]["gate_ok"] is False and
      any(e["repo"] == "demo/repo3" for e in rep_missing["errors"]))

# 5) 活跃度：同样 releases，较新的仓库可测性更高
old = snap([("v1.0.0", "2024-01-01T00:00:00Z"), ("v1.5.0", "2024-06-01T00:00:00Z"),
            ("v1.9.0", "2024-12-01T00:00:00Z")], stars=10000)
new = snap([("v1.0.0", "2026-01-01T00:00:00Z"), ("v1.5.0", "2026-06-01T00:00:00Z"),
            ("v1.9.0", "2026-12-01T00:00:00Z")], stars=10000)
c_old = readiness_components(old["meta"], stable_releases(old["releases"]), stable_releases(old["releases"])[:3], now=now)
c_new = readiness_components(new["meta"], stable_releases(new["releases"]), stable_releases(new["releases"])[:3], now=now)
check("较新仓库的活跃分高于旧仓库", c_new["components"]["recency"] > c_old["components"]["recency"])

# 6) Markdown 人话与边界
md = radar_markdown(report)
check("Markdown 含一句话结论", "## 一句话结论" in md)
check("Markdown 含边界声明", "## 边界" in md and "不代表已经跑过评测" in md)
check("Markdown 不把选上写成已评测", "已完成评测" not in md and "已经评测" not in md)

print("\n%d PASS / %d FAIL" % (TOTAL - len(FAILS), len(FAILS)))
if FAILS:
    print("FAILS:", "；".join(FAILS))
    raise SystemExit(1)