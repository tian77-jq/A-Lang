"""smoke_v60 —— eval_suite 按标签分组设门槛：by_tag.<tag>.<metric>。

背景：agno_10052 中整体通过率 62.5%（5/8）看似只是“没满分”，但真正危险的是
默认无认证分组 0/3；只设整体 pass_rate 门槛会让关键安全分组的失败被其他分组
的高通过率稀释。本 smoke 验证通用分组门槛：
1) 整体通过但关键标签分组失败 → 门禁失败并点名分组；
2) 分组指标支持 pass_rate / passed / n；
3) 不存在的分组门槛不会被静默忽略，而是直接判失败；
4) 带点号的标签名也能正确解析；
5) 全部分组达标时门禁通过，Markdown 报告显示分组门槛失败原因。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.suite import Case, CheckSpec, Suite, render_run_md, run_suite  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def make_suite(thresholds: dict) -> Suite:
    return Suite(
        id="tag_threshold_smoke",
        version="1.0",
        checks=[CheckSpec(name="status_ok", type="equals", path="resp.raw.status", expect="ok")],
        cases=[
            Case(id="D1", input="d1", expect={}, tags=["default_auth"]),
            Case(id="D2", input="d2", expect={}, tags=["default_auth"]),
            Case(id="E1", input="e1", expect={}, tags=["explicit_auth"]),
            Case(id="E2", input="e2", expect={}, tags=["explicit_auth"]),
        ],
        thresholds=thresholds,
    )


def agent_default_bad(question, turns=None):
    return {"text": "x", "decision": "ANSWER",
            "raw": {"status": "bad" if str(question).startswith("d") else "ok"}}


def agent_all_ok(question, turns=None):
    return {"text": "x", "decision": "ANSWER", "raw": {"status": "ok"}}


def main() -> int:
    # 整体 2/4=0.5 达到 0.5 门槛，但 default_auth 分组 0/2 未达到 1.0。
    s = make_suite({
        "pass_rate": 0.5,
        "by_tag.default_auth.pass_rate": 1.0,
        "by_tag.explicit_auth.passed": 2,
        "by_tag.explicit_auth.n": 2,
    })
    r = run_suite(s, agent_default_bad)
    ok("整体通过率达标但分组门槛未过时门禁失败", r.metrics["thresholds_ok"] is False)
    problems = " | ".join(r.metrics.get("thresholds_failed") or [])
    ok("失败原因点名 default_auth 分组与具体指标",
       "by_tag.default_auth.pass_rate" in problems, problems)
    ok("已通过的分组门槛不误报",
       "by_tag.explicit_auth" not in problems, problems)
    md = render_run_md(r, s)
    ok("Markdown 报告展示分组门槛失败原因",
       "by_tag.default_auth.pass_rate" in md and "低于门槛" in md)

    # 不存在的分组不能被当成 0 或忽略，必须显式失败。
    s_missing = make_suite({"by_tag.not_exist.pass_rate": 0.8})
    r_missing = run_suite(s_missing, agent_all_ok)
    p_missing = " | ".join(r_missing.metrics.get("thresholds_failed") or [])
    ok("不存在的分组门槛显式失败",
       r_missing.metrics["thresholds_ok"] is False and "not_exist" in p_missing
       and "不存在" in p_missing, p_missing)

    # 带点号的标签名按贪婪匹配到最后一个指标段。
    s_dot = Suite(
        id="tag_threshold_dot", version="1.0",
        checks=[CheckSpec(name="status_ok", type="equals", path="resp.raw.status", expect="ok")],
        cases=[Case(id="V1", input="d1", expect={}, tags=["sec.v1"])],
        thresholds={"by_tag.sec.v1.pass_rate": 1.0},
    )
    r_dot_bad = run_suite(s_dot, agent_default_bad)
    p_dot = " | ".join(r_dot_bad.metrics.get("thresholds_failed") or [])
    ok("带点号的标签门槛能解析并生效",
       r_dot_bad.metrics["thresholds_ok"] is False
       and "by_tag.sec.v1.pass_rate" in p_dot, p_dot)
    r_dot_ok = run_suite(s_dot, agent_all_ok)
    ok("带点号的标签全通过时门禁通过", r_dot_ok.metrics["thresholds_ok"] is True)

    # 全部分组达标 → 通过；且 result.json 可序列化。
    r_ok = run_suite(s, agent_all_ok)
    ok("全部分组达标时门禁通过",
       r_ok.metrics["thresholds_ok"] is True and r_ok.metrics["thresholds_failed"] == [])
    ok("分组门槛结果可 JSON 序列化",
       bool(json.dumps(r_ok.to_dict(), ensure_ascii=False)))

    print(f"smoke_v60: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())