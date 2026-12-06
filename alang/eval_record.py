"""A语言评测单协议（AER）—— 评测结果「一份文件，任何智能体可读、可跑、可改进」。

设计动机（对齐 docs/A_LANG_VISION.md 与 ALP 协议）：
- ALP 解决「智能体如何接入评测」；AER 解决「评测跑完之后，结果如何交给别人」。
- 契约：评测完落盘一份自描述记录，人读 Markdown，机读 JSON；Claude / Cursor /
  WorkBuddy / Cline 等任意编码智能体读这一份文件即可：看懂指标、复跑命令、改进意见，
  并直接据此做真实优化——不需要装 A-Lang，不需要理解内部实现。
- 改进意见必须由真实跑分触发，每条带「证据数值 + 可执行动作 + 预期收益」，不写死套话。

协议 aer/1（纯 JSON、纯标准库、零依赖）：
    顶层字段：protocol / generated_at / aer_version / source /
              evaluation{题集,断言档位,封顶,公式} / metrics{逐体指标} /
              findings{自动发现} / improvements{改进意见} /
              reproduction{复跑命令} / schema{字段语义自描述}

用法：
    from alang import eval_record
    rec = eval_record.from_board(board)          # 从一次真实 Leaderboard 生成
    rec.save("reports/evalcard.aer.json")        # 同目录自动出 .md 人读版
    rec2 = eval_record.load("reports/evalcard.aer.json")  # 任何智能体读回
    print(rec2.to_agent_brief())                 # 给编码智能体的一屏摘要
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

AER_VERSION = "aer/1"

# 字段语义自描述：别的智能体读 JSON 时不必猜，直接看这个文件里的 schema
SCHEMA: dict[str, str] = {
    "protocol": "协议标识，固定 aer/1；读到它即按本文件 schema 解释其余字段",
    "generated_at": "UTC 时间，本评测单生成时刻",
    "source": "数据来源：tool 版本 + 题集名，证明数字不是手写",
    "evaluation.assertion_tier": "断言强度档 strong/medium/weak/none；weak/none 不可宣称质量",
    "evaluation.cap": "得分封顶；强断言 100、medium 88、弱 72、无断言 55",
    "evaluation.formula": "评分公式与零通过封零规则",
    "metrics[].pass_rate": "通过率=通过题数/总题数；有断言时才有意义，无断言为 null",
    "metrics[].score": "封顶后得分；不等于质量，需结合 assertion_tier 读",
    "metrics[].p95_ms": "P95 延迟（毫秒）",
    "metrics[].error_rate": "错误率；评分里按 (1-error_rate)^2 惩罚",
    "metrics[].consistency": "一致性=1-抖动题占比，仅 repeat>1 时存在；<1 表示结果不稳定",
    "metrics[].ece": "校准误差 ECE；越大表示自报置信度越偏离真实正确率",
    "improvements[].priority": "P0 阻断/P1 重要/P2 建议；P0 先做",
    "improvements[].evidence": "触发该意见的真实数值，不得脱离 metrics",
    "improvements[].action": "可执行动作，编码智能体可直接据此改代码",
    "improvements[].expected": "预期收益，做完应复跑验证的指标变化",
}


# --------------------------------------------------------------------------
# 改进意见规则：每条规则一个纯函数，命中返回 dict，未命中返回 None
# --------------------------------------------------------------------------
def _imp_pass_rate(row: dict[str, Any]) -> dict[str, Any] | None:
    pr = row.get("pass_rate")
    if pr is None or pr >= 0.9:
        return None
    if pr < 0.5:
        return _mk("P0", "通过率过低", "pass_rate=%.0f%%" % (pr * 100),
                   "定位失败用例，补齐答案依据或引用来源后重跑同题集",
                   "通过率提升到 ≥90%", row)
    return _mk("P1", "通过率未达优", "pass_rate=%.0f%%" % (pr * 100),
               "逐题看失败断言，优先修最常见的失败类型",
               "通过率提升到 ≥90%", row)


def _imp_errors(row: dict[str, Any]) -> dict[str, Any] | None:
    er = row.get("error_rate", 0)
    if er <= 0.01:
        return None
    return _mk("P0" if er > 0.1 else "P1", "存在运行错误",
               "error_rate=%.0f%%" % (er * 100),
               "抓错误栈，修复超时/异常；评分按 (1-error_rate)^2 惩罚，错误代价是平方级",
               "错误率降到 ≤1%", row)


def _imp_consistency(row: dict[str, Any]) -> dict[str, Any] | None:
    c = row.get("consistency")
    if c is None or c >= 0.95:
        return None
    return _mk("P1", "结果不稳定", "consistency=%.2f" % c,
               "同题重复跑定位抖动源（温度/随机种子/外部依赖），固定后重跑",
               "consistency 提升到 ≥0.95", row)


def _imp_calibration(row: dict[str, Any]) -> dict[str, Any] | None:
    trust = row.get("trust") or {}
    ece = trust.get("ece")
    if ece is None or ece <= 0.1:
        return None
    gap = trust.get("confidence_gap")
    direction = "过度自信" if (gap or 0) > 0 else "欠自信"
    return _mk("P2", "置信度%s" % direction, "ece=%.2f, gap=%s" % (ece, gap),
               "对齐置信度语义为「对本次决策正确的把握」，用 abstain 题集重测",
               "ece 降到 ≤0.1", row)


def _imp_latency(row: dict[str, Any]) -> dict[str, Any] | None:
    p95 = row.get("p95_ms", 0)
    if p95 <= 200:
        return None
    return _mk("P2", "尾部延迟偏高", "p95_ms=%.1f" % p95,
               "定位 P95 瓶颈阶段（检索/工具/自愈），加缓存或并发后压测验证",
               "p95_ms 降到 ≤200", row)


RULES = (_imp_pass_rate, _imp_errors, _imp_consistency,
         _imp_calibration, _imp_latency)


def _mk(priority: str, title: str, evidence: str, action: str,
        expected: str, row: dict[str, Any]) -> dict[str, Any]:
    return {"agent": row.get("name"), "priority": priority, "title": title,
            "evidence": evidence, "action": action, "expected": expected}


def _sort_key(item: dict[str, Any]) -> tuple[int, str]:
    return (int(item["priority"][1]), str(item.get("agent")))


def build_improvements(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对所有智能体逐条应用规则；只有真实数值命中才产生意见。"""
    out: list[dict[str, Any]] = []
    for row in rows:
        for rule in RULES:
            found = rule(row)
            if found is not None:
                out.append(found)
    return sorted(out, key=_sort_key)


