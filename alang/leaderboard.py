"""排行榜（leaderboard）—— 多个第三方智能体同题跑分，出一张可发布的榜。

它解决的是「生态」问题：协议（ALP）让别人能把智能体接进来，
排行榜让别人**愿意**接进来——同一个题集、同一个限速、同一套指标，
谁快谁准一目了然，还能导出成 HTML 直接对外发。

    from alang import Leaderboard

    board = Leaderboard(["帮我比较 A 和 B", "把这段文本切块"], qps=20, duration=3)
    board.add("http://127.0.0.1:8765")          # 第三方 ALP 服务（名字自动取 /manifest）
    board.add("http://127.0.0.1:8766")
    board.add(my_agent, name="自研-1")           # 也可以直接喂 Agent / callable
    board.run()

    print(board.to_markdown())
    board.save("board.html")                     # HTML 榜（单文件自包含）
    board.save("board.json")                     # 机器可读（给 CI / 看板用）

打分公式（透明、可复现，不是黑箱）：

    有断言时：base = 0.5×通过率 + 0.3×延迟分 + 0.2
    无断言时：base = 0.5 + 0.5×延迟分            # 稳 5 快 5；没断言就不假装有通过率
    score    = 100 × base × (1 − 错误率)²        # 错误率平方惩罚：全错即 0 分
    有断言且通过率 = 0 → score = 0               # v0.18.2：速度不能替代正确性
    score    = min(score, 断言强度封顶)          # 证据不足就不给满分
    延迟分   = (本场最大 P95 − 该后端 P95) / (最大 − 最小)   # 最快 1 分、最慢 0 分
               亚毫秒或 5% 以内的差异视为调度噪声，全记 1 分（不让抖动决定名次）

错误率用乘法而不是减法，是为了避免「秒崩的服务因为延迟极低反而排前面」这种荒谬结果：
一个永远报错的智能体，得分必须是 0，而不是靠"快"拿到及格分。

**封顶项**是 v0.18.1 加的，原因是一次真实翻车：只设 `decision=ANSWER + no_error`
时，一个满口编造「1374 年、准确率 98.6%」的幻觉型智能体拿到了 100.00 分排第一，
而老老实实按规则回答的客服只排第四。公式没错，是**证据不足却给了满分**。
现在断言分四档（见 alang/assertions.py）：

    强（引用/工具轨迹）封顶 100 · 中（内容断言）88 · 弱（结构断言）72 · 无断言 55

弱断言下榜面会直接写「性能榜，不能当质量榜」，JSON 里 `quality_claimed=false`。

排名按 score 降序；同分先看 P95（快者靠前），再按名字排序，保证结果稳定可复现。
"""
from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from . import report as _report
from .assertions import Coverage, classify

# 没给题集时的默认 5 题（覆盖问答 / 比较 / 压测三类典型指令）
DEFAULT_QUESTIONS = [
    "帮我比较 langgraph 和 llamaindex 谁更适合做 RAG",
    "把这段文本按句子切成块",
    "银川三天两晚怎么安排",
    "帮我诊断这个报错为什么失败",
    "列出有哪些可用的评测套件",
]


