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


def _plan_total(qs: list[str], qps: float, duration: float | None) -> int:
    """按 qps×时长（或问题数）算出本轮要发的请求总数。"""
    if not qs:
        raise ValueError("checkpointed_press 需要至少一个问题")
    if qps <= 0:
        raise ValueError("qps 必须 > 0")
    if duration is None:
        return len(qs)
    return max(1, int(qps * duration))


def _restore(state: dict[str, Any], n: int, agent_name: str, resume: bool
             ) -> tuple[dict[int, dict[str, Any]], float]:
    """从快照恢复已完成结果。只有 total 与 agent 都匹配才认为可续。"""
    if not resume or state.get("total") != n or state.get("agent") != agent_name:
        return {}, float(state.get("started_at") or time.time())
    results = {int(k): v for k, v in (state.get("results") or {}).items()}
    return results, float(state.get("started_at") or time.time())


def _one_record(agent: Agent, q: str, expect: dict[str, Any] | None) -> dict[str, Any]:
    """跑一次请求并压成一条可直接落盘的记录；异常也压成记录而不是抛出。"""
    try:
        ans = agent(q)
    except Exception as exc:  # noqa: BLE001 — 单条失败不能拖垮整轮压测
        return {"latency_ms": 0.0, "error": "%s: %s" % (type(exc).__name__, exc)}
    rec: dict[str, Any] = {"latency_ms": ans.latency_ms, "error": ans.error,
                           "in_tokens": ans.input_tokens or 0,
                           "out_tokens": ans.output_tokens or 0,
                           "cost": ans.cost, "ttft_ms": ans.ttft_ms}
    if expect is not None:
        rec["passed"] = ans.verify(**expect)["passed"]
    return rec


def _aggregate(recs: list[dict[str, Any]], *, n: int, ran: int, dur: float,
               expect: dict[str, Any] | None, ck: Checkpoint,
               agent_name: str) -> PressReport:
    """把逐条记录聚合成与 press() 同构的报告。"""
    lats = [float(r["latency_ms"]) for r in recs
            if r.get("error") is None and r.get("latency_ms") is not None]
    costs = [float(r["cost"]) for r in recs if r.get("cost") is not None]
    ttfts = [float(r["ttft_ms"]) for r in recs if r.get("ttft_ms") is not None]
    passed = sum(1 for r in recs if r.get("passed")) if expect is not None else 0
    return PressReport(
        agent=agent_name, total=n, duration_s=round(dur, 3),
        actual_qps=round(ran / dur, 2) if dur else 0.0,
        errors=sum(1 for r in recs if r.get("error") is not None),
        latencies_ms=lats,
        pass_rate=round(passed / n, 4) if expect is not None else None,
        passed=passed,
        notes=["断点续跑：本次新跑 %d 请求，累计 %d（checkpoint=%s）"
               % (ran, n, ck.path)],
        total_input_tokens=sum(r.get("in_tokens") or 0 for r in recs),
        total_output_tokens=sum(r.get("out_tokens") or 0 for r in recs),
        total_cost=round(sum(costs), 6) if costs else None,
        ttft_ms=ttfts,
    )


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
    n = _plan_total(qs, qps, duration)
    ck = Checkpoint(checkpoint_path)
    state = (ck.load() or {}) if resume else {}
    results, started_at = _restore(state, n, agent.name, resume)
    todo = [i for i in range(n) if i not in results]
    lock = threading.Lock()
    pending = [0]

    def flush() -> None:
        with lock:
            snapshot, st = dict(results), started_at
        ck.save({"version": 1, "agent": agent.name, "total": n,
                 "started_at": st, "updated_at": time.time(),
                 "results": snapshot})

    bucket = TokenBucket(qps, capacity=float(max(1, concurrency)))

    def worker(i: int) -> None:
        bucket.acquire()
        rec = _one_record(agent, qs[i % len(qs)], expect)
        with lock:
            results[i] = rec
            pending[0] += 1
            due = pending[0] >= flush_every
            if due:
                pending[0] = 0
        if due:
            flush()

    t0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
        concurrent.futures.wait([ex.submit(worker, i) for i in todo])
    dur = time.perf_counter() - t0
    flush()  # 最终落盘

    recs = [results[i] for i in range(n)]
    return _aggregate(recs, n=n, ran=len(todo), dur=dur, expect=expect,
                      ck=ck, agent_name=agent.name)