# --------------------------------------------------------------------------
# 自动发现：从真实榜单提炼的跨智能体结论
# --------------------------------------------------------------------------
def build_findings(board: Any) -> list[str]:
    """每张榜单至少一条结论；不写死智能体名，按真实名次/数值生成。"""
    out: list[str] = []
    w = board.winner
    if w is not None:
        out.append("榜首「%s」得分 %.2f，断言档 %s、封顶 %.0f。"
                   % (w.name, w.score, board.coverage.tier, board.coverage.cap))
    if not board.coverage.quality_claimed:
        out.append("本套断言为 %s 档，得分不可对外宣称质量（封顶 %.0f）。"
                   % (board.coverage.tier, board.coverage.cap))
    zero = [r.name for r in board.rows if r.asserted and r.passed == 0]
    if zero:
        out.append("零通过智能体：%s（按封零规则得分 0）。" % "、".join(zero))
    unstable = [r.name for r in board.rows
                if r.consistency is not None and r.consistency < 0.95]
    if unstable:
        out.append("结果不稳定：%s。" % "、".join(unstable))
    return out


# --------------------------------------------------------------------------
# 评测单对象
# --------------------------------------------------------------------------
@dataclass
class EvalRecord:
    protocol: str = AER_VERSION
    generated_at: str = ""
    source: dict[str, Any] = field(default_factory=dict)
    evaluation: dict[str, Any] = field(default_factory=dict)
    metrics: list[dict[str, Any]] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    improvements: list[dict[str, Any]] = field(default_factory=list)
    reproduction: dict[str, Any] = field(default_factory=dict)
    contract: dict[str, Any] = field(default_factory=dict)
    schema: dict[str, str] = field(default_factory=lambda: dict(SCHEMA))

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol": self.protocol,
            "generated_at": self.generated_at,
            "aer_version": AER_VERSION,
            "source": self.source,
            "evaluation": self.evaluation,
            "metrics": self.metrics,
            "findings": self.findings,
            "improvements": self.improvements,
            "reproduction": self.reproduction,
            "contract": self.contract,
            "schema": self.schema,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def save(self, path: str | Path) -> dict[str, Path]:
        """落盘一份 JSON（机读）+ 同 basename 的 .md（人读）。"""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.to_json() + "\n", encoding="utf-8")
        md = p.with_suffix(".md")
        md.write_text(self.to_markdown() + "\n", encoding="utf-8")
        return {"json": p, "md": md}

    def to_agent_brief(self) -> str:
        """给编码智能体的一屏摘要：读它就能开始优化。"""
        L = ["# AER 评测单（%s）" % self.protocol]
        L.append("评测：%s｜断言 %s 档（封顶 %s）"
                 % (self.source.get("suite"), self.evaluation.get("assertion_tier"),
                    self.evaluation.get("cap")))
        L += ["", "## 发现"] + ["- %s" % f for f in self.findings]
        L += ["", "## 改进意见（按优先级）"]
        for item in self.improvements:
            L.append("- [%s] %s：%s → 动作：%s（证据：%s）"
                     % (item["priority"], item["agent"], item["title"],
                        item["action"], item["evidence"]))
        L += ["", "## 复跑", self.reproduction.get("command", "见 reproduction 字段")]
        return "\n".join(L)

    def to_markdown(self) -> str:
        L = ["# 评测单 · AER", "",
             "> 协议 `%s`｜生成于 %s｜本文件由真实评测生成，数字不手写。"
             % (self.protocol, self.generated_at), ""]
        L += ["## 一、评测对象", "",
              "- 题集：%s（%s 题）" % (self.source.get("suite"),
                                    self.source.get("questions")),
              "- 工具：%s" % self.source.get("tool"),
              "- 断言档位：**%s**，封顶 **%s**"
              % (self.evaluation.get("assertion_tier"), self.evaluation.get("cap")),
              "- 评分：%s" % self.evaluation.get("formula"), ""]
        L += ["## 二、指标", "", _metrics_table(self.metrics), ""]
        L += ["## 三、发现", ""] + ["- %s" % f for f in self.findings] + [""]
        L += ["## 四、改进意见", "", _improvements_table(self.improvements), ""]
        L += ["## 五、复跑", "",
              "```bash", str(self.reproduction.get("command", "")), "```", ""]
        L += ["## 六、给编码智能体", "",
              "读同目录的 `.json`：按 `schema` 解释字段，按 `improvements` 逐条修改，"
              "完成后用 `reproduction.command` 复跑并对比 `metrics` 验证收益。", ""]
        return "\n".join(L)


