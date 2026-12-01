"""读写分压范式（read/write split）—— 智能体读/写路径分离压测。

对齐愿景 §3「读写分压」：智能体系统通常读多写少，读路径（查询/检索/回答，无状态，
可高并发）与写路径（写入/提交，有状态，需串行保证一致性）性能特征迥异。分开压测才能
发现「写路径积压拖垮整体」这类瓶颈。

    from alang import split_press

    rep = split_press(read_agent, write_agent,
                      read_questions=[...], write_questions=[...],
                      read_qps=100, write_qps=10, duration=5)
    rep.report()

指标：
- 读 QPS / 写 QPS（目标 vs 实际）
- 读 / 写延迟（mean / P50 / P95）与错误率
- 读写比（read:write）
- 写路径积压（backlog）：平均排队 / P95 排队 / 峰值队列深度 / 积压请求数

实现复用 press.py 的 TokenBucket 精确定速；读路径并发执行（含并发护栏），写路径串行
消费队列，排队时间即「上下文积压」的直接度量。
"""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from .agent import Agent
from .press import TokenBucket


@dataclass
class PathStats:
    """读或写单条路径的统计。"""
    path: str
    total: int
    duration_s: float
    actual_qps: float
    errors: int
    latencies_ms: list[float] = field(default_factory=list)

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
    def error_rate(self) -> float:
        return round(self.errors / self.total, 4) if self.total else 0.0


@dataclass
class BacklogStats:
    """写路径积压（排队等待）统计。"""
    mean_queue_ms: float = 0.0
    p95_queue_ms: float = 0.0
    peak_depth: int = 0
    queued: int = 0          # 排队等待 > 0 的请求数
    total: int = 0

    @property
    def queued_rate(self) -> float:
        return round(self.queued / self.total, 4) if self.total else 0.0


@dataclass
class RwReport:
    read: PathStats
    write: PathStats
    backlog: BacklogStats = field(default_factory=BacklogStats)
    notes: list[str] = field(default_factory=list)

    @property
    def ratio(self) -> float:
        """读:写 比（写为 1）。"""
        return round(self.read.total / self.write.total, 2) if self.write.total else 0.0

    def to_markdown(self) -> str:
        L = ["# 读写分压报告", "",
             "| 指标 | 读 | 写 |", "|---|---|---|",
             "| 请求数 | %d | %d |" % (self.read.total, self.write.total),
             "| 实际 QPS | %.2f | %.2f |" % (self.read.actual_qps, self.write.actual_qps),
             "| 平均 / P50 / P95 延迟(ms) | %.1f / %.1f / %.1f | %.1f / %.1f / %.1f |" % (
                 self.read.mean_ms, self.read.p50_ms, self.read.p95_ms,
                 self.write.mean_ms, self.write.p50_ms, self.write.p95_ms),
             "| 错误率 | %.2f%% | %.2f%% |" % (
                 self.read.error_rate * 100, self.write.error_rate * 100),
             "", "| 读写比（读:写） | %.2f : 1 |" % self.ratio,
             "", "## 写路径积压（backlog）", "",
             "| 指标 | 值 |", "|---|---|",
             "| 平均排队等待 | %.2f ms |" % self.backlog.mean_queue_ms,
             "| P95 排队等待 | %.2f ms |" % self.backlog.p95_queue_ms,
             "| 峰值队列深度 | %d |" % self.backlog.peak_depth,
             "| 积压请求数（排队>0） | %d / %d（%.1f%%） |" % (
                 self.backlog.queued, self.backlog.total, self.backlog.queued_rate * 100)]
        if self.notes:
            L.append("")
            L.append("> " + "；".join(self.notes))
        return "\n".join(L)

    def report(self) -> "RwReport":
        print(self.to_markdown())
        return self


def _run_read(agent: Agent, questions: list[str], n: int, qps: float,
              concurrency: int, results: list[tuple[float, str | None, Any]]) -> None:
    """读路径：令牌桶限速 + 并发执行（含并发护栏）。"""
    serialized = concurrency > 1 and not getattr(agent, "thread_safe", True)
    capacity = 1.0 if serialized else float(max(1, concurrency))
    bucket = TokenBucket(qps, capacity=capacity)
    import concurrent.futures

    def worker(q: str) -> None:
        bucket.acquire()
        try:
            ans = agent(q)
            results.append((ans.latency_ms, ans.error, ans))
        except Exception as exc:  # noqa: BLE001
            results.append((0.0, "%s: %s" % (type(exc).__name__, exc), None))

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
        futs = [ex.submit(worker, questions[i % len(questions)]) for i in range(n)]
        concurrent.futures.wait(futs)


