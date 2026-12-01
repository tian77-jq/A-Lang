"""框架对比测试（compare）—— 同一套题，一键换成不同后端跑，横向对比。

这是「换框架对比测试」的原型（v0.8 第一块砖）：
把 LangGraph / LlamaIndex / 自研框架等任意后端包成 Agent，用同一套题各跑一遍，
对比通过率 / 延迟 / 错误率，输出可读的对比报告 + 胜出结论。

    from alang import compare

    cmp = compare(
        agent_langgraph,
        agent_llamaindex,
        labels=["LangGraph", "LlamaIndex"],
        questions=[("银川住哪", {"decision": "ANSWER", "no_error": True}),
                   ("预算多少", {"decision": "ANSWER"})],
    )
    cmp.report()           # 打印对比表
    cmp.to_markdown()      # 返回 markdown 字符串
    cmp.winner             # 胜出后端（按通过率，平局按延迟）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .agent import ASSERT_NAMES, Answer, load

# Answer 断言名集合（复用 verify_answer 的公开断言契约，含普通 + 工具断言，避免硬编码漂移）
_ANSWER_NAMES = frozenset(ASSERT_NAMES)


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 2)


@dataclass
class CompareRow:
    """单个后端的对比指标。

    串行对比（mode="serial"）填充 total/passed/errors/latencies/token/cost；
    并发压测对比（mode="press"）额外填充 actual_qps/duration_s/notes，
    asserted=False 表示未做断言判分、pass_rate 无意义（此时以 QPS/延迟决胜负）。
    """
    name: str
    version: str
    total: int = 0
    passed: int = 0
    errors: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float | None = None
    actual_qps: float = 0.0
    duration_s: float | None = None
    notes: list[str] = field(default_factory=list)
    asserted: bool = True

    @property
    def pass_rate(self) -> float:
        return round(self.passed / self.total, 4) if self.total else 0.0

    @property
    def error_rate(self) -> float:
        return round(self.errors / self.total, 4) if self.total else 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def mean_ms(self) -> float:
        return (round(sum(self.latencies_ms) / len(self.latencies_ms), 2)
                if self.latencies_ms else 0.0)

    @property
    def p50_ms(self) -> float:
        return _pct(self.latencies_ms, 0.50)

    @property
    def p95_ms(self) -> float:
        return _pct(self.latencies_ms, 0.95)


@dataclass
class CompareReport:
    """框架对比报告。"""
    rows: list[CompareRow]
    n_questions: int
    repeat: int
    mode: str = "serial"

    @property
    def winner(self) -> CompareRow | None:
        if not self.rows:
            return None
        if self.mode == "press":
            # 压测对比：有断言先看通过率，再看吞吐（QPS），最后看延迟
            return max(self.rows, key=lambda r: (r.pass_rate, r.actual_qps, -r.mean_ms))
        # 串行对比：通过率降序；平局按平均延迟升序（更快者胜）
        return max(self.rows, key=lambda r: (r.pass_rate, -r.mean_ms))

    def to_markdown(self) -> str:
        has_tokens = any(r.total_tokens for r in self.rows)
        has_cost = any(r.cost is not None for r in self.rows)
        if self.mode == "press":
            L = ["# 框架压测对比 · %d 后端 × %d 题" % (len(self.rows), self.n_questions), ""]
            L.append("| 后端 | 版本 | 请求数 | 实际QPS | 平均/P50/P95 延迟(ms) | 错误率 | 通过率 |" +
                     (" token 消耗 |" if has_tokens else "") +
                     (" 成本(¥) |" if has_cost else ""))
            L.append("|---|---|---|---|---|---|---|" +
                     ("---|" if has_tokens else "") +
                     ("---|" if has_cost else ""))
            for r in self.rows:
                pr = ("%.1f%% (%d/%d)" % (r.pass_rate * 100, r.passed, r.total)
                      if r.asserted else "-")
                row = ("| %s | %s | %d | %.2f | %.1f / %.1f / %.1f | %.1f%% | %s |" % (
                    r.name, r.version, r.total, r.actual_qps,
                    r.mean_ms, r.p50_ms, r.p95_ms, r.error_rate * 100, pr))
                if has_tokens:
                    row += " %d |" % r.total_tokens
                if has_cost:
                    row += " %.4f |" % (r.cost if r.cost is not None else 0.0)
                L.append(row)
            w = self.winner
            if w:
                L.append("")
                L.append("🏆 胜出：**%s**（实际 QPS %.2f，平均延迟 %.1f ms）" %
                         (w.name, w.actual_qps, w.mean_ms))
            for r in self.rows:
                if r.notes:
                    L.append("")
                    L.append("> %s：%s" % (r.name, "；".join(r.notes)))
            return "\n".join(L)

        L = ["# 框架对比报告 · %d 后端 × %d 题（repeat=%d）" %
             (len(self.rows), self.n_questions, self.repeat), ""]
        L.append("| 后端 | 版本 | 通过率 | 平均/P50/P95 延迟(ms) | 错误率 |" +
                 (" token 消耗 |" if has_tokens else "") +
                 (" 成本(¥) |" if has_cost else ""))
        L.append("|---|---|---|---|---|" +
                 ("---|" if has_tokens else "") +
                 ("---|" if has_cost else ""))
        for r in self.rows:
            row = ("| %s | %s | %.1f%% (%d/%d) | %.1f / %.1f / %.1f | %.1f%% |" % (
                r.name, r.version, r.pass_rate * 100, r.passed, r.total,
                r.mean_ms, r.p50_ms, r.p95_ms, r.error_rate * 100))
            if has_tokens:
                row += " %d |" % r.total_tokens
            if has_cost:
                row += " %.4f |" % (r.cost if r.cost is not None else 0.0)
            L.append(row)
        w = self.winner
        if w:
            L.append("")
            L.append("🏆 胜出：**%s**（通过率 %.1f%%，平均延迟 %.1f ms）" %
                     (w.name, w.pass_rate * 100, w.mean_ms))
        return "\n".join(L)

    def report(self) -> "CompareReport":
        print(self.to_markdown())
        return self


def compare(*specs: Any,
            questions: Iterable[Any] | None = None,
            suite: Any | None = None,
            expect: dict[str, Any] | None = None,
            labels: Iterable[str] | None = None,
            repeat: int = 1,
            quiet: bool = False,
            mode: str = "serial",
            qps: float = 1.0,
            duration: float | None = None,
            concurrency: int = 1) -> CompareReport:
    """同一套题，对 2+ 个后端各跑一遍，横向对比通过率 / 延迟 / 错误率。

    - specs: 任意 load() 可识别的后端（Agent / callable / mock / dict / 适配器名）
    - questions: list[str]（只测延迟/错误）或 list[tuple[str, dict]]（带 per-question 断言）
    - suite: 可选 SuiteBuilder，用其 cases 作为题集（input + Answer 断言）
    - expect: 全局默认断言（对无 per-question 断言的题生效）
    - labels: 每个后端的显示名（覆盖 agent.name）
    - repeat: 每道题重复次数（测稳定性，仅 mode="serial" 生效）

    mode 取值：
    - "serial"（默认）：串行逐个调用，保证延迟对比公平（repeat 生效）。
    - "press"：复用 press() 对每个后端施加目标 QPS 的并发压力，横向对比
      实际吞吐 / 延迟 / 错误率（qps / duration / concurrency 生效；repeat 被忽略；
      断言只取全局 expect，per-question 断言在压测轮转下不适用）。
    """
    if mode not in ("serial", "press"):
        raise ValueError("mode 必须是 'serial' 或 'press'")
    agents = [load(s) for s in specs]
    if len(agents) < 2:
        raise ValueError("compare 需要至少 2 个后端")
    if repeat < 1:
        raise ValueError("repeat 必须 >= 1")

    labels = list(labels) if labels is not None else [a.name for a in agents]
    if len(labels) != len(agents):
        raise ValueError("labels 数量必须与后端数量一致")

    # 构建题集 list[(question, expect_dict)]
    qset: list[tuple[str, dict[str, Any]]] = []
    if suite is not None:
        for c in suite:
            qset.append((c.input,
                         {k: v for k, v in c.expect.items() if k in _ANSWER_NAMES}))
    elif questions is not None:
        qs = list(questions)
        for item in qs:
            if (isinstance(item, (tuple, list)) and len(item) == 2
                    and isinstance(item[1], dict)):
                qset.append((str(item[0]), item[1]))
            else:
                qset.append((str(item), dict(expect or {})))
    else:
        raise ValueError("compare 需要 questions 或 suite 之一")

    # 并发压测对比：复用 press()，一轮令牌桶限速下测吞吐/延迟/错误率
    if mode == "press":
        from .press import press as _press
        qstrings = [q for q, _ in qset]
        rows: list[CompareRow] = []
        for agent, label in zip(agents, labels):
            rep = _press(agent, qstrings, qps=qps, duration=duration,
                         concurrency=concurrency, expect=expect)
            rows.append(CompareRow(
                name=label, version=agent.version,
                total=rep.total, passed=rep.passed, errors=rep.errors,
                latencies_ms=rep.latencies_ms,
                input_tokens=rep.total_input_tokens,
                output_tokens=rep.total_output_tokens,
                cost=rep.total_cost,
                actual_qps=rep.actual_qps,
                duration_s=rep.duration_s,
                notes=rep.notes,
                asserted=bool(expect),
            ))
        return CompareReport(rows=rows, n_questions=len(qset),
                             repeat=1, mode="press")

    rows = []
    for agent, label in zip(agents, labels):
        row = CompareRow(name=label, version=agent.version)
        for q, exp in qset:
            for _ in range(repeat):
                ans: Answer = agent(q)
                row.total += 1
                if ans.error:
                    row.errors += 1
                if ans.latency_ms is not None:
                    row.latencies_ms.append(float(ans.latency_ms))
                row.input_tokens += ans.input_tokens or 0
                row.output_tokens += ans.output_tokens or 0
                if ans.cost is not None:
                    row.cost = (row.cost or 0.0) + ans.cost
                if exp and not ans.verify(**exp)["passed"]:
                    continue            # 判分未通过，不计入 passed
                row.passed += 1
        if row.cost is not None:
            row.cost = round(row.cost, 6)
        rows.append(row)

    return CompareReport(rows=rows, n_questions=len(qset), repeat=repeat)
