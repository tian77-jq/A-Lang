#!/usr/bin/env python
"""代码质量体检（纯标准库，AST 静态分析）—— 不用装 ruff/flake8/mypy。

用法：
    python tools/quality.py                     # 体检 alang/ + tools/ ，打印摘要
    python tools/quality.py --path alang        # 只体检一个目录
    python tools/quality.py --json out.json --md out.md
    python tools/quality.py --strict            # 有 error 级问题则退出码 1

检查项（每条都给了「为什么这是问题」）：
  E001 语法错误            —— 连 compile 都过不了，运行必崩
  E002 模块 docstring 缺失 —— 公共库不讲清用途，使用者只能读代码猜
  E003 __all__ 指向不存在的名字 —— `from alang import *` 会 ImportError
  E004 未使用的导入        —— 死代码，误导读者以为有依赖
  E005 重名函数/类         —— 后定义静默覆盖前定义，通常是复制粘贴事故
  W101 可变默认参数        —— list/dict/set 默认值跨调用共享，经典隐蔽 bug
  W102 裸 except           —— 连 KeyboardInterrupt 一起吞，排障时无迹可寻
  W103 except 后 pass 静默 —— 同上，且把错误变成「看起来正常」
  W104 函数过长（>80 行）  —— 认知负担，通常意味着该拆
  W105 分支过多（>18）     —— 圈复杂度高，测试难覆盖
  W106 行过长（>120 列）   —— 终端/评审不可读
  W107 模块级重量级导入    —— torch/numpy 等应惰性导入，否则零依赖承诺失效
  W108 eval/exec 直接调用  —— 注入风险
  W109 TODO/FIXME 残留     —— 未完成事项没有跟踪
  I201 print 出现在库模块  —— 库不该污染调用方 stdout（CLI/脚本除外）

评分：每个 error -6 分、warning -2 分、info -0.5 分，基线 100，下限 0。
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

HEAVY_MODULES = {"torch", "numpy", "transformers", "peft", "pandas", "scipy",
                 "sklearn", "tensorflow", "jax", "onnxruntime", "vllm"}
MAX_FUNC_LINES = 80
MAX_BRANCHES = 18
MAX_LINE = 120
PRINT_ALLOWED = {"__main__.py", "server.py", "webui.py", "launcher.py", "nl.py"}


@dataclass
class Issue:
    code: str
    level: str          # error | warning | info
    path: str
    line: int
    message: str
    hint: str = ""

    def as_dict(self) -> dict[str, object]:
        return {"code": self.code, "level": self.level, "path": self.path,
                "line": self.line, "message": self.message, "hint": self.hint}


@dataclass
class FileStats:
    path: str
    lines: int = 0
    code_lines: int = 0
    comment_lines: int = 0
    funcs: int = 0
    classes: int = 0
    max_func_lines: int = 0
    max_branches: int = 0
    docstring_ratio: float = 0.0


@dataclass
class Report:
    files: list[FileStats] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    scanned: int = 0

    def count(self, level: str) -> int:
        return sum(1 for i in self.issues if i.level == level)

    @property
    def score(self) -> float:
        """分组扣分 + 组内封顶：少量问题不会把分数打到 0，便于跨版本纵向比较。

        权重按「真实风险」区分：语法/导入/语义错误最重，纯风格项最轻。
        """
        weight = {"error": 6.0, "warning": 2.0, "info": 0.5}
        cap = {"error": 60.0, "warning": 28.0, "info": 8.0}
        code_weight = {"W106": 0.4, "I201": 0.3, "I202": 0.2, "W109": 0.5}
        lost = 0.0
        for level, limit in cap.items():
            sub = sum(weight[level] * code_weight.get(i.code, 1.0)
                      for i in self.issues if i.level == level)
            lost += min(limit, sub)
        return round(max(0.0, 100.0 - lost), 2)

    @property
    def correctness(self) -> float:
        """正确性分（只看 error 级）：导入/语法/语义问题，100 表示「装得上、跑得对」。"""
        return round(max(0.0, 100.0 - 10.0 * self.count("error")), 2)

    @property
    def maintainability(self) -> float:
        """可维护性分（只看 warning 级）：长函数/长行/静默异常等，属于技术债。"""
        weight = {"W106": 0.4, "W109": 0.5}
        sub = sum(2.0 * weight.get(i.code, 1.0)
                  for i in self.issues if i.level == "warning")
        return round(max(0.0, 100.0 - min(70.0, sub)), 2)

    @property
    def grade(self) -> str:
        s = self.score
        if s >= 95:
            return "A+"
        if s >= 90:
            return "A"
        if s >= 80:
            return "B"
        if s >= 70:
            return "C"
        return "D"

    def to_dict(self) -> dict[str, object]:
        by_code: dict[str, int] = {}
        for i in self.issues:
            by_code[i.code] = by_code.get(i.code, 0) + 1
        return {
            "generated_at": date.today().isoformat(),
            "scanned_files": self.scanned,
            "score": self.score,
            "correctness": self.correctness,
            "maintainability": self.maintainability,
            "grade": self.grade,
            "counts": {lv: self.count(lv) for lv in ("error", "warning", "info")},
            "by_code": dict(sorted(by_code.items())),
            "totals": {
                "lines": sum(f.lines for f in self.files),
                "code_lines": sum(f.code_lines for f in self.files),
                "funcs": sum(f.funcs for f in self.files),
                "classes": sum(f.classes for f in self.files),
            },
            "worst_files": [
                {"path": f.path, "max_func_lines": f.max_func_lines,
                 "max_branches": f.max_branches, "lines": f.lines}
                for f in sorted(self.files, key=lambda x: -x.max_func_lines)[:8]
            ],
            "issues": [i.as_dict() for i in self.issues],
        }

    def to_markdown(self) -> str:
        d = self.to_dict()
        out = [
            "# 代码质量体检报告（%s）" % d["generated_at"],
            "",
            "**评分 %s / 100（%s 级）**　扫描 %d 个文件、%d 行代码" % (
                d["score"], d["grade"], d["scanned_files"], d["totals"]["code_lines"]),
            "",
            "拆开看：**正确性 %s / 100**（error 级，影响能否安装运行）、"
            "**可维护性 %s / 100**（warning 级，技术债）。" % (
                d["correctness"], d["maintainability"]),
            "",
            "| 级别 | 数量 | 含义 |",
            "|---|---|---|",
            "| error | %d | 会导致运行/导入失败或语义错误，必须修 |" % d["counts"]["error"],
            "| warning | %d | 隐蔽 bug 或可维护性风险，建议修 |" % d["counts"]["warning"],
            "| info | %d | 风格/整洁度提示 |" % d["counts"]["info"],
            "",
            "## 问题分布",
            "",
            "| 检查项 | 数量 |",
            "|---|---|",
        ]
        for code, n in d["by_code"].items():
            out.append("| %s | %d |" % (code, n))
        out += ["", "## 最长的函数所在文件", "",
                "| 文件 | 最长函数行数 | 最大分支数 | 文件行数 |", "|---|---|---|---|"]
        for w in d["worst_files"]:
            out.append("| %s | %d | %d | %d |" % (
                w["path"], w["max_func_lines"], w["max_branches"], w["lines"]))
        if self.issues:
            out += ["", "## 问题明细（前 120 条）", "",
                    "| 级别 | 检查项 | 位置 | 说明 |", "|---|---|---|---|"]
            for i in self.issues[:120]:
                out.append("| %s | %s | %s:%d | %s |" % (
                    i.level, i.code, i.path, i.line, i.message.replace("|", "\\|")))
        return "\n".join(out) + "\n"


def _module_docstring(tree: ast.Module) -> bool:
    return (isinstance(tree.body[0], ast.Expr)
            and isinstance(tree.body[0].value, ast.Constant)
            and isinstance(tree.body[0].value.value, str))


def _docstring_ratio(tree: ast.Module) -> float:
    nodes = [n for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    if not nodes:
        return 1.0
    with_doc = sum(1 for n in nodes if ast.get_docstring(n))
    return round(with_doc / len(nodes), 3)


def _refs_in_source(src: str, name: str) -> int:
    """粗粒度判断名字是否在源码其它位置出现（用于未使用导入判定）。"""
    return len([m for m in _iter_name_occurrences(src, name)])


def _iter_name_occurrences(src: str, name: str):
    idx = 0
    while True:
        idx = src.find(name, idx)
        if idx < 0:
            return
        yield idx
        idx += len(name)


def _branches(node: ast.AST) -> int:
    kinds = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With,
             ast.AsyncWith, ast.BoolOp, ast.IfExp)
    return sum(1 for n in ast.walk(node) if isinstance(n, kinds))


def _defined_names(tree: ast.AST) -> set[str]:
    """模块顶层定义的名字（函数/类/赋值/导入），用于 __all__ 与未使用导入判定。"""
    defined: set[str] = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(n.name)
        elif isinstance(n, ast.Assign):
            defined.update(t.id for t in n.targets if isinstance(t, ast.Name))
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            defined.update((a.asname or a.name).split(".")[0] for a in n.names)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            defined.add(n.target.id)
    return defined


def _all_names(node: ast.Assign) -> list[str] | None:
    """把 __all__ = [...] 解析成名字列表；不是字面量列表则返回 None。"""
    try:
        names = ast.literal_eval(node.value)
    except (ValueError, SyntaxError):
        return None
    if not isinstance(names, (list, tuple)):
        return None
    return [x for x in names if isinstance(x, str)]


class _FileCheck:
    """单个文件的检查上下文。

    拆成「行级 / 模块级 / 节点级」三组方法，每组只关心一类规则；
    check_file() 只是把它跑一遍。这样规则增删不会再把单函数撑到 170 行。
    """

    def __init__(self, path: Path, rel: str) -> None:
        self.path = path
        self.rel = rel
        self.stats = FileStats(path=rel)
        self.issues: list[Issue] = []
        self.raw = path.read_text(encoding="utf-8", errors="replace")
        self.src_lines = self.raw.splitlines()
        self.stats.lines = len(self.src_lines)
        self.stats.code_lines = sum(
            1 for ln in self.src_lines if ln.strip() and not ln.strip().startswith("#"))
        self.stats.comment_lines = sum(
            1 for ln in self.src_lines if ln.strip().startswith("#"))

    def add(self, code: str, level: str, line: int, message: str, fix: str) -> None:
        self.issues.append(Issue(code, level, self.rel, line, message, fix))

    # ---- 行级 ----------------------------------------------------------
    def check_lines(self) -> None:
        for i, ln in enumerate(self.src_lines, 1):
            if len(ln) > MAX_LINE:
                self.add("W106", "warning", i,
                         "行过长（%d 列 > %d）" % (len(ln), MAX_LINE),
                         "拆行或用括号换行")
            stripped = ln.strip()
            if not stripped.startswith("#"):
                continue
            for kw in ("TODO", "FIXME", "XXX"):
                if kw in stripped:
                    self.add("W109", "info", i, "残留 %s 注释" % kw,
                             "要么修，要么建成 issue")
                    break

    def parse(self) -> ast.AST | None:
        try:
            return ast.parse(self.raw, filename=str(self.path))
        except SyntaxError as exc:
            self.add("E001", "error", exc.lineno or 0,
                     "语法错误：%s" % exc.msg, "先修语法再看其它")
            return None

    # ---- 模块级 --------------------------------------------------------
    def check_module_doc(self, tree: ast.AST) -> None:
        if not _module_docstring(tree):
            self.add("E002", "error", 1, "缺少模块 docstring",
                     "补一句「这个模块负责什么」")
        self.stats.docstring_ratio = _docstring_ratio(tree)

    def check_dunder_all(self, tree: ast.AST, defined: set[str]) -> set[str]:
        """__all__ 里写了但没定义的名字会让 import * 直接失败。"""
        exported: set[str] = set()
        for n in tree.body:
            if not (isinstance(n, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "__all__" for t in n.targets)):
                continue
            names = _all_names(n)
            if names is None:
                continue
            exported.update(names)
            for name in names:
                if name not in defined:
                    self.add("E003", "error", n.lineno,
                             "__all__ 中的 %r 未定义" % name,
                             "会导致 import * 失败")
        return exported

    def check_unused_imports(self, tree: ast.AST, exported: set[str]) -> None:
        body_names: set[str] = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Name):
                body_names.add(n.id)
            elif isinstance(n, ast.Attribute):
                cur = n
                while isinstance(cur, ast.Attribute):
                    cur = cur.value
                if isinstance(cur, ast.Name):
                    body_names.add(cur.id)
        for n in tree.body:
            if not isinstance(n, (ast.Import, ast.ImportFrom)):
                continue
            for a in n.names:
                local = (a.asname or a.name).split(".")[0]
                if a.name == "*" or local == "annotations" or local in exported:
                    continue
                if local not in body_names:
                    self.add("E004", "error", n.lineno,
                             "未使用的导入 %r" % local, "删掉它")

    def check_duplicates(self, tree: ast.AST) -> None:
        seen: dict[str, int] = {}
        for n in tree.body:
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if n.name in seen:
                self.add("E005", "error", n.lineno,
                         "%r 重复定义（首次在第 %d 行）" % (n.name, seen[n.name]),
                         "后者静默覆盖前者")
            seen[n.name] = n.lineno

    def check_heavy_imports(self, tree: ast.AST) -> None:
        for n in tree.body:
            if isinstance(n, ast.Import):
                mods = [a.name.split(".")[0] for a in n.names]
            elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
                mods = [n.module.split(".")[0]]
            else:
                continue
            for m in mods:
                if m in HEAVY_MODULES:
                    self.add("W107", "warning", n.lineno,
                             "模块级导入重量级依赖 %r" % m,
                             "移到函数内惰性导入，保持零依赖可安装")

    # ---- 节点级 --------------------------------------------------------
    def check_function(self, n: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.stats.funcs += 1
        end = getattr(n, "end_lineno", n.lineno) or n.lineno
        flen = end - n.lineno + 1
        br = _branches(n)
        self.stats.max_func_lines = max(self.stats.max_func_lines, flen)
        self.stats.max_branches = max(self.stats.max_branches, br)
        if flen > MAX_FUNC_LINES:
            self.add("W104", "warning", n.lineno,
                     "函数 %s 过长（%d 行 > %d）" % (n.name, flen, MAX_FUNC_LINES),
                     "按「取数/计算/输出」拆开")
        if br > MAX_BRANCHES:
            self.add("W105", "warning", n.lineno,
                     "函数 %s 分支过多（%d > %d）" % (n.name, br, MAX_BRANCHES),
                     "抽小函数或查表")
        self.check_mutable_defaults(n)

    def check_mutable_defaults(self, n: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        args = n.args.posonlyargs + n.args.args + n.args.kwonlyargs
        for a, default in zip(args[len(args) - len(n.args.defaults):],
                              n.args.defaults):
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self.add("W101", "warning", n.lineno,
                         "%s 的参数 %r 用了可变默认值" % (n.name, a.arg),
                         "改 None + 函数内初始化")

    def check_except(self, n: ast.ExceptHandler) -> None:
        if n.type is None:
            self.add("W102", "warning", n.lineno, "裸 except",
                     "写明异常类型，别吞 KeyboardInterrupt")
            return
        if not (len(n.body) == 1 and isinstance(n.body[0], ast.Pass)):
            return
        line_no = n.body[0].lineno
        pass_text = self._line(line_no)
        if "刻意忽略" in pass_text or "刻意忽略" in self._line(n.lineno):
            self.add("I202", "info", n.lineno, "已注明理由的静默忽略",
                     "保持注释与理由同步")
        else:
            self.add("W103", "warning", n.lineno,
                     "except 后直接 pass（错误被静默吞掉）",
                     "至少记日志、返回兜底值，或注明「刻意忽略：原因」")

    def _line(self, no: int) -> str:
        return self.src_lines[no - 1] if 0 < no <= len(self.src_lines) else ""

    def check_call(self, n: ast.Call) -> None:
        if not isinstance(n.func, ast.Name):
            return
        if n.func.id in ("eval", "exec"):
            self.add("W108", "warning", n.lineno,
                     "直接调用 %s()（注入风险）" % n.func.id,
                     "改 ast.literal_eval 或沙箱")
        elif n.func.id == "print" and self.path.name not in PRINT_ALLOWED \
                and not self.rel.startswith("tools/"):
            self.add("I201", "info", n.lineno, "库模块里 print 到 stdout",
                     "改用返回报告对象")

    def check_nodes(self, tree: ast.AST) -> None:
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.check_function(n)
            elif isinstance(n, ast.ClassDef):
                self.stats.classes += 1
            elif isinstance(n, ast.ExceptHandler):
                self.check_except(n)
            elif isinstance(n, ast.Call):
                self.check_call(n)

    # ---- 入口 ----------------------------------------------------------
    def run(self) -> tuple[FileStats, list[Issue]]:
        self.check_lines()
        tree = self.parse()
        if tree is None:
            return self.stats, self.issues
        self.check_module_doc(tree)
        exported = self.check_dunder_all(tree, _defined_names(tree))
        self.check_unused_imports(tree, exported)
        self.check_duplicates(tree)
        self.check_heavy_imports(tree)
        self.check_nodes(tree)
        return self.stats, self.issues


def check_file(path: Path, rel: str) -> tuple[FileStats, list[Issue]]:
    """体检单个文件：行级 → 模块级 → 节点级，返回统计与问题清单。"""
    return _FileCheck(path, rel).run()


def scan(paths: list[Path], base: Path) -> Report:
    rep = Report()
    for root in paths:
        files = sorted(root.rglob("*.py")) if root.is_dir() else [root]
        for f in files:
            if "__pycache__" in f.parts:
                continue
            rel = str(f.relative_to(base)) if f.is_relative_to(base) else str(f)
            stats, issues = check_file(f, rel.replace("\\", "/"))
            rep.files.append(stats)
            rep.issues.extend(issues)
            rep.scanned += 1
    rep.issues.sort(key=lambda i: ({"error": 0, "warning": 1, "info": 2}[i.level],
                                   i.path, i.line))
    return rep


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="quality", description="纯标准库代码质量体检")
    p.add_argument("--path", action="append", default=None,
                   help="体检目录/文件（可重复；默认 alang 与 tools）")
    p.add_argument("--json", default=None, help="写出 JSON 报告")
    p.add_argument("--md", default=None, help="写出 Markdown 报告")
    p.add_argument("--strict", action="store_true", help="有 error 级问题时退出码 1")
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args(argv)

    base = Path(__file__).resolve().parents[1]
    if args.path:
        targets = [Path(x) for x in args.path]
    else:
        # 源码树里体检 alang/ + tools/；pip 安装后没有 tools/，就只体检 alang/
        targets = [base / "alang", base / "tools"]
    targets = [t for t in targets if t.exists()]
    if not targets:
        targets = [Path(__file__).resolve().parent]
        if args.path:
            print("指定的路径都不存在：%s" % ", ".join(args.path))
            return 2
    rep = scan(targets, base)

    if not args.quiet:
        print("代码质量体检：%d 个文件 / %d 行代码" % (
            rep.scanned, sum(f.lines for f in rep.files)))
        print("  评分 %.2f（%s）  正确性 %.2f / 可维护性 %.2f  error=%d warning=%d info=%d" % (
            rep.score, rep.grade, rep.correctness, rep.maintainability,
            rep.count("error"), rep.count("warning"), rep.count("info")))
        for i in rep.issues[:15]:
            print("  [%s %s] %s:%d %s" % (i.level[0].upper(), i.code,
                                          i.path, i.line, i.message))
        if len(rep.issues) > 15:
            print("  … 共 %d 条（用 --json/--md 看全量）" % len(rep.issues))

    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep.to_dict(), ensure_ascii=False, indent=2),
                       encoding="utf-8")
        if not args.quiet:
            print("JSON:", out)
    if args.md:
        out = Path(args.md)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rep.to_markdown(), encoding="utf-8")
        if not args.quiet:
            print("Markdown:", out)

    if args.strict and rep.count("error") > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
