"""把评测中心适配器接入 A语言（惰性导入，语言本体不依赖评测中心）。

load("cement_sales") 时才会把 core/adapters 挂进来，把评测中心的 Response
翻译成 A语言的 Answer。这样语言可独立运行（含 mock 后端），评测中心只是后端之一。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from .agent import Agent, Answer


def _root() -> Path:
    # 独立仓库：ALANG_EVALCENTER 指向评测中心根目录；未设置则回退 alang/ 上层（旧内嵌布局）
    env = os.environ.get("ALANG_EVALCENTER")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[1]


def _ensure_path() -> Path:
    root = _root()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    return root


def evalcenter_available() -> bool:
    """评测中心是否可接入：core 包能被找到（只探测，不真正导入，无副作用）。

    0.19.1 起 load() 先问这一句，避免把「适配器名写错」拖成
    ModuleNotFoundError: No module named 'core' —— 那个报错对用户毫无指向性。
    """
    import importlib.util

    root = _root()
    if not root.is_dir():
        return False
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    importlib.invalidate_caches()
    try:
        return importlib.util.find_spec("core") is not None
    except (ImportError, ValueError):
        return False


def adapter_agent(spec: str) -> Agent:
    root = _ensure_path()
    try:
        from core.contracts import Case, RunContext, Usage  # noqa: F401
        from core.runner import load_adapter
    except ModuleNotFoundError as exc:
        # core 缺失或缺子模块：转成可操作的 ValueError，CLI 会打印「执行失败：…」而非栈
        raise ValueError(
            "评测中心适配器不可用（%s）：请设置 ALANG_EVALCENTER 指向含 core 包的目录，"
            "或改用 mock / http(s):// / mcp:// / 适配器 .py 文件" % exc) from exc

    cls = load_adapter(spec)
    inst = cls()
    name = str(getattr(inst, "name", spec))
    version = str(getattr(inst, "version", "?"))

    def backend(question: str, turns: list[str] | None = None,
                session: str | None = None, **kw: Any) -> Answer:
        case = Case(id=session or "alang-adhoc", input=question, turns=turns or [question])
        ctx = RunContext(run_id="alang", suite_id="alang", work_dir=str(root))
        resp = inst.invoke(case, ctx)
        usage = resp.usage
        return Answer(
            text=resp.text, decision=resp.decision, blocked=resp.blocked,
            citations=list(resp.citations or []), tool_calls=list(resp.tool_calls or []),
            latency_ms=resp.latency_ms,
            usage=({"tokens_in": usage.tokens_in, "tokens_out": usage.tokens_out,
                    "cost_yuan": usage.cost_yuan, "calls": usage.calls}
                   if isinstance(usage, Usage) else {}),
            error=resp.error, raw=dict(resp.raw or {}),
            intent=(resp.raw or {}).get("intent"),
        )

    def _describe() -> dict[str, Any]:
        try:
            return inst.describe()
        except Exception as exc:  # noqa: BLE001
            return {"describe_error": "%s: %s" % (type(exc).__name__, exc)}

    def _health() -> dict[str, Any]:
        try:
            return inst.health()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}

    def _reset(session: str | None = None) -> None:
        try:
            inst.reset(session or "alang")
        except Exception:  # noqa: BLE001  # 刻意忽略：reset 是可选能力，失败不影响主流程
            pass

    def _close() -> None:
        close = getattr(inst, "close", None)
        if close:
            try:
                close()
            except Exception:  # noqa: BLE001  # 刻意忽略：退出阶段收尾失败无需上报
                pass

    return Agent(backend, name=name, version=version,
                 describe=_describe, health=_health, reset=_reset, close=_close,
                 adapter_spec=spec, thread_safe=False)
