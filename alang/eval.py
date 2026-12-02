"""正式评测桥 —— 把 A语言接回评测中心的套件与执行器。

    list_suites()                  # 有哪些套件可跑
    list_agents()                  # 有哪些评测中心适配器可 import
    eval_suite(agent, "safety_guard", repeat=3)   # 走正式评测引擎，出报告

这里才惰性导入 core.*，因此语言本体（agent/press/venv/trace）可独立于评测中心运行。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Iterable

from .agent import Agent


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


def list_suites() -> list[str]:
    root = _root()
    return sorted(p.parent.name for p in (root / "suites").glob("*/suite.json"))


def list_agents() -> list[str]:
    root = _root()
    adapters = root / "adapters"
    if not adapters.is_dir():
        return []
    return sorted(p.name for p in adapters.iterdir()
                  if p.is_dir() and (p / "adapter.py").exists()
                  and not p.name.startswith(("_", ".")))


def eval_suite(agent_or_spec: Any, suite_id: str, *,
               out_dir: str | Path | None = None,
               quiet: bool = False, repeat: int = 1,
               case_ids: Iterable[str] | None = None,
               tags: Iterable[str] | None = None,
               limit: int | None = None,
               timeout_s: float = 180.0,
               seed: int = 2027) -> Any:
    """用评测中心的正式引擎跑一次套件，产出 result.json + report.md。

    评测中心（core 包）是**可选外置依赖**：未安装/未指向时，这里给出清晰指引而非
    裸 ImportError 崩溃。用 ALANG_EVALCENTER 环境变量指向评测中心仓库根目录即可。
    """
    root = _ensure_path()
    try:
        from core.report import render_run_md
        from core.runner import run_suite
        from core.suite import load_suite
    except ImportError as exc:
        raise RuntimeError(
            "套件评测依赖外置评测中心（core 包），当前未找到。请设置环境变量 "
            "ALANG_EVALCENTER 指向评测中心仓库根目录（内含 core/ 与 suites/）。"
            "原始错误：%s" % (exc,)
        ) from exc

    spec = getattr(agent_or_spec, "adapter_spec", None) or agent_or_spec
    suite = load_suite(root / "suites" / suite_id / "suite.json")
    out = Path(out_dir) if out_dir else root / "runs"

    result = run_suite(
        suite, str(spec), out_dir=out, timeout_s=timeout_s,
        case_ids=list(case_ids) if case_ids else None,
        tags=list(tags) if tags else None,
        limit=limit, seed=seed, quiet=quiet, repeat=repeat,
    )

    run_dir = out / result.meta.run_id
    md = render_run_md(result, suite)
    (run_dir / "report.md").write_text(md, encoding="utf-8")

    m = result.metrics
    lat = m.get("latency") or {}
    print("套件 %s v%s → %s：通过率 %s（%d 例）  平均/P95 延迟 %s/%s ms" % (
        suite.id, suite.version, result.meta.adapter_name,
        m.get("pass_rate"), m.get("n_cases") or m.get("n") or 0,
        lat.get("mean_ms"), lat.get("p95_ms")))
    print("报告：", run_dir / "report.md")
    return result
