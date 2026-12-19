"""结构化 trace 记录 —— A语言与排错模型之间的原料接口。

每一次 ask / press 都会落一条 span（OpenTelemetry 语义 + OpenInference 属性命名）。
排错模型（当前走 API 兜底）消费这份 JSONL，做故障定位与根因分析。

语言本体纯标准库：不依赖评测中心，也不依赖 torch。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator

#: 进程内保留的 span 上限。够定位一次压测的尾部现场，又不会把内存吃穿。
DEFAULT_MAX_SPANS = 10000


def _id() -> str:
    return uuid.uuid4().hex[:16]


@dataclass
class Span:
    trace_id: str
    span_id: str
    parent_id: str | None
    name: str
    kind: str                      # TURN | PRESS | TOOL | DEPLOY | PROBE
    start_ns: int
    end_ns: int = 0
    attributes: dict[str, Any] = field(default_factory=dict)
    status: dict[str, str] = field(default_factory=dict)   # {"code": "OK"|"ERROR", "message": ...}
    events: list[dict[str, Any]] = field(default_factory=list)

    @property
    def duration_ms(self) -> float:
        return round((self.end_ns - self.start_ns) / 1e6, 3) if self.end_ns else 0.0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["duration_ms"] = self.duration_ms
        return d


class TraceRecorder:
    """线程安全的 span 记录器，进程内全局单例 `tracer`。

    - start()/end() 手动开闭，或用 span() 上下文管理器。
    - 每个线程一个当前 trace_id / parent_id，跨线程不串味。
    - export() 出 dict 列表，flush() 落 JSONL（排错模型的输入格式）。

    **容量上限（v0.19.2 起）**：`max_spans` 默认 10000，超出后按环形缓冲丢弃最旧的
    span 并累加 `dropped`。压测工具自己不能是内存黑洞——旧实现 `_spans` 是无上限
    list，实测每请求约 738 B，100 万请求就是 700 MB，大压力测试会因为工具自身
    OOM 而毁掉结果。
    """

    def __init__(self, max_spans: int = DEFAULT_MAX_SPANS) -> None:
        if max_spans <= 0:
            raise ValueError("max_spans 必须 > 0")
        self.max_spans = int(max_spans)
        self._spans: deque[Span] = deque(maxlen=self.max_spans)
        self._lock = threading.Lock()
        self._local = threading.local()
        self._dropped = 0

    # ---- 内部 ----
    def _current_trace(self) -> str:
        t = getattr(self._local, "trace_id", None)
        if t is None:
            t = _id()
            self._local.trace_id = t
        return t

    def _current_parent(self) -> str | None:
        return getattr(self._local, "parent_id", None)

    def start(self, name: str, kind: str = "TURN",
              attrs: dict[str, Any] | None = None,
              parent: Span | str | None = None) -> Span:
        parent_id = parent.span_id if isinstance(parent, Span) else parent
        if parent_id is None:
            parent_id = self._current_parent()
        sp = Span(trace_id=self._current_trace(), span_id=_id(),
                  parent_id=parent_id, name=name, kind=kind,
                  start_ns=time.perf_counter_ns(), attributes=dict(attrs or {}))
        self._local.parent_id = sp.span_id
        return sp

    def end(self, sp: Span, ok: bool = True, message: str = "") -> Span:
        sp.end_ns = time.perf_counter_ns()
        sp.status = {"code": "OK" if ok else "ERROR", "message": message}
        with self._lock:
            if len(self._spans) >= self.max_spans:
                self._dropped += 1            # deque 会自动丢掉最旧一条
            self._spans.append(sp)
        self._local.parent_id = sp.parent_id
        return sp

    @contextmanager
    def span(self, name: str, kind: str = "TURN",
             attrs: dict[str, Any] | None = None) -> Iterator[Span]:
        sp = self.start(name, kind, attrs)
        try:
            yield sp
            self.end(sp, ok=True)
        except Exception as exc:  # noqa: BLE001
            self.end(sp, ok=False, message="%s: %s" % (type(exc).__name__, exc))
            raise

    @contextmanager
    def bind(self, trace_id: str, parent_id: str | None) -> Iterator[None]:
        """在子线程/子任务里继承父 span 的 trace 上下文。

        线程局部状态不会自动跨线程传播：压测线程池里的 agent.ask 若不带父上下文，
        会和 press 根 span 拆成互不相关的 trace，可观测性就看不到「批次 → 单次请求」
        的层级。用 bind 包住子任务即可（退出时恢复该线程原来的上下文）。
        """
        old_trace = getattr(self._local, "trace_id", None)
        old_parent = getattr(self._local, "parent_id", None)
        self._local.trace_id = trace_id
        self._local.parent_id = parent_id
        try:
            yield
        finally:
            self._local.trace_id = old_trace
            self._local.parent_id = old_parent

    def reset_trace(self, clear: bool = False) -> None:
        """开始一段全新 trace（例如一次新的压测批次）。

        clear=True 时同时清空已记录的 span 与丢弃计数——压测这类长跑批次
        结束/开始时应当清掉上一批的现场，否则 span 只会一路累积。
        """
        self._local.trace_id = None
        self._local.parent_id = None
        if clear:
            self.clear()

    # ---- 导出 ----
    def spans(self) -> list[Span]:
        return list(self._spans)

    def stats(self) -> dict[str, Any]:
        """容量与截断情况：报告里应当披露「只保留了最近 N 条」。"""
        with self._lock:
            retained = len(self._spans)
        return {"retained": retained, "max_spans": self.max_spans,
                "dropped": self._dropped,
                "truncated": self._dropped > 0}

    def export(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in self._spans]

    def flush(self, path: str | Path) -> str:
        """把全部 span 落成 JSONL。返回写入路径。"""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as f:
            for s in self._spans:
                f.write(json.dumps(s.to_dict(), ensure_ascii=False) + "\n")
        return str(p)

    def clear(self) -> None:
        with self._lock:
            self._spans.clear()
            self._dropped = 0


tracer = TraceRecorder()
