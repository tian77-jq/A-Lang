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
import uuid
from pathlib import Path
from typing import Any, Iterable

from .agent import Agent
from .press import PressReport, TokenBucket


def _lock_for(path: Path) -> threading.Lock:
    """按路径取一把进程内共享锁（同进程多实例同路径也不会同时写）。"""
    key = str(path.resolve())
    with Checkpoint._locks_guard:
        lk = Checkpoint._locks.get(key)
        if lk is None:
            lk = Checkpoint._locks[key] = threading.Lock()
        return lk


def _discard(tmp: Path) -> None:
    """清理未被 os.replace 消费的临时文件。

    只在写盘中途失败时才有残留；此时目标文件仍是上一份完好快照，
    删不掉临时文件不影响正确性，所以刻意不向外抛（并在此注明理由）。
    """
    if not tmp.exists():
        return
    try:
        tmp.unlink()
    except OSError:  # 刻意忽略：清理失败只留下一个临时文件，不影响快照正确性
        pass


class _FileLock:
    """跨进程排它锁：操作系统级字节范围锁，不依赖锁文件是否存在。

    为什么不用「O_CREAT|O_EXCL 创建 .lock」那一套：持有者崩溃会留下锁文件，
    必须靠超时猜「陈旧」，猜短了误伤活进程，猜长了卡住压测。操作系统锁由内核
    在进程退出时自动释放，没有陈旧态，也不需要回收逻辑。本库只用标准库：
    Windows 走 msvcrt.locking，POSIX 走 fcntl.flock。

    锁文件本身会长期存在于断点旁边（内容为空），这是设计的一部分而不是残留。
    """

    def __init__(self, path: Path, timeout: float = 10.0) -> None:
        self.path = Path(str(path) + ".lock")
        self.timeout = timeout
        self._fh: Any = None

    def __enter__(self) -> "_FileLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            if fh.tell() == 0:
                fh.write(b"\0")  # 锁一个真实存在的字节，避免空文件上的边界行为差异
                fh.flush()
            deadline = time.monotonic() + self.timeout
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(
                            "断点文件加锁超时（%s，%.0f 秒）：另一进程正持有同一个断点。"
                            "请改为单写者，或给各进程分配不同的 checkpoint 路径。"
                            % (self.path, self.timeout))
                    time.sleep(0.01)
        except BaseException:
            fh.close()
            raise
        self._fh = fh
        return self

    def __exit__(self, *exc: Any) -> None:
        fh, self._fh = self._fh, None
        if fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:  # 刻意忽略：解锁失败时下面 close() 也会让内核释放这把锁
            pass
        finally:
            fh.close()


class Checkpoint:
    """原子落盘的进度快照。save 写临时文件再 os.replace，崩溃不损坏。

    并发安全分三层（v0.19.3 起）：
    - **同进程**：按「路径」共享一把模块级锁，多个 Checkpoint 实例指向同一文件
      也互斥。旧实现是实例级锁，多实例/多组件共用同一断点文件时形同虚设。
    - **跨进程**：save/clear 先取 `_FileLock`（OS 级字节锁，见该类注释），
      再写 pid+线程 id+uuid 命名的临时文件并 os.replace。0.19.2 只有唯一临时名，
      实测 3 进程并发仍是 2/3 抛 PermissionError 打断压测；现在不会。
    - **仍未解决**：多进程各自 load 后 save 仍是「后写覆盖」，锁只保证不损坏、
      不抛错，不保证不丢更新。需要合并请用单写者 + 队列。
    """

    _locks: dict[str, threading.Lock] = {}
    _locks_guard = threading.Lock()

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = _lock_for(self.path)

    def exists(self) -> bool:
        return self.path.exists()

    def save(self, state: dict[str, Any]) -> None:
        with self._lock, _FileLock(self.path):
            self._write(state)

    def _write(self, state: dict[str, Any]) -> None:
        """真正落盘，调用方必须已持有进程内锁与跨进程锁。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 临时名必须唯一：旧实现固定用 "<name>.tmp"，两个实例（或换个进程）
        # 同时 save 会抢同一个 tmp，Windows 直接 PermissionError 打断压测。
        tmp = self.path.with_name("%s.%d.%d.%s.tmp" % (
            self.path.name, os.getpid(), threading.get_ident(),
            uuid.uuid4().hex[:8]))
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        finally:
            _discard(tmp)

    def load(self) -> dict[str, Any] | None:
        """读快照。文件不存在 / 内容损坏 → None；暂时读不到 → 重试后抛错。

        为什么不再把 OSError 一律吞成 None：Windows 上另一个进程正在 os.replace
        时，这里 open 会拿到 WinError 5/32。旧代码把它当成「没有断点」，调用方
        于是从零开跑并覆盖掉别人的进度 —— 静默丢进度比抛错贵得多。实测 3 进程
        并发下，15 次写里有 1 次读到 None 并让快照从 15 条退回 1 条。
        """
        if not self.exists():
            return None
        deadline = time.monotonic() + 0.5
        while True:
            try:
                with open(self.path, encoding="utf-8") as f:
                    data = json.load(f)
                return data if isinstance(data, dict) else None
            except json.JSONDecodeError:
                return None      # 内容坏了：语义上是「没有可用断点」，重试也没用
            except OSError:
                if time.monotonic() >= deadline:
                    raise       # 让调用方看见「读不到」，而不是误以为「没断点」
                time.sleep(0.01)

    def update(self, fn: Any) -> dict[str, Any]:
        """原子读-改-写：在跨进程锁内 load → fn(state) → save。

        多进程共享同一个断点、各自追加结果时，裸的 load()+save() 仍会互相覆盖
        （锁只包住 save，读到的可能是别人写之前的旧状态）。要合并请走这个口：
        `ck.update(lambda st: {**st, "results": {**st.get("results", {}), "x": 1}})`
        """
        with self._lock, _FileLock(self.path):
            state = self.load() or {}
            new_state = fn(state)
            self._write(new_state)
            return new_state

    def clear(self) -> None:
        with self._lock, _FileLock(self.path):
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
