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

from .agent import ASSERT_NAMES, Agent, Answer, load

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

    def _extra_cols(self) -> tuple[bool, bool]:
        return (any(r.total_tokens for r in self.rows),
                any(r.cost is not None for r in self.rows))

    @staticmethod
    def _extra_head(has_tokens: bool, has_cost: bool) -> str:
        """可选列（token / 成本）的表头片段，按需出现。"""
        return ((" token 消耗 |" if has_tokens else "")
                + (" 成本(¥) |" if has_cost else ""))

    @staticmethod
    def _extra_cells(r: CompareRow, has_tokens: bool, has_cost: bool) -> str:
        """可选列的单元格，与 _extra_head 一一对应。"""
        out = ""
        if has_tokens:
            out += " %d |" % r.total_tokens
        if has_cost:
            out += " %.4f |" % (r.cost if r.cost is not None else 0.0)
        return out

    def _md_table(self, head: str, base_cols: int) -> list[str]:
        """返回「表头 + 分隔行」两行，可选列自动补齐列数。"""
        has_tokens, has_cost = self._extra_cols()
        n_cols = base_cols + int(has_tokens) + int(has_cost)
        return [head + self._extra_head(has_tokens, has_cost), "|---|" * n_cols]

    def _md_press(self) -> str:
        L = ["# 框架压测对比 · %d 后端 × %d 题" % (len(self.rows), self.n_questions), ""]
        head = "| 后端 | 版本 | 请求数 | 实际QPS | 平均/P50/P95 延迟(ms) | 错误率 | 通过率 |"
        L += self._md_table(head, base_cols=7)
        has_tokens, has_cost = self._extra_cols()
        for r in self.rows:
            pr = ("%.1f%% (%d/%d)" % (r.pass_rate * 100, r.passed, r.total)
                  if r.asserted else "-")
            L.append("| %s | %s | %d | %.2f | %.1f / %.1f / %.1f | %.1f%% | %s |%s" % (
                r.name, r.version, r.total, r.actual_qps,
                r.mean_ms, r.p50_ms, r.p95_ms, r.error_rate * 100, pr,
                self._extra_cells(r, has_tokens, has_cost)))
        w = self.winner
        if w:
            L += ["", "🏆 胜出：**%s**（实际 QPS %.2f，平均延迟 %.1f ms）"
                  % (w.name, w.actual_qps, w.mean_ms)]
        for r in self.rows:
            if r.notes:
                L += ["", "> %s：%s" % (r.name, "；".join(r.notes))]
        return "\n".join(L)

    def _md_serial(self) -> str:
        L = ["# 框架对比报告 · %d 后端 × %d 题（repeat=%d）" %
             (len(self.rows), self.n_questions, self.repeat), ""]
        head = "| 后端 | 版本 | 通过率 | 平均/P50/P95 延迟(ms) | 错误率 |"
        L += self._md_table(head, base_cols=5)
        has_tokens, has_cost = self._extra_cols()
        for r in self.rows:
            L.append("| %s | %s | %.1f%% (%d/%d) | %.1f / %.1f / %.1f | %.1f%% |%s" % (
                r.name, r.version, r.pass_rate * 100, r.passed, r.total,
                r.mean_ms, r.p50_ms, r.p95_ms, r.error_rate * 100,
                self._extra_cells(r, has_tokens, has_cost)))
        w = self.winner
        if w:
            L += ["", "🏆 胜出：**%s**（通过率 %.1f%%，平均延迟 %.1f ms）" %
                  (w.name, w.pass_rate * 100, w.mean_ms)]
        return "\n".join(L)

    def to_markdown(self) -> str:
        return self._md_press() if self.mode == "press" else self._md_serial()

    def report(self) -> "CompareReport":
        print(self.to_markdown())
        return self


def _build_qset(suite: Any | None, questions: Iterable[Any] | None,
                expect: dict[str, Any] | None) -> list[tuple[str, dict[str, Any]]]:
    """把 suite / questions 统一成 [(question, per-question expectations)]。"""
    if suite is not None:
        return [(c.input, {k: v for k, v in c.expect.items() if k in _ANSWER_NAMES})
                for c in suite]
    if questions is None:
        raise ValueError("compare 需要 questions 或 suite 之一")
    qset: list[tuple[str, dict[str, Any]]] = []
    for item in list(questions):
        pair = (isinstance(item, (tuple, list)) and len(item) == 2
                and isinstance(item[1], dict))
        if pair:
            qset.append((str(item[0]), item[1]))
        else:
            qset.append((str(item), dict(expect or {})))
    return qset


def _press_one(agent: Agent, label: str, qstrings: list[str], *, qps: float,
               duration: float | None, concurrency: int,
               expect: dict[str, Any] | None) -> CompareRow:
    """对一个后端施加目标 QPS 的压力，压成一行对比指标。"""
    from .press import press as _press
    rep = _press(agent, qstrings, qps=qps, duration=duration,
                 concurrency=concurrency, expect=expect)
    return CompareRow(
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
    )


def _serial_one(agent: Agent, label: str,
                qset: list[tuple[str, dict[str, Any]]], repeat: int) -> CompareRow:
    """串行跑完整个题集（每题 repeat 次），累计一行对比指标。"""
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
    return row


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
    names = list(labels) if labels is not None else [a.name for a in agents]
    if len(names) != len(agents):
        raise ValueError("labels 数量必须与后端数量一致")
    qset = _build_qset(suite, questions, expect)

    if mode == "press":
        qstrings = [q for q, _ in qset]
        rows = [_press_one(a, n, qstrings, qps=qps, duration=duration,
                           concurrency=concurrency, expect=expect)
                for a, n in zip(agents, names)]
        return CompareReport(rows=rows, n_questions=len(qset), repeat=1, mode="press")

    rows = [_serial_one(a, n, qset, repeat) for a, n in zip(agents, names)]
    return CompareReport(rows=rows, n_questions=len(qset), repeat=repeat)
