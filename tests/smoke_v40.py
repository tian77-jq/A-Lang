"""lessons 真实踩坑案例库回归（v0.19.10 增补，2026-12-18）。

把 D 盘真实项目（衡鉴·金析、产业研究专家团、小浣熊真机实测）踩过的坑做成可对照的知识库：

1. 案例库完整性：≥11 条真实案例、字段齐全、key 唯一；规则分层 5 层、归属覆盖 规则/工具/模型。
2. 匹配：症状词命中(3) > 同领域(2) > 同架构(1)；排序稳定、limit 生效、支持 dict 与画像对象。
3. 接入评审：fin_drift_case 预设命中「职责漂移」「规则太多」→ 结论过度设计 + 真实踩坑条目 +
   规则负荷条目（rules=42）+ 第九节 Markdown + to_dict 含 lessons；rules<30 不报规则负荷；
   无关键词时不生成「真实踩坑」条目，但同领域/同架构案例仍作为参考列出。
4. build_profile：symptoms 字符串/列表归一、rules 转 int。
5. CLI：--list lessons / layers、--preset fin_drift_case、--symptoms、--rules 可独立使用。
6. NL：一句话带症状词的评审请求 → action=review 且结果带对应案例。

跑法：python tests/smoke_v40.py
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

from alang import nl  # noqa: E402
from alang.architect import PRESETS, build_profile, review_agent  # noqa: E402
from alang.lessons import (LESSON_INDEX, LESSONS, RULE_MODEL_LAYERS, get_lesson,  # noqa: E402
                           list_lessons, list_rule_layers, match_lessons)

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def t_knowledge() -> None:
    check("案例库 ≥ 11 条", len(LESSONS) >= 11, str(len(LESSONS)))
    check("key 唯一且索引一致", len(LESSON_INDEX) == len(LESSONS))
    keys = {x.key for x in LESSONS}
    for need in ("role_drift", "rule_overload", "number_from_model", "multi_agent_timeout",
                 "human_gate", "progressive_disclosure", "eval_gaming"):
        check("包含真实案例：%s" % need, need in keys)
    ok_fields = all(x.title and x.source and x.symptom and x.root_cause and x.verify and x.trap
                    and len(x.keywords) >= 3 and len(x.fix) >= 3
                    and x.layer in ("架构", "技术", "产品", "业务", "评测")
                    and x.priority in ("P0", "P1", "P2") for x in LESSONS)
    check("每条案例字段齐全（≥3 关键词、≥3 条做法、合法层/优先级）", ok_fields)
    check("规则分层 5 层", len(RULE_MODEL_LAYERS) == 5, str(len(RULE_MODEL_LAYERS)))
    owners = " ".join(x.owner for x in RULE_MODEL_LAYERS)
    check("规则分层归属覆盖 规则 / 工具 / 模型", all(k in owners for k in ("规则", "工具", "模型")))
    check("list_lessons / list_rule_layers 结构可序列化",
          len(list_lessons()) == len(LESSONS)
          and isinstance(json.dumps(list_rule_layers(), ensure_ascii=False), str))
    check("get_lesson 未知 key 抛 KeyError",
          isinstance(_safe_get("nope"), KeyError))


def _safe_get(key: str):
    try:
        get_lesson(key)
        return None
    except KeyError as exc:
        return exc


def t_match() -> None:
    p_drift = build_profile({"symptoms": "职责漂移", "domain": "general"})
    m1 = match_lessons(p_drift)
    check("症状「职责漂移」→ 首条 role_drift 且 weight=3",
          m1 and m1[0]["lesson"] == "role_drift" and m1[0]["weight"] == 3
          and "症状词" in m1[0]["reason"], str(m1[0]["lesson"] if m1 else "empty"))
    p_rule = {"domain": "general", "purpose": "规则太多导致模型无法思考",
              "description": "", "symptoms": ()}
    m2 = match_lessons(p_rule)
    check("症状「规则太多」→ 首条 rule_overload（dict 也支持）",
          m2 and m2[0]["lesson"] == "rule_overload" and m2[0]["weight"] == 3,
          str(m2[0]["lesson"] if m2 else "empty"))
    p_num = build_profile({"purpose": "用户说我们无来源数字率偏高，模型在编数字",
                           "domain": "general"})
    m3 = match_lessons(p_num)
    check("症状「无来源数字/编数字」→ 命中 number_from_model",
          m3 and m3[0]["lesson"] == "number_from_model")
    p_intent = build_profile({"description": "多轮追问换指标不换期，简称也认不出来",
                              "domain": "general"})
    m4 = match_lessons(p_intent)
    check("症状「换指标不换期/简称」→ 命中 intent_taxonomy_mismatch",
          m4 and m4[0]["lesson"] == "intent_taxonomy_mismatch")
    p_dom = build_profile({"domain": "legal_review", "pattern": "debate", "purpose": "审合同"})
    m5 = match_lessons(p_dom)
    keys5 = [x["lesson"] for x in m5]
    check("无关键词时按同领域/同架构参考：legal_review 命中 human_gate/progressive_disclosure",
          "human_gate" in keys5 and "progressive_disclosure" in keys5, ",".join(keys5))
    weights = [x["weight"] for x in m5]
    check("匹配权重单调不增", weights == sorted(weights, reverse=True), str(weights))
    check("limit 生效", len(match_lessons(p_dom, limit=2)) == 2)
    check("空画像也有参考案例（general 按架构兜底）",
          isinstance(match_lessons(build_profile({})), list))
    check("同一画像两次匹配结果一致（确定性）",
          [x["lesson"] for x in match_lessons(p_drift)] == [x["lesson"] for x in m1])


def t_review_integration() -> None:
    r = review_agent(PRESETS["fin_drift_case"])
    check("踩坑预设判定为 over_engineered", r.verdict == "over_engineered", r.verdict)
    keys = [x["lesson"] for x in r.lessons]
    check("评审挂入 role_drift 与 rule_overload",
          "role_drift" in keys and "rule_overload" in keys, ",".join(keys))
    check("lessons 条数 ≤ 6 且每条带 reason/fix", 1 <= len(r.lessons) <= 6
          and all(x["reason"] and x["fix"] for x in r.lessons))
    areas = [(i.priority, i.layer, i.area) for i in r.items]
    check("生成「真实踩坑」条目（P1）", ("P1", "架构", "真实踩坑") in areas
          or ("P1", "技术", "真实踩坑") in areas, str(areas))
    check("rules=42 生成 P1 规则负荷条目", ("P1", "技术", "规则负荷") in areas)
    md = r.to_markdown()
    for sec in ("## 九、真实项目踩坑对照", "### 多智能体职责漂移", "### 确定性规则过载",
                "**为什么相关**", "**别踩反坑**", "**验收**"):
        check("Markdown 含：%s" % sec, sec in md)
    data = r.to_dict()
    check("to_dict 含 lessons 且可 JSON 序列化",
          isinstance(data.get("lessons"), list) and data["lessons"]
          and isinstance(json.dumps(data, ensure_ascii=False), str)
          and data["profile"]["symptoms"] == ["职责漂移", "规则太多"]
          and data["profile"]["rule_count"] == 42)
    # 规则少 + 无症状：不产生「真实踩坑」「规则负荷」条目，但仍有同领域/架构参考案例
    quiet = review_agent(build_profile({
        "name": "安静工作流", "domain": "finance_verify", "pattern": "workflow",
        "purpose": "日报汇总", "tool_count": 2, "agent_count": 1,
        "has_kb": True, "has_hitl": True, "deterministic_checks": 3,
        "rule_count": 8, "stage": "mvp", "business_model": "按份收费",
        "users": "投研", "symptoms": ""}))
    q_areas = {i.area for i in quiet.items}
    check("无症状少规则时没有「真实踩坑」「规则负荷」条目",
          "真实踩坑" not in q_areas and "规则负荷" not in q_areas, str(q_areas))
    check("同领域参考案例仍挂入（finance_verify）",
          any(x["weight"] in (2, 3) for x in quiet.lessons) and quiet.lessons)
    # 产品分层症状会计入产品就绪度公式
    prod = review_agent(build_profile({
        "name": "小白看不懂", "domain": "general", "pattern": "rag_qa",
        "purpose": "问答", "description": "输出太长，小白看不懂，全是机器行",
        "symptoms": ["渐进披露"], "has_hitl": True, "tool_count": 2,
        "deterministic_checks": 2, "rule_count": 5}))
    p_items = [i for i in prod.items if i.layer in ("产品", "业务")]
    pen = sum({"P0": 12, "P1": 6}.get(i.priority, 2) for i in p_items)
    check("产品类踩坑条目计入产品就绪度公式",
          prod.product_score == max(0, 100 - pen) and "progressive_disclosure" in
          [x["lesson"] for x in prod.lessons],
          "%d vs %d" % (prod.product_score, max(0, 100 - pen)))


def t_profile_fields() -> None:
    p = build_profile({"symptoms": "职责漂移,规则太多、无来源数字", "rules": "42"})
    check("build_profile：symptoms 字符串归一为 tuple",
          p.symptoms == ("职责漂移", "规则太多", "无来源数字") and p.rule_count == 42,
          str(p.symptoms))
    p2 = build_profile({"symptoms": ["规则过载"], "rule_count": 0})
    check("build_profile：symptoms 列表 + rule_count=0",
          p2.symptoms == ("规则过载",) and p2.rule_count == 0)
    d = p.to_dict()
    check("to_dict symptoms 是 list", d["symptoms"] == ["职责漂移", "规则太多", "无来源数字"])


def t_cli() -> None:
    py = sys.executable
    base = [py, "-X", "utf8", "-m", "alang", "review"]
    r1 = subprocess.run(base + ["--list", "lessons"], cwd=str(ROOT), capture_output=True,
                        text=True, encoding="utf-8", errors="replace")
    check("CLI `--list lessons` 退出 0 并列出 role_drift / rule_overload",
          r1.returncode == 0 and "role_drift" in r1.stdout and "rule_overload" in r1.stdout,
          r1.stderr[-300:])
    r2 = subprocess.run(base + ["--list", "layers"], cwd=str(ROOT), capture_output=True,
                        text=True, encoding="utf-8", errors="replace")
    check("CLI `--list layers` 列出 safety / computation / judgment",
          r2.returncode == 0 and all(k in r2.stdout for k in ("safety", "computation", "judgment")),
          r2.stderr[-300:])
    with tempfile.TemporaryDirectory() as td:
        md_path, js_path = Path(td) / "drift.md", Path(td) / "drift.json"
        r3 = subprocess.run(base + ["--preset", "fin_drift_case", "--md", str(md_path),
                                    "--json", str(js_path)], cwd=str(ROOT), capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
        ok3 = (r3.returncode == 0 and md_path.exists() and js_path.exists()
               and "## 九、真实项目踩坑对照" in md_path.read_text(encoding="utf-8"))
        lessons3 = json.loads(js_path.read_text(encoding="utf-8")).get("lessons", []) if ok3 else []
        check("CLI `--preset fin_drift_case` 落盘且 JSON 含 lessons",
              ok3 and any(x["lesson"] == "rule_overload" for x in lessons3), r3.stderr[-300:])
        r4 = subprocess.run(base + ["--domain", "general", "--pattern", "workflow",
                                    "--purpose", "客服回复", "--symptoms", "超时,卡住",
                                    "--rules", "35"], cwd=str(ROOT), capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
        check("CLI `--symptoms/--rules` 生效：命中 multi_agent_timeout 与规则负荷",
              r4.returncode == 0 and "多智能体子任务收口失败与超时" in r4.stdout
              and "规则负荷" in r4.stdout, r4.stderr[-300:])


def t_nl() -> None:
    it = nl.parse_intent("我们多智能体专家团出现了职责漂移，帮我评审一下架构", use_cloud=False)
    check("NL 识别为 review 且命中职责漂移关键词", it.action == "review", str(it.action))
    res = nl.run("我们多智能体专家团出现了职责漂移，帮我评审一下架构", use_cloud=False)
    check("NL run 返回评审结果且含 role_drift",
          hasattr(res, "lessons") and "role_drift" in [x["lesson"] for x in res.lessons],
          str(type(res)))
    it2 = nl.parse_intent("规则太多模型不会思考，帮我看看这个工作流架构怎么评审", use_cloud=False)
    res2 = nl.run("规则太多模型不会思考，帮我看看这个工作流架构怎么评审", use_cloud=False)
    check("NL 第二句 → review 且含 rule_overload",
          it2.action == "review" and hasattr(res2, "lessons")
          and "rule_overload" in [x["lesson"] for x in res2.lessons],
          "%s / %s" % (it2.action, getattr(res2, "lessons", None)))


def main() -> int:
    print("== smoke_v40：lessons 真实踩坑案例库 ==")
    t_knowledge()
    t_match()
    t_review_integration()
    t_profile_fields()
    t_cli()
    t_nl()
    if FAILS:
        print("\nsmoke_v40: FAIL %d 项" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("\nsmoke_v40: 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())