def _run_write(agent: Agent, questions: list[str], n: int, qps: float,
               results: list[tuple[float, str | None, Any]],
               queue_times: list[float], peak_depth: list[int]) -> None:
    """写路径：令牌桶限速投递 + 单 worker 串行消费（测排队积压）。"""
    wq: queue.Queue = queue.Queue()
    bucket = TokenBucket(qps)

    def producer() -> None:
        for i in range(n):
            bucket.acquire()
            wq.put((questions[i % len(questions)], time.perf_counter()))
            peak_depth[0] = max(peak_depth[0], wq.qsize())
        wq.put((None, 0.0))  # sentinel

    def consumer() -> None:
        while True:
            item = wq.get()
            if item is None or item[0] is None:
                break
            q, enq = item
            deq = time.perf_counter()
            queue_times.append((deq - enq) * 1000)
            try:
                ans = agent(q)
                results.append((ans.latency_ms, ans.error, ans))
            except Exception as exc:  # noqa: BLE001
                results.append((0.0, "%s: %s" % (type(exc).__name__, exc), None))

    pt = threading.Thread(target=producer)
    ct = threading.Thread(target=consumer)
    pt.start()
    ct.start()
    pt.join()
    ct.join()


def split_press(read_agent: Agent, write_agent: Agent | None, *,
                read_questions: Iterable[str], write_questions: Iterable[str],
                read_qps: float = 50.0, write_qps: float = 10.0,
                duration: float | None = None,
                read_concurrency: int = 4,
                expect: dict[str, Any] | None = None) -> RwReport:
    """对读/写路径分别施加目标 QPS，统计读写 QPS、延迟、错误率与写路径积压。

    - read_agent / write_agent：读写两个后端；write_agent 为 None 时复用 read_agent。
    - 读路径并发（read_concurrency，含并发护栏），写路径串行（有状态需一致）。
    - 给定 duration：读请求数 = int(read_qps*duration)，写请求数 = int(write_qps*duration)，
      各自 questions 轮转；未给 duration 则用各自 questions 长度。
    - 读写路径**并行**执行，模拟真实混合负载。
    """
    rqs = list(read_questions)
    wqs = list(write_questions)
    if not rqs or not wqs:
        raise ValueError("split_press 需要读/写各至少一个问题")
    if read_qps <= 0 or write_qps <= 0:
        raise ValueError("read_qps / write_qps 必须 > 0")
    wa = write_agent if write_agent is not None else read_agent

    if duration is not None:
        rn = max(1, int(read_qps * duration))
        wn = max(1, int(write_qps * duration))
    else:
        rn = len(rqs)
        wn = len(wqs)

    rresults: list[tuple[float, str | None, Any]] = []
    wresults: list[tuple[float, str | None, Any]] = []
    queue_times: list[float] = []
    peak_depth = [0]

    t0 = time.perf_counter()
    # 写路径（后台线程）+ 读路径（主线程池）并行
    wt = threading.Thread(target=_run_write, args=(
        wa, wqs, wn, write_qps, wresults, queue_times, peak_depth))
    wt.start()
    _run_read(read_agent, rqs, rn, read_qps, read_concurrency, rresults)
    wt.join()
    dur = time.perf_counter() - t0

    def _stats(path: str, total: int, results: list[tuple[float, str | None, Any]]) -> PathStats:
        lats = [r[0] for r in results if r[1] is None]
        errs = sum(1 for r in results if r[1] is not None)
        return PathStats(path=path, total=total, duration_s=round(dur, 3),
                         actual_qps=round(total / dur, 2) if dur else 0.0,
                         errors=errs, latencies_ms=lats)

    read = _stats("read", rn, rresults)
    write = _stats("write", wn, wresults)

    if queue_times:
        sorted_qt = sorted(queue_times)
        k = (len(sorted_qt) - 1) * 0.95
        lo, hi = int(k), min(int(k) + 1, len(sorted_qt) - 1)
        p95q = sorted_qt[lo] + (sorted_qt[hi] - sorted_qt[lo]) * (k - lo)
    else:
        p95q = 0.0
    backlog = BacklogStats(
        mean_queue_ms=round(sum(queue_times) / len(queue_times), 2) if queue_times else 0.0,
        p95_queue_ms=round(p95q, 2),
        peak_depth=peak_depth[0],
        queued=sum(1 for t in queue_times if t > 0),
        total=wn,
    )

    notes: list[str] = []
    if write_agent is None:
        notes.append("write_agent 未指定，复用 read_agent 作为写后端")
    if expect is not None:
        notes.append("expect 断言暂未纳入读写分压指标（可对单路径另跑 press）")

    return RwReport(read=read, write=write, backlog=backlog, notes=notes)
