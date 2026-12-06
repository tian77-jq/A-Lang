"""正式评测桥 —— 把套件跑在被测对象上，出报告。

    list_suites()                  # 有哪些套件可跑
    list_agents()                  # 有哪些评测中心适配器可 import
    eval_suite(agent, "safety_guard", repeat=3)   # 跑套件，出报告

执行引擎两级：
  1. 装了外置评测中心（ALANG_EVALCENTER 指向含 core/ 的仓库）→ 用它（能力最全）；
  2. 没装 → 用语言自带的 alang.suite（纯标准库，指标同名、报告同构）。
于是 `pip install alang-dsl` 的用户也能直接 eval_suite，不会 ImportError。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Iterable


def _root() -> Path:
    # 独立仓库：ALANG_EVALCENTER 指向评测中心根目录；未设置则回退 alang/ 上层（旧内嵌布局）
    env = os.environ.get("ALANG_EVALCENTER")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[1]


def _core_available(root: Path | None = None) -> bool:
    base = root or _root()
    return (base / "core" / "suite.py").is_file()


def _ensure_path() -> Path:
    root = _root()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    return root


def _builtin_suites_dir() -> Path:
    """随包分发的内置套件目录（pip 装完就有，用户无需准备）。"""
    return Path(__file__).resolve().parent / "suites"


def list_suites() -> list[str]:
    """列出可用套件 id：内置（随包） + 评测中心 suites/ + 当前目录 suites/。"""
    found: set[str] = set()
    for base in (_builtin_suites_dir(), _root() / "suites", Path.cwd() / "suites"):
        try:
            found |= {p.parent.name for p in base.glob("*/suite.json")}
        except OSError:
            continue
    return sorted(found)


def list_agents() -> list[str]:
    root = _root()
    adapters = root / "adapters"
    if not adapters.is_dir():
        return []
    return sorted(p.name for p in adapters.iterdir()
                  if p.is_dir() and (p / "adapter.py").exists()
                  and not p.name.startswith(("_", ".")))


def resolve_suite_path(suite_ref: str | Path) -> Path:
    """把「套件 id / suite.json 路径 / suites 目录」统一解析成 suite.json 路径。"""
    p = Path(suite_ref)
    if p.is_file():
        return p
    if p.is_dir() and (p / "suite.json").is_file():
        return p / "suite.json"
    for base in (_builtin_suites_dir(), _root() / "suites", Path.cwd() / "suites"):
        cand = base / str(suite_ref) / "suite.json"
        if cand.is_file():
            return cand
    raise FileNotFoundError(
        "找不到套件 %r：既不是文件，也不在 %s/suites/ 下。" % (str(suite_ref), _root()))


def eval_suite(agent_or_spec: Any, suite_id: str, *,
               out_dir: str | Path | None = None,
               quiet: bool = False, repeat: int = 1,
               case_ids: Iterable[str] | None = None,
               tags: Iterable[str] | None = None,
               limit: int | None = None,
               timeout_s: float = 180.0,
               seed: int = 2027) -> Any:
    """跑一次套件，产出 result.json + report.md。

    - agent_or_spec：Agent 对象，或评测中心适配器名（字符串）。
    - 有 core 走 core.runner（支持适配器字符串）；没有 core 走原生引擎（要求 Agent 对象）。
    """
    root = _ensure_path()
    has_core = _core_available(root)

    if not has_core and (agent_or_spec is None or isinstance(agent_or_spec, str)):
        # 原生引擎在进程内跑，必须拿到 Agent 对象；给一句能直接照做的指引，
        # 而不是让用户对着 FileNotFoundError / "NoneType is not callable" 猜。
        raise RuntimeError(
            "当前未安装外置评测中心（core 包），无法用适配器名或 None 评测。"
            "请传入 Agent 对象（load(...) / load_agent(url) / api_agent(...) / mock_agent()），"
            "或设置 ALANG_EVALCENTER 指向评测中心仓库根目录。")

    try:
        suite_path = resolve_suite_path(suite_id)
    except FileNotFoundError as exc:
        raise RuntimeError("%s 现有套件：%s" % (exc, ", ".join(list_suites()) or "（无）")) from exc

    if not has_core:
        return _eval_native(agent_or_spec, suite_path, out_dir=out_dir, quiet=quiet,
                            repeat=repeat, case_ids=case_ids, tags=tags,
                            limit=limit, timeout_s=timeout_s)

    from core.report import render_run_md
    from core.runner import run_suite as core_run_suite
    from core.suite import load_suite

    spec = getattr(agent_or_spec, "adapter_spec", None) or agent_or_spec
    suite = load_suite(suite_path)
    out = Path(out_dir) if out_dir else root / "runs"

    result = core_run_suite(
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


def _eval_native(agent: Any, suite_path: Path, *, out_dir: str | Path | None,
                 quiet: bool, repeat: int, case_ids: Iterable[str] | None,
                 tags: Iterable[str] | None, limit: int | None,
                 timeout_s: float) -> Any:
    """无评测中心时的原生执行路径（不打印广告，只回结果 + 报告路径）。"""
    from .suite import load_suite as load_native
    from .suite import run_suite

    if isinstance(agent, str):
        raise RuntimeError(
            "当前未安装外置评测中心（core 包），不能用适配器名 %r 评测；"
            "请改为传入 Agent 对象（load(...) / load_agent(url) / api_agent(...)），"
            "或设置 ALANG_EVALCENTER 指向评测中心仓库根目录。" % agent)

    suite = load_native(suite_path)
    out = Path(out_dir) if out_dir else Path.cwd() / "runs"
    result = run_suite(suite, agent, out_dir=out, case_ids=case_ids, tags=tags,
                       limit=limit, repeat=repeat, quiet=quiet,
                       timeout_s=timeout_s)
    m = result.metrics
    lat = m.get("latency") or {}
    if not quiet:
        print("套件 %s v%s → %s：通过率 %.1f%%（%d 例）  平均/P95 延迟 %.1f/%.1f ms" % (
            suite.id, suite.version, result.meta.adapter_name,
            m.get("pass_rate", 0) * 100, m.get("n_cases", 0),
            lat.get("mean_ms", 0), lat.get("p95_ms", 0)))
        notes = ["套件告警：" + w for w in (m.get("suite_warnings") or [])]
        if m.get("cases_without_checks"):
            notes.append("⚠ %d 条用例没有任何判分规则，已按失败计" % m["cases_without_checks"])
        if m.get("contract_violations"):
            notes.append("⚠ %d 条用例的后端返回值违反 Answer 契约" % m["contract_violations"])
        mt = m.get("multi_turn") or {}
        if mt.get("cases_last_turn_only"):
            notes.append("⚠ %d 条多轮用例只判了末轮（未写 expect_turns）"
                         % mt["cases_last_turn_only"])
        run_dir = out / result.meta.run_id
        notes.append("报告：%s" % (run_dir / "report.md"))
        if (run_dir / "report.html").exists():
            notes.append("HTML 报告：%s" % (run_dir / "report.html"))
        print("\n".join("  " + x for x in notes))
    return result
