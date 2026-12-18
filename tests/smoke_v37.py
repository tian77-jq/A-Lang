"""社区封闭测试报告 F1–F3 回归（v0.19.10 增补，2026-12-18）。

一位社区成员对 PyPI `alang-dsl 0.18.4` 做了封闭测试（208 项检查通过），留下 3 个 finding。
这份脚本把三条逐一钉死，防止回退：

1. **F1**：`chunk(text, "ontology")` / `eval_chunking(..., chunkers=["ontology"])` 缺参会崩
   （`OntologyChunker.__init__` 的 `ontology_terms` 原先没有默认值）。
   现在：默认空表可裸调；`eval_chunking(..., ontology_terms=[...])` 可透传术语表。
2. **F2**：stock 安装下 `run("帮我比较 LangGraph 和 LlamaIndex")` 报错不提怎么接入；
   现在报错里直接给出 `register(...)` 指引，README 示例也先 `register` 再 `run`。
3. **F3**：`alang alp spec` 只打印「未随包安装」还返回 0；
   现在规范随包（`alang/specs/*.md`，`pyproject.toml` 的 package-data 已列），
   且真缺文件时退出码为 1。

顺带钉住同轮代码质量修复：`ladder._recompute` 改受限 AST 求值后，
数值复算结果不变、恶意表达式被拒绝（不再 `eval()`）。

跑法：python tests/smoke_v37.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang import clear_registry, load, register, run  # noqa: E402
from alang.__main__ import _spec_path, _spec_text  # noqa: E402
from alang.rag import chunk, eval_chunking, eval_knowledge_base  # noqa: E402
from alang.verify.ladder import _recompute  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


DOC = "银川是宁夏首府。西夏陵位于银川西郊。贺兰山在东麓。"
QUERIES = [("首府", "银川是宁夏首府")]


def t_f1_ontology_chunker() -> None:
    """F1：按策略名调 ontology 切片不能缺参崩溃。"""
    chunks = chunk(DOC, "ontology")
    check("F1：chunk(text, 'ontology') 裸调不崩", len(chunks) >= 1 and chunks[0].strategy == "ontology",
          repr(len(chunks)))
    check("F1：无术语表时命中列表为空", chunks[0].meta.get("ontology_hits") == [],
          repr(chunks[0].meta))

    with_terms = chunk(DOC, "ontology", ontology_terms=["银川", "西夏陵"])
    check("F1：显式传 ontology_terms 仍记录命中",
          "银川" in with_terms[0].meta.get("ontology_hits", []), repr(with_terms[0].meta))

    reports = eval_chunking(DOC, QUERIES, chunkers=["ontology"])
    check("F1：eval_chunking(chunkers=['ontology']) 不崩",
          len(reports) == 1 and reports[0].strategy == "ontology", repr(reports))
    mixed = eval_chunking(DOC, QUERIES, chunkers=["sentence", "fixed", "ontology"])
    check("F1：多个 chunker 混用也正常", [r.strategy for r in mixed] == ["sentence", "fixed", "ontology"],
          repr([r.strategy for r in mixed]))
    with_t = eval_chunking(DOC, QUERIES, chunkers=["ontology"], ontology_terms=["银川", "西夏陵"])
    check("F1：eval_chunking 可透传 ontology_terms",
          len(with_t) == 1 and with_t[0].n_chunks >= 1, repr(with_t))
    kb = eval_knowledge_base([DOC], ontology=["银川"], domain="文旅")
    check("F1：eval_knowledge_base 既有路径不受影响", kb is not None)


def t_f2_register_hint() -> None:
    """F2：stock 安装下裸框架名的报错必须直接告诉人 register() 怎么用。"""
    try:
        load("LangGraph")
    except ValueError as exc:
        msg = str(exc)
        check("F2：load('LangGraph') 抛可操作的 ValueError",
              "未知后端" in msg and "register(" in msg, msg[:120])
    else:
        check("F2：load('LangGraph') 抛可操作的 ValueError", False, "没有抛错")

    clear_registry()
    try:
        run("帮我比较 LangGraph 和 LlamaIndex",
            questions=[("预算", {"decision": "ANSWER"})], use_cloud=False)
    except ValueError as exc:
        check("F2：run 比较裸框架名时提示 register()", "register(" in str(exc), str(exc)[:120])
    except Exception as exc:  # noqa: BLE001 - 其他异常说明路径不对
        check("F2：run 比较裸框架名时提示 register()", False, "%s: %s" % (type(exc).__name__, exc))
    else:
        check("F2：run 比较裸框架名时提示 register()", False, "没有抛错")
    finally:
        clear_registry()

    try:
        register("LangGraph", "mock")
        register("LlamaIndex", "mock")
        res = run("帮我比较 LangGraph 和 LlamaIndex",
                  questions=[("预算", {"decision": "ANSWER"})], use_cloud=False)
        check("F2：先 register 再 run 可跑通（README 示例）",
              type(res).__name__ == "CompareReport", type(res).__name__)
    except Exception as exc:  # noqa: BLE001
        check("F2：先 register 再 run 可跑通（README 示例）", False,
              "%s: %s" % (type(exc).__name__, exc))
    finally:
        clear_registry()


def t_f3_spec_bundled() -> None:
    """F3：ALP/AER 规范随包可读，CLI 退出码与是否真的有规范一致。"""
    for fn in ("ALP_SPEC.md", "AER_SPEC.md"):
        text = _spec_text(fn)
        check("F3：%s 可读且非占位提示" % fn,
              "未随包安装" not in text and len(text) > 1000, "len=%d" % len(text))
    pkg_spec = ROOT / "alang" / "specs" / "ALP_SPEC.md"
    check("F3：包内 alang/specs/ALP_SPEC.md 存在", pkg_spec.is_file(), str(pkg_spec))
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    check("F3：pyproject package-data 列出 specs/*.md", "specs/*.md" in pyproject)
    proc = subprocess.run([sys.executable, "-m", "alang", "alp", "spec"],
                          capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
    check("F3：alp spec 退出码 0 且打印正文",
          proc.returncode == 0 and "ALP" in proc.stdout and "未随包安装" not in proc.stdout,
          "rc=%s out=%s" % (proc.returncode, proc.stdout[:60]))


def t_recompute_no_eval() -> None:
    """同轮质量修复：独立复算改用受限 AST 求值，结果不变且拒绝任意代码。"""
    cases = [("(128 + 372) * 3 / 5", 300.0), ("2400 * 0.15", 360.0),
             ("gcd(84, 126)", 42.0), ("2**10 + 3**5", 1267.0),
             ("mean([12, 18, 27, 33])", 22.5)]
    for expr, want in cases:
        got = _recompute(expr)
        check("复算：%s = %s" % (expr, want), abs(got - want) < 1e-9, "got=%r" % (got,))
    for bad in ("__import__('os').system('echo pwn')", "open('x')", "(1).__class__"):
        try:
            _recompute(bad)
        except Exception:  # noqa: BLE001 - 任意异常都算拒绝
            check("复算：恶意表达式被拒绝 %s" % bad[:18], True)
        else:
            check("复算：恶意表达式被拒绝 %s" % bad[:18], False, "竟然求值成功")


def main() -> int:
    t_f1_ontology_chunker()
    t_f2_register_hint()
    t_f3_spec_bundled()
    t_recompute_no_eval()
    print()
    if FAILS:
        print("❌ %d 项失败：" % len(FAILS))
        for f in FAILS:
            print("   - " + f)
        return 1
    print("✅ 社区报告 F1–F3 回归全过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())