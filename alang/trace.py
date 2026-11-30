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
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator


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
    """

    def __init__(self) -> None:
        self._spans: list[Span] = []
        self._lock = threading.Lock()
        self._local = threading.local()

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

    def reset_trace(self) -> None:
        """开始一段全新 trace（例如一次新的压测批次）。"""
        self._local.trace_id = None
        self._local.parent_id = None

    # ---- 导出 ----
    def spans(self) -> list[Span]:
        return list(self._spans)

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


tracer = TraceRecorder()