# --------------------------------------------------------------------------
# 一行成绩
# --------------------------------------------------------------------------
@dataclass
class LeaderRow:
    """单个参赛者的成绩行（指标口径与 compare/press 完全一致）。"""

    name: str
    version: str = "0.0.0"
    capabilities: list[str] = field(default_factory=list)
    total: int = 0
    passed: int = 0
    errors: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    actual_qps: float = 0.0
    asserted: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float | None = None
    score: float = 0.0
    score_raw: float = 0.0
    score_cap: float = 100.0
    assertion_tier: str = "none"
    quality_claimed: bool = False
    rank: int = 0
    notes: list[str] = field(default_factory=list)
    #: 一致性：逐题断言结果全稳=1.0；抖动题占比越高越低（需 repeat>1 才有值）
    consistency: float | None = None
    #: 校准报告（仅在智能体自报 confidence 时才有）：accuracy/ece/confidence_gap
    trust: dict[str, Any] | None = None

    @property
    def pass_rate(self) -> float:
        return round(self.passed / self.total, 4) if self.total else 0.0

    @property
    def error_rate(self) -> float:
        return round(self.errors / self.total, 4) if self.total else 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def _pct(self, p: float) -> float:
        if not self.latencies_ms:
            return 0.0
        s = sorted(float(x) for x in self.latencies_ms)
        k = (len(s) - 1) * p
        lo = int(k)
        hi = min(lo + 1, len(s) - 1)
        return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 2)

    @property
    def mean_ms(self) -> float:
        return (round(sum(self.latencies_ms) / len(self.latencies_ms), 2)
                if self.latencies_ms else 0.0)

    @property
    def p50_ms(self) -> float:
        return self._pct(0.50)

    @property
    def p95_ms(self) -> float:
        return self._pct(0.95)

    def to_dict(self) -> dict[str, Any]:
        out = {"rank": self.rank, "name": self.name, "version": self.version,
                "capabilities": self.capabilities, "score": self.score,
                "score_raw": self.score_raw, "score_cap": self.score_cap,
                "assertion_tier": self.assertion_tier,
                "quality_claimed": self.quality_claimed,
                "pass_rate": self.pass_rate if self.asserted else None,
                "error_rate": self.error_rate, "actual_qps": self.actual_qps,
                "mean_ms": self.mean_ms, "p50_ms": self.p50_ms, "p95_ms": self.p95_ms,
                "total": self.total, "passed": self.passed, "errors": self.errors,
                "total_tokens": self.total_tokens, "cost": self.cost,
                "asserted": self.asserted, "notes": self.notes}
        # 新指标只在真实采集到时出现，旧榜的键集合保持不变
        if self.consistency is not None:
            out["consistency"] = self.consistency
        if self.trust is not None:
            out["trust"] = self.trust
        return out


def _score(pass_rate: float, lat_score: float, error_rate: float, asserted: bool) -> float:
    """透明打分：有断言看准确率；错误率作**平方惩罚**（全错即 0 分，不能靠"崩得快"得分）。

    - 有断言：base = 0.5×通过率 + 0.3×延迟分 + 0.2
    - 无断言：base = 0.5 + 0.5×延迟分（稳 5 快 5；没断言就不假装有通过率）
    - 终值：100 × base × (1−错误率)²
    """
    if asserted:
        base = 0.5 * pass_rate + 0.3 * lat_score + 0.2
    else:
        base = 0.5 + 0.5 * lat_score
    return round(100.0 * base * max(0.0, 1.0 - error_rate) ** 2, 2)


