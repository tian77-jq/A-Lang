"""压测算子 —— 对应「高压 / QPS / 延迟」诉求。

    rep = press(agent, ["A", "B", "C"], qps=100, duration=60, expect={"no_error": True})
    rep.report()

要点（诚实边界）：
- 限速用令牌桶精确定速（rate=qps），初始突发容量默认 = max(1, concurrency)。
- 并发护栏：concurrency>1 且后端非线程安全（agent.thread_safe=False）时，调用自动降级为串行。
- 压测会把每条请求的延迟与错误落入 span，供排错模型定位。
"""
from __future__ import annotations

import concurrent.futures
import os
import threading
import time
from collections import namedtuple
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .agent import Agent
from .trace import tracer

#: 一次请求的原始记录。用具名元组而非裸三元组，是为了给失败明细留题干字段，
#: 同时保持按下标访问（r[0]/r[1]/r[2]）的旧代码不变。
_Call = namedtuple("_Call", "lat err ans question")

#: 报告里最多保留多少条失败样例；超出只计数不落明细，避免 HTML 被刷爆。
MAX_FAILURES = 20


@dataclass
class PressReport:
    agent: str
    total: int
    duration_s: float
    actual_qps: float
    errors: int
    latencies_ms: list[float]
    pass_rate: float | None = None
    passed: int = 0
    notes: list[str] = field(default_factory=list)
    diagnosis: Any = None
    fault_stats: Any = None
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost: float | None = None
    ttft_ms: list[float] = field(default_factory=list)
    #: 逐题断言结果 True/False（只在 expect 非空时填）；一致性与校准的数据源
    pass_flags: list[bool] = field(default_factory=list)
    #: 逐题自报置信度（Answer.confidence 非 None 的题才收）
    confidences: list[float] = field(default_factory=list)
    #: 失败样例（题干 + 失败断言 / 错误），上限 MAX_FAILURES；用于在报告里定位错题
    failures: list[dict[str, Any]] = field(default_factory=list)

    @property
    def total_tokens(self) -> int:
        return self.total_input_tokens + self.total_output_tokens

    @property
    def avg_ttft_ms(self) -> float:
        return (round(sum(self.ttft_ms) / len(self.ttft_ms), 2)
                if self.ttft_ms else 0.0)

    @property
    def mean_ms(self) -> float:
        return round(sum(self.latencies_ms) / len(self.latencies_ms), 2) if self.latencies_ms else 0.0

    def _pct(self, p: float) -> float:
        if not self.latencies_ms:
            return 0.0
        s = sorted(self.latencies_ms)
        k = (len(s) - 1) * p
        lo, hi = int(k), min(int(k) + 1, len(s) - 1)
        return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 2)

    @property
    def p50_ms(self) -> float:
        return self._pct(0.50)

    @property
    def p95_ms(self) -> float:
        return self._pct(0.95)

    @property
    def max_ms(self) -> float:
        return round(max(self.latencies_ms), 2) if self.latencies_ms else 0.0

    @property
    def error_rate(self) -> float:
        return round(self.errors / self.total, 4) if self.total else 0.0

    def to_markdown(self) -> str:
        L = ["# 压测报告 · %s" % self.agent, ""]
        L.append("| 指标 | 值 |")
        L.append("|---|---|")
        L.append("| 请求总数 | %d |" % self.total)
        L.append("| 耗时 | %.2f s |" % self.duration_s)
        L.append("| 实际 QPS | %.2f |" % self.actual_qps)
        L.append("| 平均 / P50 / P95 / 最大延迟 | %.1f / %.1f / %.1f / %.1f ms |" % (
            self.mean_ms, self.p50_ms, self.p95_ms, self.max_ms))
        L.append("| 错误数 / 错误率 | %d / %.2f%% |" % (self.errors, self.error_rate * 100))
        if self.total_input_tokens or self.total_output_tokens:
            L.append("| 总 token（输入/输出/合计） | %d / %d / %d |" % (
                self.total_input_tokens, self.total_output_tokens, self.total_tokens))
        if self.total_cost is not None:
            L.append("| 总成本（估） | ¥%.4f |" % self.total_cost)
        if self.ttft_ms:
            L.append("| 平均首 token 延迟（TTFT） | %.1f ms |" % self.avg_ttft_ms)
        if self.pass_rate is not None:
            L.append("| 通过率（按断言） | %.2f%%（%d/%d） |" % (
                self.pass_rate * 100, self.passed, self.total))
        if self.notes:
            L.append("")
            L.append("> " + "；".join(self.notes))
        if self.fault_stats is not None:
            fs = self.fault_stats
            L.append("")
            L.append("## 故障注入（chaos，借鉴 RateMyAgent）")
            L.append("| 项 | 值 |")
            L.append("|---|---|")
            L.append("| 注入率 | %.1f%% |" % (fs["rate"] * 100))
            L.append("| 注入次数 | %d |" % fs["injected"])
            L.append("| 故障分布 | %s |" % (
                ", ".join("%s=%d" % (k, v) for k, v in sorted(fs["fault_counts"].items()))
                if fs["fault_counts"] else "-"))
            real_total = self.total - fs["injected"]
            if real_total > 0:
                real_errs = max(0, self.errors - fs["injected"])
                L.append("| 真实错误率（排除注入） | %.2f%%（%d/%d） |" % (
                    real_errs / real_total * 100, real_errs, real_total))
        if self.diagnosis is not None:
            d = self.diagnosis
            L.append("")
            L.append("## 排错诊断（source=%s）" % d.source)
            L.append("| 项 | 值 |")
            L.append("|---|---|")
            L.append("| 故障类别 | %s |" % d.category)
            L.append("| 定位 span | %s |" % (d.span_id or "-"))
            L.append("| 根因 | %s |" % d.root_cause)
            L.append("| 修复建议 | %s |" % d.fix)
        return "\n".join(L)

    def report(self, path: str | Path | None = None) -> str:
        md = self.to_markdown()
        if path:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(md, encoding="utf-8")
        print(md)
        return md