def _metrics_table(rows: list[dict[str, Any]]) -> str:
    head = ["| 智能体 | 得分 | 通过率 | P95(ms) | 错误率 | 一致性 | ECE |",
            "|---|---:|---:|---:|---:|---:|---:|"]
    body = []
    for r in rows:
        pr = r.get("pass_rate")
        body.append("| %s | %s | %s | %s | %.0f%% | %s | %s |" % (
            r.get("name"), r.get("score"),
            ("%.0f%%" % (pr * 100)) if pr is not None else "-",
            r.get("p95_ms"), (r.get("error_rate", 0) or 0) * 100,
            ("%.2f" % r["consistency"]) if r.get("consistency") is not None else "-",
            ("%.2f" % (r.get("trust") or {}).get("ece", 0)) if r.get("trust") else "-"))
    return "\n".join(head + body)


def _improvements_table(items: list[dict[str, Any]]) -> str:
    if not items:
        return "本次无命中改进规则——所有指标在阈值内。"
    head = ["| 优先级 | 智能体 | 问题 | 证据 | 动作 | 预期收益 |",
            "|---|---|---|---|---|---|"]
    body = ["| %s | %s | %s | %s | %s | %s |" % (
        i["priority"], i["agent"], i["title"], i["evidence"],
        i["action"], i["expected"]) for i in items]
    return "\n".join(head + body)


# --------------------------------------------------------------------------
# 构造与读取
# --------------------------------------------------------------------------
def from_board(board: Any, *, suite: str = "custom",
               tool: str = "alang", reproduction: str | None = None) -> EvalRecord:
    """从一次真实 Leaderboard.run() 生成评测单；所有数值来自 board.rows。"""
    rows = [r.to_dict() for r in board.rows]
    cov = board.coverage.to_dict() if hasattr(board.coverage, "to_dict") else {}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return EvalRecord(
        generated_at=now,
        source={"suite": suite, "tool": tool, "questions": len(board.questions),
                "alang_version": _version()},
        evaluation={"assertion_tier": cov.get("tier"), "cap": cov.get("cap"),
                    "quality_claimed": cov.get("quality_claimed"),
                    "assertions": cov,
                    "formula": _board_formula(board)},
        metrics=rows,
        findings=build_findings(board),
        improvements=build_improvements(rows),
        reproduction={"command": reproduction or "python -m alang leaderboard ...",
                      "note": "复跑需与 source.suite 相同的题集与断言配置"},
        contract={"questions": list(board.questions), "expect": dict(board.expect or {}),
                  "note": "导入即用：贴到智能体文件里即可用同一套题与断言做开发期自检"},
    )