# --------------------------------------------------------------------------
# 排行榜
# --------------------------------------------------------------------------
class Leaderboard:
    """多后端同题跑分：add() 收集参赛者，run() 统一压测，导榜。"""

    def __init__(self, questions: Iterable[str] | None = None, *,
                 expect: dict[str, Any] | None = None,
                 qps: float = 20.0, duration: float | None = 3.0,
                 concurrency: int = 1, warmup: int = 1,
                 repeat: int = 1,
                 expect_by_question: dict[str, dict[str, Any]] | None = None) -> None:
        # 注意：不能用 `questions or DEFAULT_QUESTIONS`——空列表是 falsy，会被静默换成默认题集
        self.questions = [str(q) for q in
                          (DEFAULT_QUESTIONS if questions is None else questions)]
        if not self.questions:
            raise ValueError("题集不能为空（传 None 表示用内置 5 题）")
        if qps <= 0:
            raise ValueError("qps 必须 > 0（不想限速就填大值，例如 1000）")
        self.expect = dict(expect) if expect else None
        # 逐题断言：题干 -> 该题专属 expect；未命中的题回落到全局 expect
        self.expect_by_question = ({str(k): dict(v)
                                    for k, v in (expect_by_question or {}).items()}
                                   if expect_by_question else None)
        if self.expect_by_question:
            stray = [q for q in self.expect_by_question if q not in self.questions]
            if stray:
                raise ValueError("逐题断言的题干不在题集里：%r" % (stray[:3],))
        # 断言强度决定分数上限与「能不能宣称质量」，在构造时就固定，避免中途被改。
        # 强度取全局与逐题断言的并集：只要有一处用了强断言，就不能按"无断言"封顶。
        _merged: dict[str, Any] = dict(self.expect or {})
        for _exp in (self.expect_by_question or {}).values():
            _merged.update(_exp)
        self.coverage: Coverage = classify(_merged or None)
        self.qps = float(qps)
        self.duration = duration
        self.concurrency = int(concurrency)
        self.warmup = int(warmup)
        if repeat < 1:
            raise ValueError("repeat 必须 >= 1")
        self.repeat = int(repeat)

        self._agents: list[tuple[str, Any, list[str]]] = []
        self.rows: list[LeaderRow] = []
        self.started_at: str | None = None
        self.finished_at: str | None = None

    @property
    def asserted(self) -> bool:
        """这套跑分到底有没有判据：全局或有逐题，任一存在即为有断言。"""
        return bool(self.expect or self.expect_by_question)

    # ---- 参赛者 ----
    def add(self, target: Any, *, name: str | None = None,
            capabilities: Iterable[str] | None = None) -> "Leaderboard":
        """加入一个参赛者：ALP 服务地址（http/https）、Agent、callable 或适配器名。"""
        agent, caps = self._resolve(target, name, capabilities)
        # 传了 name 就必须用这个名字当榜上的标签：以前固定取 agent.name，
        # 于是 add(agent, name="微调后") 会被静默忽略，微调对比时两行同名分不清。
        self._agents.append((name or agent.name, agent, caps))
        return self

    def _resolve(self, target: Any, name: str | None,
                 capabilities: Iterable[str] | None) -> tuple[Any, list[str]]:
        from .agent import load

        caps = list(capabilities or [])
        if isinstance(target, str) and target.startswith(("http://", "https://")):
            from .protocol import load_agent
            manifest = _fetch_manifest(target)
            agent = load_agent(target, name=name or manifest.get("name"))
            if not caps:
                caps = list(manifest.get("capabilities") or [])
            return agent, caps
        agent = load(target, **({"name": name} if name else {}))
        return agent, caps

    def _attach_trust(self, row: LeaderRow, reps: list[Any]) -> None:
        """挂上一致性与校准两个新指标；取不到真实数据时保持 None。

        一致性口径与 suite._merge_attempts 的 flaky 一致：同一题多次结果
        （True/False）出现分歧即为不稳定；consistency = 1 - 抖动题占比。
        校准直接复用 bench.trust_report 的 ECE，不重写公式。
        """
        if self.repeat > 1 and self.asserted:
            first = list(reps[0].pass_flags)
            n = min(len(first), *(len(r.pass_flags) for r in reps))
            if n:
                unstable = sum(
                    1 for i in range(n)
                    if len({bool(r.pass_flags[i]) for r in reps}) > 1
                )
                row.consistency = round(1.0 - unstable / n, 4)
        confs = [c for r in reps for c in r.confidences]
        flags = [bool(f) for r in reps for f in r.pass_flags]
        # 只有「每题都自报置信度」才做校准：把「通过断言」当正类，
        # 置信度应当预测自己会通过；accuracy 即通过率，ECE 衡量两者落差。
        if confs and self.asserted and len(flags) == len(confs):
            from .bench import trust_report
            row.trust = trust_report(
                predictions=["1" if f else "0" for f in flags],
                labels=["1"] * len(flags), confidences=confs)

    # ---- 跑分 ----
    def run(self, *, quiet: bool = True) -> "Leaderboard":
        """对每个参赛者跑同一套题（同一限速），算分并排名。"""
        from .press import press

        if not self._agents:
            raise ValueError("还没有参赛者，先 add() 几个")
        self.started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        rows: list[LeaderRow] = []
        for label, agent, caps in self._agents:
            reps = [press(agent, self.questions, qps=self.qps, duration=self.duration,
                          concurrency=self.concurrency, expect=self.expect,
                          expect_by_question=self.expect_by_question,
                          warmup=self.warmup) for _ in range(self.repeat)]
            rep = reps[0]  # 分数/延迟仍取首轮，保证 repeat=1 时行为完全一致
            row = LeaderRow(name=label, version=getattr(agent, "version", "0.0.0"),
                            capabilities=caps, total=rep.total, passed=rep.passed,
                            errors=rep.errors, latencies_ms=list(rep.latencies_ms),
                            actual_qps=rep.actual_qps, asserted=self.asserted,
                            input_tokens=rep.total_input_tokens,
                            output_tokens=rep.total_output_tokens,
                            cost=rep.total_cost, notes=list(rep.notes))
            self._attach_trust(row, reps)
            rows.append(row)
            if not quiet:
                print("  · %-24s qps=%.2f p95=%.1fms err=%.1f%%"
                      % (label, row.actual_qps, row.p95_ms, row.error_rate * 100))

        p95s = [r.p95_ms for r in rows]
        lo, hi = (min(p95s), max(p95s)) if p95s else (0.0, 0.0)
        span = hi - lo
        # 噪声容差：亚毫秒或 5% 以内的差异属调度抖动，全记同一档，别让抖动决定名次
        tolerance = max(1.0, 0.05 * hi)
        tied = span <= tolerance
        for r in rows:
            # min-max 归一化：最快者 1 分、最慢者 0 分；全场同速/差异在噪声内一律记 1 分
            lat_score = 1.0 if tied else max(0.0, (hi - r.p95_ms) / span)
            raw = _score(r.pass_rate, lat_score, r.error_rate, r.asserted)
            r.score_raw = raw
            r.score_cap = self.coverage.cap
            r.assertion_tier = self.coverage.tier
            r.quality_claimed = self.coverage.quality_claimed
            # 证据不足就不给满分：封顶限制的是结论强度，不是惩罚被测者
            if r.asserted and r.passed == 0:
                # 有断言却一条没过：这不是「慢一点的正确」，是「没有可测出来的价值」。
                # 旧公式在这里会给出 ~50 分（0.2 保底 + 0.3 延迟分），
                # 于是一个满口编造但飞快的智能体，靠速度就能压过答对但慢的智能体。
                r.score = 0.0
                r.notes.append("断言通过率为 0：分数记 0（速度不能替代正确性）")
            else:
                r.score = round(min(raw, self.coverage.cap), 2)
            if r.score < raw - 1e-9 and not (r.asserted and r.passed == 0):
                r.notes.append("断言强度=%s，得分由 %.2f 封顶至 %.2f"
                               % (self.coverage.tier, raw, r.score))
                if self.coverage.tier == "weak":
                    r.notes.append("弱断言不检查内容出处：幻觉型同样可通过，本分不代表答案正确")
                elif (self.coverage.tier == "medium" and self.coverage.counted
                      and not self.coverage.verifiable):
                    r.notes.append("只有计数型证据（引用条数/调用次数）：伪造引用与错参数同样"
                                   "通过，本分不代表出处正确")

        rows.sort(key=lambda r: (-r.score, r.p95_ms, r.name))
        for i, r in enumerate(rows, 1):
            r.rank = i
        self.rows = rows
        self.finished_at = time.strftime("%Y-%m-%d %H:%M:%S")
        return self

    # ---- 结果 ----
    @property
    def winner(self) -> LeaderRow | None:
        return self.rows[0] if self.rows else None

    def to_dict(self) -> dict[str, Any]:
        base_formula = ("100*(0.5*pass_rate + 0.3*latency + 0.2)*(1-error_rate)^2" if self.asserted
                        else "100*(0.5 + 0.5*latency)*(1-error_rate)^2")
        return {"protocol": "alp/1",
                "questions": self.questions,
                "qps": self.qps, "duration": self.duration,
                "concurrency": self.concurrency,
                "warmup": self.warmup,
                "expect": self.expect,
                "assertions": self.coverage.to_dict(),
                "started_at": self.started_at, "finished_at": self.finished_at,
                "scoring": base_formula + "；断言强度=%s，得分封顶 %.0f"
                           % (self.coverage.tier, self.coverage.cap),
                "rows": [r.to_dict() for r in self.rows]}

    def _md_coverage(self) -> list[str]:
        """断言强度不足时，榜首要加一段「这分不等于质量」的说明。"""
        if self.coverage.quality_claimed:
            return []
        return ["> ⚠ **%s** —— %s" % (self.coverage.label, self.coverage.verdict), ">",
                "> %s（本题集得分封顶 %.0f 分）"
                % (self.coverage.advice, self.coverage.cap), ""]

    def _md_table(self) -> list[str]:
        with_token = any(r.total_tokens for r in self.rows)
        L = ["| # | 智能体 | 版本 | 得分 | 通过率 | 实际QPS | 平均/P50/P95 (ms) | 错误率 |"
             + (" Token |" if with_token else ""),
             "|---|---|---|---|---|---|---|---|" + ("---|" if with_token else "")]
        for r in self.rows:
            pr = ("%.1f%%" % (r.pass_rate * 100)) if r.asserted else "-"
            line = ("| %d | %s | %s | **%.2f** | %s | %.2f | %.1f / %.1f / %.1f | %.1f%% |"
                    % (r.rank, r.name, r.version, r.score, pr, r.actual_qps,
                       r.mean_ms, r.p50_ms, r.p95_ms, r.error_rate * 100))
            if with_token:
                line += " %d |" % r.total_tokens
            L.append(line)
        return L

    def _md_tie(self, w: LeaderRow) -> list[str]:
        """封顶会让多人同分：名次只剩延迟差别，必须写明。"""
        tied = [r for r in self.rows if abs(r.score - w.score) < 1e-9]
        if len(tied) <= 1 or w.score < self.coverage.cap - 1e-9:
            return []
        shown = "、".join(r.name for r in tied[:6])
        if len(tied) > 6:
            shown += " 等 %d 人" % len(tied)
        return ["", "> 并列说明：%d 名参赛者同时触及封顶 %.0f 分（%s）。封顶抹平了原始分差异，"
                    "**名次仅由延迟决定，不代表这些智能体质量相同**。"
                % (len(tied), w.score, shown)]

    def _perf_note(self) -> str:
        """未宣称质量时，说明「差在哪、怎么补」。"""
        if self.coverage.tier in ("weak", "none"):
            return ("> 注意：这是**性能榜首，不是质量榜首**。当前断言只看「答了没、错没错」，"
                    "一个自信编造的智能体同样能拿这个位置。要做质量结论，请加可核验证据："
                    "`citation_contains`（引用指到具体文档）或 `tool_arg`（参数精确匹配）。")
        return ("> 注意：这是**性能榜首，不是质量榜首**。当前只有计数型证据"
                "（带了引用/调了工具），伪造引用与错参数同样能通过。"
                "要做质量结论，请补 `citation_contains` 或 `tool_arg`。")

    def _md_winner(self, w: LeaderRow) -> list[str]:
        pr = "" if not w.asserted else "，通过率 %.1f%%" % (w.pass_rate * 100)
        L = ["", "%s：**%s**（得分 %.2f，P95 %.1f ms%s）"
             % ("🏆 质量榜首" if self.coverage.quality_claimed else "🏆 性能榜首",
                w.name, w.score, w.p95_ms, pr)]
        if w.asserted and w.pass_rate == 0.0:
            L += ["", "> 全员都没有通过断言：榜首只是相对最优，不代表达标。"]
        if not self.coverage.quality_claimed:
            L += ["", self._perf_note()]
        return L

    def _md_scoring(self) -> list[str]:
        formula = ("100×(0.5×通过率 + 0.3×延迟分 + 0.2)×(1−错误率)²" if self.asserted
                   else "100×(0.5 + 0.5×延迟分)×(1−错误率)²（本场未设断言，不计算通过率）")
        zero = "；有断言且通过率为 0 直接记 0 分" if self.asserted else ""
        return ["", "> 打分：%s；错误率作平方惩罚（全错即 0 分）%s，延迟分为 min-max 归一化"
                    "（最快 1 分、最慢 0 分，亚毫秒差异视为噪声不计分差）；"
                    "最终得分按断言强度封顶（%s → %.0f 分）。"
                % (formula, zero, self.coverage.tier, self.coverage.cap)]

    def to_markdown(self) -> str:
        if not self.rows:
            return "排行榜：还没有成绩（先 run()）"
        L = ["# 智能体排行榜 · %d 位参赛 · %d 道题"
             % (len(self.rows), len(self.questions)), ""]
        L += self._md_coverage()
        L += self._md_table()
        w = self.winner
        if w:
            L += self._md_tie(w)
            L += self._md_winner(w)
            L += self._md_scoring()
        return "\n".join(L)

    def to_html(self, title: str | None = None) -> str:
        if not self.rows:
            raise ValueError("还没有成绩，先 run()")
        rows = []
        for r in self.rows:
            pr = r.pass_rate if r.asserted else None
            rows.append([
                esc_rank(r.rank), _report.esc(r.name), _report.esc(r.version),
                "<b>%.2f</b>" % r.score,
                _report._bar(pr or 0.0, ("%.1f%%" % (pr * 100)) if pr is not None else "-",
                             tone=_report._tone(pr)),
                _report._num(r.actual_qps, 2),
                "%s / %s / %s" % (_report._num(r.mean_ms, 1), _report._num(r.p50_ms, 1),
                                  _report._num(r.p95_ms, 1)),
                _report._num(r.error_rate * 100, 1) + " %",
            ])
        headers = ["#", "智能体", "版本", "得分", "通过率", "实际 QPS", "平均/P50/P95 (ms)", "错误率"]
        cards = [("参赛数", str(len(self.rows))), ("题数", str(len(self.questions))),
                 ("目标 QPS", "%.0f" % self.qps),
                 ("限速时长", ("%.1f s" % self.duration) if self.duration else "按题量")]
        w = self.winner
        head = _report._cards(cards)
        table = _report._table(headers, rows, num_cols={0, 3, 5, 7})
        warn = ""
        if not self.coverage.quality_claimed:
            warn = ('<div class="warn" style="margin:12px 0;padding:10px 14px;'
                    'border-left:4px solid #d97706;background:#fffbeb;color:#7c2d12;'
                    'border-radius:6px;font-size:13px;line-height:1.6">'
                    '⚠ <b>%s</b> —— %s<br>%s（本题集得分封顶 %.0f 分）</div>'
                    % (_report.esc(self.coverage.label), _report.esc(self.coverage.verdict),
                       _report.esc(self.coverage.advice), self.coverage.cap))
        win = ""
        if w:
            tie = ""
            tied_rows = [r for r in self.rows if abs(r.score - w.score) < 1e-9]
            if len(tied_rows) > 1 and w.score >= self.coverage.cap - 1e-9:
                tie = ('<div class="warn" style="margin:12px 0;padding:10px 14px;'
                       'border-left:4px solid #d97706;background:#fffbeb;color:#7c2d12;'
                       'border-radius:6px;font-size:13px">%d 名参赛者并列 %.0f 分（封顶所致），'
                       '名次仅由延迟决定，<b>不代表质量相同</b>。</div>'
                       % (len(tied_rows), w.score))
            win = tie + ('<div class="winner">%s：<b>%s</b>（得分 %.2f，P95 %.1f ms%s）</div>'
                         % ("🏆 质量榜首" if self.coverage.quality_claimed else "🏆 性能榜首",
                            _report.esc(w.name), w.score, w.p95_ms,
                            "" if not w.asserted else "，通过率 %.1f%%" % (w.pass_rate * 100)))
        caps = [s for s in (head, warn, table, win) if s]
        note = ("打分：100×(0.5×通过率 + 0.3×延迟分 + 0.2)×(1−错误率)²" if self.asserted
                else "打分：100×(0.5 + 0.5×延迟分)×(1−错误率)²（本场未设断言，不计算通过率）")
        return _report._page(title or "智能体排行榜",
                             "%d 位参赛 · %d 道题 · 目标 %g QPS" % (
                                 len(self.rows), len(self.questions), self.qps),
                             caps, footer_note=note + "；错误率作平方惩罚（全错即 0 分），"
                             "延迟分为 min-max 归一化（最快 1 分、最慢 0 分，亚毫秒差异视为噪声不计分差）；"
                             "最终得分按断言强度封顶（%s → %.0f 分）。"
                             % (self.coverage.tier, self.coverage.cap))

    def save(self, path: str | Path, title: str | None = None) -> Path:
        """按扩展名导出：.html → 榜单页；.json → 机器可读；.md → Markdown。"""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        suffix = p.suffix.lower()
        if suffix in (".html", ".htm"):
            p.write_text(self.to_html(title), encoding="utf-8")
        elif suffix == ".json":
            p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                         encoding="utf-8")
        elif suffix in (".md", ".markdown"):
            p.write_text(self.to_markdown() + "\n", encoding="utf-8")
        else:
            raise ValueError("不支持的导出格式：%s（用 .html / .json / .md）" % suffix)
        return p

    def report(self) -> "Leaderboard":
        print(self.to_markdown())
        return self


def esc_rank(rank: int) -> str:
    """前三名加奖牌，其余显示数字（榜单要有点仪式感）。"""
    return {1: "🥇", 2: "🥈", 3: "🥉"}.get(rank, str(rank))


def _fetch_manifest(endpoint: str, timeout: float = 5.0) -> dict[str, Any]:
    """尽力取 /manifest（拿名字与能力）；取不到不报错，用默认值兜底。"""
    base = endpoint.rstrip("/")
    try:
        with urllib.request.urlopen(base + "/manifest", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def leaderboard(*targets: Any, questions: Iterable[str] | None = None,
                **kw: Any) -> Leaderboard:
    """一行式入口：`leaderboard(url1, url2, questions=[...]).run()`。"""
    board = Leaderboard(questions, **kw)
    for t in targets:
        board.add(t)
    return board