def _enable_precise_timer() -> None:
    """Windows 下把系统计时器分辨率提至 1ms，提升 time.sleep 精度（幂等、失败静默）。"""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:  # noqa: BLE001  # 刻意忽略：精度提升是加分项，失败仍可用
            pass


def _spin_wait(seconds: float) -> None:
    """自旋等待，精确到 perf_counter 粒度（微秒级），用于短间隔精确定速。"""
    deadline = time.perf_counter() + seconds
    while time.perf_counter() < deadline:
        pass


class TokenBucket:
    """线程安全的令牌桶，对请求启动做精确定速。

    短间隔（≤10ms）用 perf_counter 自旋，长间隔用 sleep + 自旋收尾校正，
    规避 Windows 默认 ~15.6ms 计时器粒度导致的速率漂移。"""

    def __init__(self, rate: float, capacity: float | None = None) -> None:
        if rate <= 0:
            raise ValueError("rate 必须 > 0")
        self.rate = float(rate)
        self.capacity = float(capacity) if capacity is not None else max(1.0, self.rate)
        self._tokens = self.capacity
        self._last = time.monotonic()
        self._lock = threading.Lock()
        _enable_precise_timer()

    def _refill(self) -> None:
        now = time.monotonic()
        self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate)
        self._last = now

    def acquire(self, n: float = 1.0) -> None:
        while True:
            with self._lock:
                self._refill()
                if self._tokens >= n:
                    self._tokens -= n
                    return
                need = (n - self._tokens) / self.rate
            if need <= 0.01:
                _spin_wait(need)
            else:
                time.sleep(max(0.0, need - 0.005))


