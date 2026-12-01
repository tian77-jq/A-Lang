"""断点续跑（checkpoint & resume）—— 长评测结果增量落盘，可恢复。

对齐愿景 §1.x「断点续跑」：云端高并发压测往往长达数分钟，中断（崩溃/手动停止）后
不应从头重跑。checkpointed_press 每 flush_every 个请求把累计结果原子落盘，恢复时
跳过已完成请求，从中断处继续。

    from alang import checkpointed_press

    rep = checkpointed_press(agent, questions, qps=100, duration=60,
                             checkpoint_path=".alang_ckpt/press.json")
    # 中断后重新执行同一行 → 自动跳过已完成，续跑剩余

Checkpoint 类本身是通用的原子落盘工具（临时文件 + os.replace），可复用于其他评测。
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Iterable

from .agent import Agent
from .press import PressReport, TokenBucket


class Checkpoint:
    """原子落盘的进度快照。save 写临时文件再 os.replace，崩溃不损坏。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def exists(self) -> bool:
        return self.path.exists()

    def save(self, state: dict[str, Any]) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False)
            os.replace(tmp, self.path)

    def load(self) -> dict[str, Any] | None:
        if not self.exists():
            return None
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except (json.JSONDecodeError, OSError):
            return None

    def clear(self) -> None:
        with self._lock:
            if self.exists():
                self.path.unlink()


def checkpointed_press(agent: Agent, questions: Iterable[str], *,
                       qps: float = 1.0, duration: float | None = None,
                       concurrency: int = 1, expect: dict[str, Any] | None = None,
                       checkpoint_path: str | Path = ".alang_ckpt/press.json",
                       resume: bool = True,
                       flush_every: int = 50) -> PressReport:
    """带断点续跑的 press。中断后以相同参数重新调用即可恢复。

    - 每 flush_every 个请求把累计结果原子落盘（含 latency/error/tokens/cost/passed）。
    - resume=True 且 checkpoint 存在（total 与 agent 匹配）时，跳过已完成请求。
    - 返回的 PressReport 与普通 press() 同构，聚合自「已完成 + 本次续跑」的并集。
    """
    qs = list(questions)
    if not qs:
        raise ValueError("checkpointed_press 需要至少一个问题")
    if qps <= 0:
        raise ValueError("qps 必须 > 0")
    if duration is not None:
        n = max(1, int(qps * duration))
    else:
        n = len(qs)

    ck = Checkpoint(checkpoint_path)
    state: dict[str, Any] = {}
    if resume:
        state = ck.load() or {}

    # 恢复已完成结果（sparse：index → record）
    results: dict[int, dict[str, Any]] = {}
    started_at = state.get("started_at")
    if (resume and state.get("total") == n and state.get("agent") == agent.name):
        for k, v in (state.get("results") or {}).items():
            results[int(k)] = v
    if started_at is None:
        started_at = time.time()

    todo = [i for i in range(n) if i not in results]
    lock = threading.Lock()
    done_since_flush = [0]

    def _flush() -> None:
        with lock:
            snapshot = dict(results)
            st = started_at
        ck.save({"version": 1, "agent": agent.name, "total": n,
                 "started_at": st, "updated_at": time.time(),
                 "results": snapshot})

    bucket = TokenBucket(qps, capacity=float(max(1, concurrency)))

    def worker(i: int) -> None:
        bucket.acquire()
        q = qs[i % len(qs)]
        rec: dict[str, Any]
        try:
            ans = agent(q)
            rec = {"latency_ms": ans.latency_ms, "error": ans.error,
                   "in_tokens": ans.input_tokens or 0,
                   "out_tokens": ans.output_tokens or 0,
                   "cost": ans.cost, "ttft_ms": ans.ttft_ms}
            if expect is not None:
                rec["passed"] = ans.verify(**expect)["passed"]
        except Exception as exc:  # noqa: BLE001
            rec = {"latency_ms": 0.0, "error": "%s: %s" % (type(exc).__name__, exc)}
        need_flush = False
        with lock:
            results[i] = rec
            done_since_flush[0] += 1
            if done_since_flush[0] >= flush_every:
                done_since_flush[0] = 0
                need_flush = True
        if need_flush:
            _flush()

    t0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
        futs = [ex.submit(worker, i) for i in todo]
        concurrent.futures.wait(futs)
    dur = time.perf_counter() - t0
    _flush()  # 最终落盘

    # 聚合（按 index 排序）
    recs = [results[i] for i in range(n)]
    lats = [float(r["latency_ms"]) for r in recs
            if r.get("error") is None and r.get("latency_ms") is not None]
    errs = sum(1 for r in recs if r.get("error") is not None)
    passed = sum(1 for r in recs if r.get("passed")) if expect is not None else 0
    tin = sum(r.get("in_tokens") or 0 for r in recs)
    tout = sum(r.get("out_tokens") or 0 for r in recs)
    costs = [float(r["cost"]) for r in recs if r.get("cost") is not None]
    ttfts = [float(r["ttft_ms"]) for r in recs if r.get("ttft_ms") is not None]

    return PressReport(
        agent=agent.name, total=n, duration_s=round(dur, 3),
        actual_qps=round(len(todo) / dur, 2) if dur else 0.0,
        errors=errs, latencies_ms=lats,
        pass_rate=round(passed / n, 4) if expect is not None else None,
        passed=passed,
        notes=["断点续跑：本次新跑 %d 请求，累计 %d（checkpoint=%s）"
               % (len(todo), n, ck.path)],
        total_input_tokens=tin,
        total_output_tokens=tout,
        total_cost=round(sum(costs), 6) if costs else None,
        ttft_ms=ttfts,
    )
