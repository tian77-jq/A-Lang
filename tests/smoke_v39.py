"""architect 架构与产品评审回归（v0.19.10 增补，2026-12-18）。

评测只是手段，最终要回答「这个智能体该长成什么样、产品和商业怎么改」：

1. 知识库完整性：13 领域 × 9 架构 × 9 评测维度，字段齐全、互相引用合法。
2. 架构判定：财报核验用多智能体 → 判「过度设计」，推荐确定性工作流，并给 P0 建议；
   研究报告用多智能体 → 判「匹配」；研究用单智能体 → 判「架构偏轻」。
3. 建议层：技术（工具/知识库/确定性校验）、业务（人工闸门/可复核性）、产品（定位/信任/商业模式）、
   评测（评测集/多体/RAG）各层均有条目；产品就绪度按优先级扣分符合公式。
4. Markdown 八节齐全 + to_dict 可 JSON 序列化；build_profile 别名归一、未知字段忽略。
5. CLI：`alang review --preset fin_multiagent` 退出 0 并落盘；`--list domains/patterns/axes` 正常。
6. NL：「帮我评审财报核验智能体的架构」→ action == "review"；nl.run 返回 AgentReview。

跑法：python tests/smoke_v39.py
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

import alang  # noqa: E402
from alang import nl  # noqa: E402
from alang.architect import (DOMAINS, EVAL_AXES, PATTERNS, PATTERN_INDEX, PRESETS,  # noqa: E402
                             TRAIT_AXES, AgentReview, build_profile, domain_brief,
                             guess_domain, guess_pattern, list_domains, list_eval_axes,
                             list_patterns, migration_steps, rank_patterns,
                             review_agent, task_traits)

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def t_knowledge_base() -> None:
    check("领域库 13 个（12 垂直 + 通用）", len(DOMAINS) == 13, str(len(DOMAINS)))
    check("架构库 9 种", len(PATTERNS) == 9 and len(PATTERN_INDEX) == 9, str(len(PATTERNS)))
    check("评测维度 9 个", len(EVAL_AXES) == 9, str(len(EVAL_AXES)))
    ok_dom = all(d.preferred in PATTERN_INDEX and d.preferred in d.typical
                 and len(d.traits) == len(TRAIT_AXES) and d.kpis and d.must_have
                 and d.product_risks and d.evaluation_focus for d in DOMAINS.values())
    check("领域字段齐全且首选架构合法", ok_dom)
    ok_pat = all(len(p.ideal) == len(TRAIT_AXES) and 1 <= p.cost <= 5
                 and 1 <= p.latency <= 5 and p.when and p.avoid and p.controls
                 and p.failure_modes for p in PATTERNS)
    check("架构字段齐全、理想向量维度对齐", ok_pat)
    check("评测维度都有工具映射", all(a.metrics and a.alang_tool for a in EVAL_AXES))
    check("list_* 浏览接口可用",
          len(list_domains()) == 13 and len(list_patterns()) == 9 and len(list_eval_axes()) == 9)
    brief = domain_brief("finance_verify")
    check("domain_brief 返回领域要点", "页码" in "".join(brief["must_have"]) or brief["kpis"])


def t_verdicts() -> None:
    fin_multi = review_agent(PRESETS["fin_multiagent"])
    check("财报核验多用多智能体 → 过度设计", fin_multi.verdict == "over_engineered",
          fin_multi.verdict)
    check("财报核验推荐确定性工作流", fin_multi.recommended_pattern == "workflow",
          fin_multi.recommended_pattern)
    check("过度设计时架构分显著低于满分", fin_multi.architecture_score < 80,
          str(fin_multi.architecture_score))
    check("多智能体积分条目含 P0 架构与 P0 业务",
          sum(1 for i in fin_multi.items if i.priority == "P0" and i.layer == "架构") >= 1
          and sum(1 for i in fin_multi.items if i.priority == "P0" and i.layer == "业务") >= 1)
    areas = {i.area for i in fin_multi.items}
    check("建议覆盖产品层（定位/信任/商业模式）",
          {"信任与解释", "商业模式"} <= areas, repr(areas))
    blank = review_agent({"domain": "finance_verify", "pattern": "workflow"})
    check("未写清目的 → P0 定位建议",
          any(i.area == "定位" and i.priority == "P0" for i in blank.items))
    check("建议覆盖评测层（评测集/RAG）", {"评测集", "RAG 评测"} <= areas, repr(areas))
    res_areas = {i.area for i in review_agent(PRESETS["research_team"]).items}
    check("推荐多智能体时提示多体协作评测", "多体评测" in res_areas, repr(res_areas))
    check("建议覆盖技术层（工具/知识库）", {"工具调用", "知识库"} <= areas, repr(areas))

    fin_wf = review_agent(PRESETS["fin_workflow"])
    check("财报核验用工作流 → 匹配", fin_wf.verdict == "well_fit"
          and fin_wf.recommended_pattern == "workflow", fin_wf.verdict)
    check("匹配时架构分 100", fin_wf.architecture_score == 100, str(fin_wf.architecture_score))

    research = review_agent(PRESETS["research_team"])
    check("产业研究用专家团 → 匹配 supervisor", research.verdict == "well_fit"
          and research.recommended_pattern == "supervisor", research.verdict)

    under = review_agent({"domain": "research_analysis", "pattern": "single_agent",
                          "purpose": "产业研究多专家研判", "tool_count": 5, "has_kb": True})
    check("产业研究用单智能体 → 架构偏轻", under.verdict == "under_engineered",
          under.verdict)
    check("迁移路径给到具体步骤", len(under.migration) >= 2
          and any("专职" in s or "专家" in s for s in under.migration))
    check("well_fit 的迁移路径只有维持现状", len(fin_wf.migration) == 1
          and "维持现状" in fin_wf.migration[0])
    check("未知架构抛 ValueError",
          _raises(lambda: review_agent({"pattern": "no_such"})))
    check("rank_patterns 降序且覆盖 9 架构",
          [k for k, _ in rank_patterns(fin_multi.profile)][0] == fin_multi.recommended_pattern
          and len(rank_patterns(fin_multi.profile)) == 9)
    check("task_traits 输出 8 轴 0~1", all(0 <= v <= 1 for v in task_traits(fin_multi.profile).values())
          and len(task_traits(fin_multi.profile)) == 8)


def _raises(fn) -> bool:
    try:
        fn()
        return False
    except ValueError:
        return True


def t_product_score_and_report() -> None:
    r = review_agent(PRESETS["fin_multiagent"])
    prod_items = [i for i in r.items if i.layer in ("产品", "业务")]
    pen = sum({"P0": 12, "P1": 6}.get(i.priority, 2) for i in prod_items)
    check("产品就绪度 = 100 - 产品/业务条目扣分", r.product_score == max(0, 100 - pen),
          "%d vs %d" % (r.product_score, max(0, 100 - pen)))
    check("建议按 P0→P2 排序", [i.priority for i in r.items] == sorted(i.priority for i in r.items))
    md = r.to_markdown()
    for sec in ("# 智能体架构与产品评审", "## 一、结论", "## 二、任务画像", "## 三、架构匹配排名",
                "### 迁移路径", "## 四、架构建议", "## 五、技术优化建议", "## 六、产品与商业建议",
                "## 七、评测建议", "## 八、下一步评测清单", "## 九、真实项目踩坑对照",
                "## 附：本领域硬指标与必备控制"):
        check("markdown 含：%s" % sec, sec in md)
    data = r.to_dict()
    check("to_dict 可 JSON 序列化且字段齐全",
          isinstance(json.dumps(data, ensure_ascii=False), str)
          and data["verdict"] == "over_engineered"
          and len(data["pattern_ranking"]) == 9 and len(data["items"]) == len(r.items)
          and data["domain"] == "finance_verify")
    fit_md = review_agent(PRESETS["fin_workflow"]).to_markdown()
    check("匹配画像不输出迁移路径小节", "### 迁移路径" not in fit_md)


def t_profile_and_guess() -> None:
    p = build_profile({"领域": "finance_verify", "架构": "workflow", "tools": "3", "kb": "是",
                       "purpose": "核对年报", "unknown_field": 123})
    check("build_profile 别名归一 + 类型规整 + 忽略未知字段",
          p.domain == "finance_verify" and p.pattern == "workflow" and p.tool_count == 3
          and p.has_kb is True and p.purpose == "核对年报")
    check("guess_domain：财报核验 → finance_verify", guess_domain("财报核验") == "finance_verify")
    check("guess_domain：不认识 → general", guess_domain("随便聊聊") == "general")
    check("guess_pattern：多智能体 → supervisor",
          guess_pattern("多智能体专家团") == "supervisor")
    check("guess_pattern：工作流 → workflow", guess_pattern("工作流") == "workflow")


def t_cli() -> None:
    py = sys.executable
    with tempfile.TemporaryDirectory() as td:
        md_path, js_path = Path(td) / "review.md", Path(td) / "review.json"
        cmd = [py, "-X", "utf8", "-m", "alang", "review", "--preset", "fin_multiagent",
               "--md", str(md_path), "--json", str(js_path)]
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        check("CLI `alang review --preset` 退出 0", r.returncode == 0, r.stderr[-400:])
        check("CLI 标准输出是 Markdown 结论", "## 一、结论" in r.stdout)
        check("CLI --md/--json 落盘",
              md_path.exists() and js_path.exists()
              and json.loads(js_path.read_text(encoding="utf-8"))["verdict"] == "over_engineered")
        lst = subprocess.run([py, "-X", "utf8", "-m", "alang", "review", "--list", "patterns"],
                             cwd=str(ROOT), capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        check("CLI `--list patterns` 列出 supervisor",
              lst.returncode == 0 and "supervisor" in lst.stdout)
        empty = subprocess.run([py, "-X", "utf8", "-m", "alang", "review"], cwd=str(ROOT),
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("CLI 无画像提示用法并退出 2", empty.returncode == 2 and "--preset" in empty.stdout)


def t_nl() -> None:
    it = nl.parse_intent("帮我评审一下这个多智能体财报核验智能体的架构合理吗", use_cloud=False)
    check("NL 意图「评审架构」→ review", it.action == "review", repr(it))
    rep = nl.run("评审一下我的财报核验多智能体架构", use_cloud=False)
    check("NL run 返回 AgentReview 且判过度设计",
          isinstance(rep, AgentReview) and rep.verdict == "over_engineered",
          getattr(rep, "verdict", repr(rep)))
    check("alang 顶层导出 architect 接口",
          all(hasattr(alang, n) for n in ("review_agent", "build_profile", "SystemProfile",
                                          "AgentReview", "DOMAINS", "PATTERNS", "EVAL_AXES")))
    check("评测维度覆盖多体协作与产品体验",
          {a.key for a in EVAL_AXES} >= {"multi_agent", "product", "tool_use", "safety"})


def main() -> int:
    t_knowledge_base()
    t_verdicts()
    t_product_score_and_report()
    t_profile_and_guess()
    t_cli()
    t_nl()
    if FAILS:
        print("\nsmoke_v39: FAIL %d 项" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("smoke_v39: PASS（architect 知识库/判定/建议/报告/CLI/NL）")
    return 0


if __name__ == "__main__":
    sys.exit(main())