def _validate_load(questions: Iterable[str], qps: Any,
                   duration: float | None, concurrency: int,
                   burst: float | None, agent: Any) -> tuple[list[str], int, float]:
    """压测入参校验 + 请求总数与令牌桶容量推导。

    单独抽出来有两个理由：press 本身已经过长；以及这里的错误信息必须
    「指向调用方」——参数错被报成后端答错时，用户会去查模型而不是查自己的调用。
    """
    qs = list(questions)
    if not qs:
        raise ValueError("press 需要至少一个问题")
    if qps is None:
        # 旧实现直接 `if qps <= 0`，None 会抛 TypeError 而不是可读的参数错误；
        # 自然语言长指令（5000 字以上）恰好会构造出 qps=None 这条路。
        raise ValueError("qps 不能为 None（默认 1.0）；请显式给出每秒请求数")
    if isinstance(qps, bool) or not isinstance(qps, (int, float)):
        raise ValueError("qps 必须是数值，实际是 %r（类型 %s）"
                         % (qps, type(qps).__name__))
    if qps <= 0:
        raise ValueError("qps 必须 > 0")
    n = max(1, int(qps * duration)) if duration is not None else len(qs)
    serialized = concurrency > 1 and not getattr(agent, "thread_safe", True)
    if burst is not None:
        capacity = float(burst)
    elif serialized:
        capacity = 1.0
    else:
        capacity = float(max(1, concurrency))
    return qs, n, capacity


def press(agent: Agent, questions: Iterable[str], *,
          qps: float = 1.0, duration: float | None = None,
          concurrency: int = 1, expect: dict[str, Any] | None = None,
          expect_by_question: dict[str, dict[str, Any]] | None = None,
          diagnose: bool = False,
          diag_cfg: dict[str, Any] | None = None,
          burst: float | None = None,
          fault_rate: float = 0.0,
          faults: list[str] | tuple[str, ...] | None = None,
          fault_seed: int | None = None,
          warmup: int = 0) -> PressReport:
    """对 agent 施加目标 QPS 的请求压力，统计延迟 / 错误 / 可选断言通过率。

    - 限速用令牌桶精确定速（rate=qps）；初始突发容量默认 = max(1, concurrency)，可用 burst 覆盖。
    - 给定 duration：请求总数 = int(qps * duration)，questions 轮转取用。
    - 未给 duration：请求总数 = len(questions)，各问一次。
    - 并发护栏：concurrency>1 且后端非线程安全时，降级为串行执行（见 report notes）。
    - 故障注入：fault_rate>0 时，按概率在 agent 后端边界注入故障（见 alang/faults.py），
      报告追加故障注入统计与「排除注入后的真实错误率」。
    - 预热：warmup>0 时先发 warmup 次请求（不计入统计），消除冷启动（连接建立/线程池
      预热/首次编译）对延迟指标的影响，避免「预热慢但稳态快」的服务被误判。
    - 逐题断言：`expect_by_question` 按题干覆盖 `expect`（同一批题里每道题可以要求
      不同事实）。没有命中的题回落到 `expect`；两者都没有的题不计入通过率分母——
      宁可少判，也不拿全局断言冒充逐题判据。
    """
    qs, n, capacity = _validate_load(questions, qps, duration, concurrency, burst,
                                     agent)
    serialized = concurrency > 1 and not getattr(agent, "thread_safe", True)
    bucket = TokenBucket(qps, capacity=capacity)

    inj = None
    target: Any = agent
    if fault_rate > 0:
        from .faults import FaultInjector
        inj = FaultInjector(agent, rate=fault_rate, faults=faults, seed=fault_seed)
        target = inj.wrapped

    # 预热：先发 warmup 次请求（不计入统计），消除冷启动对延迟指标的影响
    for i in range(max(0, warmup)):
        try:
            agent(qs[i % len(qs)])
        except Exception:  # noqa: BLE001  # 刻意忽略：预热请求不计入统计
            pass

    # 每批压测都开一段新 trace：span 有容量上限，不重置的话上一批的现场会
    # 一路挤占缓冲区，导致本次故障的尾部现场被更早的无关 span 顶掉。
    tracer.reset_trace()
    with tracer.span("press", "PRESS", attrs={
        "agent": agent.name, "target_qps": qps, "n": n, "concurrency": concurrency,
        "burst": capacity, "serialized": serialized,
    }) as sp:
        results, dur = _run_load(target, qs, n=n, bucket=bucket,
                                 concurrency=concurrency, parent_sp=sp)
        rep = _build_report(
            agent_name=agent.name, n=n, dur=dur, results=results, expect=expect,
            expect_by_question=expect_by_question,
            notes=_press_notes(serialized, concurrency, capacity, inj, fault_rate),
            inj=inj,
        )
        sp.attributes.update({"actual_qps": rep.actual_qps,
                              "error_rate": rep.error_rate})
        if diagnose:
            from .diagnose import diagnose as run_diagnose
            rep.diagnosis = run_diagnose(spans=tracer.export(), **(diag_cfg or {}))
    st = tracer.stats()
    if st["truncated"]:
        # 截断必须披露：否则「按 trace 数请求数」会少算，排查时误判请求没发出去
        rep.notes.append(
            "trace 仅保留最近 %d 条 span（本批共丢弃 %d 条），故障定位以末段请求为准"
            % (st["max_spans"], st["dropped"]))
    return rep