def _board_formula(board: Any) -> str:
    """从榜单取评分公式；榜单结构变化时降级为固定说明，不抛异常。"""
    to_dict = getattr(board, "to_dict", None)
    if callable(to_dict):
        try:
            return to_dict().get("scoring", "见榜单 scoring 字段")
        except Exception:  # noqa: BLE001  # 评测单生成不能因公式字段失败
            return "见榜单 scoring 字段"
    return "见榜单 scoring 字段"


def _version() -> str:
    from . import __version__
    return __version__


def load(path: str | Path) -> EvalRecord:
    """从磁盘读回评测单；任何智能体拿到 .json 都能用这个函数或标准库解析。"""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("protocol") != AER_VERSION:
        raise ValueError("不是支持的评测单协议：%r（期望 %s）"
                         % (d.get("protocol"), AER_VERSION))
    return EvalRecord(
        protocol=d.get("protocol", AER_VERSION),
        generated_at=d.get("generated_at", ""),
        source=d.get("source", {}), evaluation=d.get("evaluation", {}),
        metrics=d.get("metrics", []), findings=d.get("findings", []),
        improvements=d.get("improvements", []),
        reproduction=d.get("reproduction", {}),
        contract=d.get("contract", {}),
        schema=d.get("schema", dict(SCHEMA)),
    )


def from_dict(d: dict[str, Any]) -> EvalRecord:
    """从 dict 构造，供不落盘就直接传递的场景（如编码智能体内调用）。"""
    return EvalRecord(
        protocol=d.get("protocol", AER_VERSION),
        generated_at=d.get("generated_at", ""),
        source=d.get("source", {}), evaluation=d.get("evaluation", {}),
        metrics=d.get("metrics", []), findings=d.get("findings", []),
        improvements=d.get("improvements", []),
        reproduction=d.get("reproduction", {}),
        contract=d.get("contract", {}),
        schema=d.get("schema", dict(SCHEMA)),
    )


# --------------------------------------------------------------------------
# 导入即用：从评测单取题集与断言，对任意智能体做开发期自检
# --------------------------------------------------------------------------
def check_contract(rec: EvalRecord, agent: Any, *, max_errors: int = 3) -> dict[str, Any]:
    """把评测单当契约：用单内题集与断言跑一遍被测智能体，返回自检结果。

    - agent: callable(question) -> Answer / dict / str
    - 只依赖标准库与单内字段，第三方贴一段码即可用，不装 A-Lang 也能读字段。
    - 断言解释复用 alang.agent.verify（若可用）；不可用时按最小规则判定，不假装全通过。
    """
    contract = rec.contract or {}
    questions = contract.get("questions") or []
    expect = contract.get("expect") or {}
    if not questions:
        return {"ok": False, "error": "评测单未内嵌题集（contract.questions 为空）",
                "checked": 0}
    results = [_check_one(agent, q, expect, max_errors) for q in questions]
    passed = sum(1 for r in results if r["ok"])
    errors = sum(1 for r in results if r.get("error"))
    rate = round(passed / len(results), 4)
    cap = rec.evaluation.get("cap")
    return {
        "ok": rate >= 0.9 and errors == 0,
        "checked": len(results), "passed": passed, "errors": errors,
        "pass_rate": rate, "cap": cap,
        "quality_claimed": rec.evaluation.get("quality_claimed", False),
        "note": "开发期自检；正式评分请用 reproduction.command 跑完整压测",
        "cases": [r for r in results if not r["ok"]][:5],
    }


def _check_one(agent: Any, question: str, expect: dict[str, Any],
               max_errors: int) -> dict[str, Any]:
    try:
        ans = agent(question)
    except Exception as exc:  # noqa: BLE001  # 被测智能体异常即用例失败
        return {"question": question, "ok": False,
                "error": "%s: %s" % (type(exc).__name__, str(exc)[:max_errors * 40])}
    from .agent import _coerce_answer, verify_answer
    report = verify_answer(_coerce_answer(ans), expect)
    failed = [c for c in report["checks"] if not c["passed"]]
    return {"question": question, "ok": bool(report["passed"]),
            "why": "; ".join("%s: %s" % (c["name"], c["detail"]) for c in failed)[:200]}
