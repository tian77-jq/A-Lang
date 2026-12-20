"""smoke_v44：级联组合（cascade）——把 fit 证据编译成多模型接力方案。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import CascadeReport, cascade_demo, compile_cascades, fit_demo  # noqa: E402
from alang.cascade import CASCADE_SCHEMA  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def t_cascade_demo() -> None:
    rep = cascade_demo()
    check("cascade_demo 返回 CascadeReport", isinstance(rep, CascadeReport))
    check("演示推荐两棒级联", rep.recommended is not None and rep.recommended["n_stages"] == 2,
          str(rep.recommended and (rep.recommended["stage_names"], rep.recommended["n_stages"])))
    if rep.recommended:
        p = rep.recommended
        check("级联名称顺序：便宜模型 → 中模型", p["stage_names"] == ["便宜模型", "中模型"],
              str(p["stage_names"]))
        check("级联估算通过率 100%", p["pass_rate"] == 1.0, str(p["pass_rate"]))
        check("级联 pass^k 估算 100%", p["pass_all_rate"] == 1.0, str(p["pass_all_rate"]))
        check("级联标记为 model_based", p["model_based"] is True
              and p["pass_all_rate_is_estimate"] is True)
        check("第二棒被调用概率 = 44.4%", abs(p["escalation_rate"] - 0.4444) < 1e-4,
              str(p["escalation_rate"]))
        check("级联比单中模型便宜", p["cost_per_success"] is not None
              and p["cost_per_success"] < 0.01, str(p["cost_per_success"]))
        check("较单模型推荐省约 35.6%", p.get("savings_vs_single_pct") is not None
              and 0.35 < p["savings_vs_single_pct"] < 0.36, str(p.get("savings_vs_single_pct")))
        check("月节省约 ¥35.56", p.get("monthly_savings_vs_single") is not None
              and abs(p["monthly_savings_vs_single"] - 35.56) < 0.05,
              str(p.get("monthly_savings_vs_single")))
        check("两棒边际成功增益合计约 100pp",
              abs(sum(s["marginal_success_gain"] for s in p["stages"]) - 1.0) < 1e-6)
    d = rep.to_dict()
    check("to_dict schema 正确", d.get("schema") == CASCADE_SCHEMA)
    check("to_dict JSON 可序列化", isinstance(json.dumps(d, ensure_ascii=False), str))
    check("to_dict 带 assumptions", any("理想校验器" in x for x in d.get("assumptions", [])))
    check("to_dict summary recommended 正确",
          d["summary"]["recommended"] == "便宜模型 → 中模型")
    md = rep.to_markdown()
    for phrase in ("级联组合报告", "推荐级联", "理想校验器", "推荐接力表", "前提与边界"):
        check("级联 Markdown 含：%s" % phrase, phrase in md)
    check("候选表含单模型诊断行", "中模型" in md and "便宜模型" in md)


def t_single_wins_and_limits() -> None:
    rep = compile_cascades(fit_demo())
    check("fit_demo 编译成功", rep.recommended is not None)
    check("单模型更便宜时推荐单模型", rep.recommended is not None
          and rep.recommended["n_stages"] == 1, str(rep.recommended and rep.recommended["stage_names"]))
    check("候选仍包含两棒选项", any(p["n_stages"] == 2 for p in rep.plans))
    only1 = compile_cascades(fit_demo(), max_stages=1)
    check("max_stages=1 只枚举单模型", all(p["n_stages"] == 1 for p in only1.plans))
    check("重复阶段被排除（不出现 A → A）", all(
        len(p["stage_names"]) == len(set(p["stage_names"])) for p in rep.plans))
    # 无边际增益的延伸链不应出现（小模型+技能包→中模型 has gain; 中模型→旗舰 has zero gain and is skipped）
    check("满通过后的零增益长链被剪枝",
          not any(p["stage_names"] == ["中模型（裸跑）", "旗舰模型（参考）"] for p in rep.plans))

    d = fit_demo().to_dict()
    for row in d["rows"]:
        row.pop("question_outcomes", None)
        row.pop("question_costs", None)
    try:
        compile_cascades(d)
        check("缺少逐题证据时抛 ValueError", False)
    except ValueError as exc:
        check("缺少逐题证据时抛 ValueError", "question_outcomes" in str(exc), str(exc))
    try:
        compile_cascades({"schema": "other/1"})
        check("错误 schema 抛 ValueError", False)
    except ValueError as exc:
        check("错误 schema 抛 ValueError", "fit" in str(exc))
    try:
        compile_cascades(fit_demo(), max_stages=0)
        check("非法 max_stages 抛 ValueError", False)
    except ValueError:
        check("非法 max_stages 抛 ValueError", True)


def t_cli_and_gate() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        fit_json = tdp / "fit.json"
        r = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "fit", "--demo",
                            "--json", str(fit_json)], cwd=str(ROOT),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("CLI fit --demo 产出带证据 json", r.returncode == 0 and fit_json.is_file())
        data = json.loads(fit_json.read_text(encoding="utf-8")) if fit_json.is_file() else {}
        check("fit json 内嵌 question_outcomes/question_costs/cases",
              bool(data.get("rows")) and "question_outcomes" in data["rows"][0]
              and "question_costs" in data["rows"][0] and isinstance(data.get("cases"), list)
              and len(data.get("cases", [])) == data["evaluation"]["n_questions"])

        casc_json = tdp / "cascade.json"
        casc_md = tdp / "cascade.md"
        rc = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "cascade",
                             "--fit", str(fit_json), "--json", str(casc_json),
                             "--md", str(casc_md)], cwd=str(ROOT),
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("CLI cascade 跑通退出 0", rc.returncode == 0,
              "rc=%s stderr=%s" % (rc.returncode, rc.stderr[-300:]))
        check("CLI cascade 输出结论与接力表", "级联组合报告" in rc.stdout and "推荐接力表" in rc.stdout)
        cd = json.loads(casc_json.read_text(encoding="utf-8")) if casc_json.is_file() else {}
        check("CLI cascade 写 JSON/Markdown 且 schema 正确",
              casc_json.is_file() and casc_md.is_file() and cd.get("schema") == CASCADE_SCHEMA)

        # 构造单配置且 100% 门禁：小模型 94.4% 不过线 → --gate 退出 1
        nofit = fit_demo().to_dict()
        nofit["rows"] = [r for r in nofit["rows"] if r["name"] == "小模型 + 技能包"]
        nofit["summary"]["recommended"] = "小模型 + 技能包"
        nofit["summary"]["reference"] = "小模型 + 技能包"
        nofit["evaluation"]["requirement"]["min_pass_rate"] = 1.0
        nofit["evaluation"]["requirement"]["min_pass_all_rate"] = 1.0
        nf = tdp / "nofit.json"
        nf.write_text(json.dumps(nofit, ensure_ascii=False), encoding="utf-8")
        g = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "cascade",
                            "--fit", str(nf), "--gate"], cwd=str(ROOT),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("无可过线级联 + --gate 退出 1", g.returncode == 1,
              "rc=%s out=%s" % (g.returncode, g.stdout[-200:]))
        check("无可过线时给出明确结论", "没有方案同时过线" in g.stdout)

        hp = subprocess.run([sys.executable, "-X", "utf8", "-m", "alang", "cascade", "--help"],
                            cwd=str(ROOT), capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
        check("cascade --help 展示 --max-stages", "--max-stages" in hp.stdout)


def main() -> int:
    t_cascade_demo()
    t_single_wins_and_limits()
    t_cli_and_gate()
    print("\n" + ("✅ 全部通过" if not FAILS else "❌ 失败 %d 项：%s" % (len(FAILS), FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())