def _run_load(target: Any, qs: list[str], *, n: int, bucket: TokenBucket,
              concurrency: int, parent_sp: Any | None = None
              ) -> tuple[list[tuple[float, str | None, Any]], float]:
    """按令牌桶定速施压 n 次，返回 [(延迟, 错误, Answer)] 与总耗时（秒）。

    每个请求独立取一个令牌后再发起，因此并发下也严格限制在目标 QPS 附近；
    线程池大小 = concurrency，实际并发不超过它。
    给定 parent_sp 时，每次请求的 span 都挂在 press 根 span 下并沿用同一 trace_id，
    这样 observe 能看到「一个压测批次 → N 次请求」的层级，而不是 N 条孤立 trace。
    """
    results: list[tuple[float, str | None, Any]] = []

    def worker(q: str) -> None:
        bucket.acquire()
        ctx = tracer.bind(parent_sp.trace_id, parent_sp.span_id) if parent_sp is not None \
            else nullcontext()
        try:
            with ctx:
                ans = target(q)
            results.append(_Call(ans.latency_ms, ans.error, ans, q))
        except Exception as exc:  # noqa: BLE001
            results.append(_Call(0.0, "%s: %s" % (type(exc).__name__, exc), None, q))

    t0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
        futs = [ex.submit(worker, qs[i % len(qs)]) for i in range(n)]
        concurrent.futures.wait(futs)
    return results, time.perf_counter() - t0


def _token_totals(results: list[tuple[float, str | None, Any]]
                  ) -> tuple[int, int, float | None, list[float]]:
    """汇总 token / 成本 / 首字延迟；无数据时成本返回 None（区别于 0 元）。"""
    tin = tout = 0
    cost_sum = 0.0
    cost_cnt = 0
    ttfts: list[float] = []
    for r in results:
        ans = r[2]
        if ans is None:
            continue
        tin += ans.input_tokens or 0
        tout += ans.output_tokens or 0
        if ans.cost is not None:
            cost_sum += ans.cost
            cost_cnt += 1
        if ans.ttft_ms is not None:
            ttfts.append(float(ans.ttft_ms))
    return tin, tout, (round(cost_sum, 6) if cost_cnt else None), ttfts


def _press_notes(serialized: bool, concurrency: int, capacity: float,
                 inj: Any, fault_rate: float) -> list[str]:
    """把「压测口径」写进报告：并发降级、定速方式、故障注入，避免指标被误读。"""
    notes: list[str] = []
    if serialized:
        notes.append("后端非线程安全：concurrency=%d 已降级为串行执行" % concurrency)
    notes.append("限速为令牌桶精确定速，初始突发=%g；真实吞吐见 actual_qps" % capacity)
    if inj is not None:
        notes.append("故障注入：rate=%g，注入 %d 次已计入 errors"
                     % (fault_rate, inj.injected))
    return notes


