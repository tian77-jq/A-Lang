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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .agent import Agent
from .trace import tracer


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


def press(agent: Agent, questions: Iterable[str], *,
          qps: float = 1.0, duration: float | None = None,
          concurrency: int = 1, expect: dict[str, Any] | None = None,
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
    """
    qs = list(questions)
    if not qs:
        raise ValueError("press 需要至少一个问题")
    if qps <= 0:
        raise ValueError("qps 必须 > 0")
    if duration is not None:
        n = max(1, int(qps * duration))
    else:
        n = len(qs)

    serialized = concurrency > 1 and not getattr(agent, "thread_safe", True)
    if burst is not None:
        capacity = float(burst)
    elif serialized:
        capacity = 1.0
    else:
        capacity = float(max(1, concurrency))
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

    with tracer.span("press", "PRESS", attrs={
        "agent": agent.name, "target_qps": qps, "n": n, "concurrency": concurrency,
        "burst": capacity, "serialized": serialized,
    }) as sp:
        results, dur = _run_load(target, qs, n=n, bucket=bucket,
                                 concurrency=concurrency)
        rep = _build_report(
            agent_name=agent.name, n=n, dur=dur, results=results, expect=expect,
            notes=_press_notes(serialized, concurrency, capacity, inj, fault_rate),
            inj=inj,
        )
        sp.attributes.update({"actual_qps": rep.actual_qps,
                              "error_rate": rep.error_rate})
        if diagnose:
            from .diagnose import diagnose as run_diagnose
            rep.diagnosis = run_diagnose(spans=tracer.export(), **(diag_cfg or {}))
    return rep


def _run_load(target: Any, qs: list[str], *, n: int, bucket: TokenBucket,
              concurrency: int) -> tuple[list[tuple[float, str | None, Any]], float]:
    """按令牌桶定速施压 n 次，返回 [(延迟, 错误, Answer)] 与总耗时（秒）。

    每个请求独立取一个令牌后再发起，因此并发下也严格限制在目标 QPS 附近；
    线程池大小 = concurrency，实际并发不超过它。
    """
    results: list[tuple[float, str | None, Any]] = []

    def worker(q: str) -> None:
        bucket.acquire()
        try:
            ans = target(q)
            results.append((ans.latency_ms, ans.error, ans))
        except Exception as exc:  # noqa: BLE001
            results.append((0.0, "%s: %s" % (type(exc).__name__, exc), None))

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


def _build_report(*, agent_name: str, n: int, dur: float,
                  results: list[tuple[float, str | None, Any]],
                  expect: dict[str, Any] | None, notes: list[str],
                  inj: Any) -> PressReport:
    """把原始请求记录聚合成 PressReport（延迟 / 错误 / 断言通过率 / token 成本）。"""
    lats = [r[0] for r in results if r[1] is None]
    errs = sum(1 for r in results if r[1] is not None)
    passed = sum(1 for r in results
                 if r[2] is not None and expect is not None
                 and r[2].verify(**expect)["passed"])
    tin, tout, cost, ttfts = _token_totals(results)
    return PressReport(
        agent=agent_name, total=n, duration_s=round(dur, 3),
        actual_qps=round(n / dur, 2) if dur else 0.0,
        errors=errs, latencies_ms=lats,
        pass_rate=round(passed / n, 4) if expect is not None else None,
        passed=passed,
        notes=notes,
        fault_stats=inj.stats() if inj else None,
        total_input_tokens=tin,
        total_output_tokens=tout,
        total_cost=cost,
        ttft_ms=ttfts,
    )