def _expect_for(question: str,
                expect: dict[str, Any] | None,
                expect_by_question: dict[str, dict[str, Any]] | None,
                ) -> dict[str, Any] | None:
    """取这道题实际生效的断言：全局打底、逐题覆盖同名键；都没有就返回 None。

    用合并而不是整体替换：逐题通常只补一条 `contains`，不该因此丢掉全局的
    `decision`/`no_error`/`citation_supports`——那样逐题断言一多就会悄悄漏判。
    """
    if expect_by_question:
        hit = expect_by_question.get(question)
        if hit is not None:
            merged = dict(expect or {})
            merged.update(hit)
            return merged
    return expect


def _describe_failure(call: _Call, expect: dict[str, Any] | None) -> dict[str, Any] | None:
    """把一个失败请求整理成可定位的样例；通过或未设断言时返回 None。

    压测报告长期只有聚合通过率，看不出是哪道题、哪条断言挂了 —— 排查时只能
    重跑单题复现。这里把题干与失败断言一起留下，报告本身即可定位。
    """
    if call.err is not None:
        return {"question": call.question, "error": call.err, "reason": "调用异常"}
    ans = call.ans
    if ans is None or expect is None:
        return None
    verdict = ans.verify(**expect)
    if verdict["passed"]:
        return None
    bad = [c for c in verdict["checks"] if not c["passed"]]
    reason = "; ".join("%s 期望=%r 实际=%r" % (c["name"], c["expected"], c["actual"])
                       for c in bad)
    return {"question": call.question, "error": ans.error or "", "reason": reason}


def _build_report(*, agent_name: str, n: int, dur: float,
                  results: list[_Call],
                  expect: dict[str, Any] | None,
                  expect_by_question: dict[str, dict[str, Any]] | None = None,
                  notes: list[str], inj: Any) -> PressReport:
    """把原始请求记录聚合成 PressReport（延迟 / 错误 / 断言通过率 / token 成本）。"""
    lats = [r[0] for r in results if r[1] is None]
    errs = sum(1 for r in results if r[1] is not None)
    flags: list[bool] = []
    confs: list[float] = []
    fails: list[dict[str, Any]] = []
    more_fails = 0
    for r in results:
        ans = r[2]
        exp = _expect_for(r.question, expect, expect_by_question)
        if ans is not None:
            if exp is not None:
                flags.append(bool(ans.verify(**exp)["passed"]))
            conf = getattr(ans, "confidence", None)
            if conf is not None:
                try:
                    confs.append(float(conf))
                except (TypeError, ValueError):
                    notes.append("自报置信度 %r 非数值，已排除校准统计" % (conf,))
        failure = _describe_failure(r, exp)
        if failure is not None:
            if len(fails) < MAX_FAILURES:
                fails.append(failure)
            else:
                more_fails += 1
    if more_fails:
        notes.append("失败样例仅保留前 %d 条，另有 %d 条只计数未落明细"
                     % (MAX_FAILURES, more_fails))
    passed = sum(flags)
    tin, tout, cost, ttfts = _token_totals(results)
    return PressReport(
        agent=agent_name, total=n, duration_s=round(dur, 3),
        actual_qps=round(n / dur, 2) if dur else 0.0,
        errors=errs, latencies_ms=lats,
        # 分母用「真正判过的题数」：逐题断言只覆盖一部分题时，不能用总请求数当分母
        pass_rate=round(passed / len(flags), 4) if flags else None,
        passed=passed,
        notes=notes,
        fault_stats=inj.stats() if inj else None,
        total_input_tokens=tin,
        total_output_tokens=tout,
        total_cost=cost,
        ttft_ms=ttfts,
        pass_flags=flags,
        confidences=confs,
        failures=fails,
    )
