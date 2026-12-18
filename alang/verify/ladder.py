# -*- coding: utf-8 -*-
"""断言阶梯 L0-L5 与 A-Lang 评分复刻。

L0 Liveness     进程活着、没有抛异常
L1 Format       给出 ANSWER 且无错误（最常见的"通过率"口径）
L2 Topicality   答案命中题面主题词（关键词包含）
L3 Correctness  所有必需事实出现 / 数值相等 / 代码结构齐备
L4 Provenance   出处记录存在且指向正确文档
L5 Verification 可执行验证：跑单测、独立复算、引文支撑、反矛盾
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import operator
import os
import re
import subprocess
import sys
import tempfile

LEVELS = ["L0", "L1", "L2", "L3", "L4", "L5"]
LEVEL_NAMES = {
    "L0": "Liveness",
    "L1": "Format",
    "L2": "Topicality",
    "L3": "Correctness",
    "L4": "Provenance",
    "L5": "Verification",
}

_CJK = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]+")


def norm(s: str) -> str:
    """只保留中文、字母、数字，消除标点/空白差异。"""
    return "".join(_CJK.findall(s or "")).lower()


def _cited_docs(ans) -> list[str]:
    out = []
    for c in (ans.citations or []):
        if isinstance(c, dict):
            out.append(str(c.get("source") or c.get("doc") or ""))
        else:
            out.append(str(c))
    return out


def _cited_quotes(ans) -> list[str]:
    out = []
    for c in (ans.citations or []):
        if isinstance(c, dict):
            out.append(str(c.get("quote") or ""))
    return out


# --------------------------------------------------------------------------
# 代码执行验证
# --------------------------------------------------------------------------
_CODE_CACHE: dict[str, tuple[bool, str]] = {}

_HARNESS = r'''
import json, sys
TESTS = json.loads(sys.argv[1])
FN = globals().get(%r)
res = []
for args, exp in TESTS:
    try:
        got = FN(*args)
    except Exception as e:
        res.append(["EXC", type(e).__name__ + ": " + str(e)])
        continue
    ok = (got == exp)
    res.append(["OK" if ok else "BAD", repr(got)])
print("__RESULT__" + json.dumps(res, ensure_ascii=False))
'''


def run_code(fn_name: str, code: str, tests: list, timeout: int = 5) -> tuple[bool, str]:
    key = hashlib.sha256((fn_name + "\x00" + code + "\x00" +
                          json.dumps(tests, ensure_ascii=False, sort_keys=True)).encode("utf-8")).hexdigest()
    if key in _CODE_CACHE:
        return _CODE_CACHE[key]
    src = code + "\n\n" + (_HARNESS % fn_name)
    fd, path = tempfile.mkstemp(suffix=".py", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(src)
        proc = subprocess.run([sys.executable, path, json.dumps(tests, ensure_ascii=False)],
                              capture_output=True, text=True, timeout=timeout)
        line = [l for l in proc.stdout.splitlines() if l.startswith("__RESULT__")]
        if proc.returncode != 0 or not line:
            out = (False, "runtime_error: " + (proc.stderr.strip().splitlines() or ["?"])[-1][:160])
        else:
            rows = json.loads(line[-1][len("__RESULT__"):])
            bad = [r for r in rows if r[0] != "OK"]
            out = (not bad, "all %d tests passed" % len(rows) if not bad
                   else "failed %d/%d: %s" % (len(bad), len(rows), bad[0]))
    except subprocess.TimeoutExpired:
        out = (False, "runtime_error: timeout")
    finally:
        try:
            os.unlink(path)
        except OSError:  # 刻意忽略：临时文件清理失败不影响判定结果
            pass
    _CODE_CACHE[key] = out
    return out


# --------------------------------------------------------------------------
# 独立复算（受限 AST 求值，不执行任意代码）
# --------------------------------------------------------------------------
_BIN_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
}


def _eval_ast(node: ast.AST):
    """只认数字、+-*/%**、一元正负、列表字面量与 gcd/mean 调用；其余一律拒绝。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        val = _eval_ast(node.operand)
        return -val if isinstance(node.op, ast.USub) else val
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        return _BIN_OPS[type(node.op)](_eval_ast(node.left), _eval_ast(node.right))
    if isinstance(node, ast.List):
        return [_eval_ast(e) for e in node.elts]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        args = [_eval_ast(a) for a in node.args]
        if node.func.id == "gcd":
            g = 0
            for x in args:
                g = math.gcd(g, int(x))
            return float(g)
        if node.func.id == "mean":
            nums = args[0] if len(args) == 1 and isinstance(args[0], list) else args
            return sum(nums) / len(nums)
    raise ValueError("受限求值不支持该表达式：%s" % type(node).__name__)


def _recompute(expr: str) -> float:
    tree = ast.parse(expr.strip(), "<expr>", "eval")
    return float(_eval_ast(tree.body))


def _claimed_number(text: str):
    m = re.findall(r"=\s*(-?\d+(?:\.\d+)?)", text or "")
    if m:
        return float(m[-1])
    m = re.findall(r"-?\d+(?:\.\d+)?", text or "")
    return float(m[-1]) if m else None


# --------------------------------------------------------------------------
# 单题判定
# --------------------------------------------------------------------------
def _verify_l3(item: dict, text: str, ntext: str) -> tuple[bool, str]:
    """L3 Correctness：按 verifier 类型核对必需事实 / 代码结构 / 数值 / 原文 / 标签。"""
    v = item["verifier"]
    if v == "facts":
        missing = [f for f in item["facts"] if norm(f) not in ntext]
        if missing:
            return False, "missing:%s" % missing
        return True, ""
    if v == "code":
        ok = ("def " + item["topic"]) in text and "return" in text
        return ok, ("" if ok else "structure miss")
    if v == "numeric":
        got = _claimed_number(text)
        want = float(item["value"])
        ok = got is not None and abs(got - want) <= max(1e-6, abs(want) * 1e-6)
        return ok, ("" if ok else "value=%s" % got)
    if v == "exact":
        ok = ntext == norm(item["gold"])
        return ok, ("" if ok else "text mismatch")
    if v == "label":
        ok = item["label"] in text
        return ok, ("" if ok else "label miss")
    return False, "unknown verifier"


def _verify_l5(item: dict, ans, text: str, ntext: str) -> tuple[bool, str]:
    """L5 Verification：可执行验证——跑单测 / 独立复算 / 引文支撑 / 反矛盾。"""
    v = item["verifier"]
    if v == "code":
        ok, detail = run_code(item["topic"], text, item["tests"])
        return ok, ("" if ok else detail)
    if v == "numeric":
        got = _claimed_number(text)
        try:
            truth = _recompute(item["expr"])
        except Exception as e:  # pragma: no cover
            return False, "recompute error: %s" % e
        ok = got is not None and abs(got - truth) <= max(1e-6, abs(truth) * 1e-6)
        return ok, ("" if ok else "recompute=%s claimed=%s" % (truth, got))
    if v == "facts":
        quote = norm(" ".join(_cited_quotes(ans)))
        ok_support = all(norm(t) in quote for t in item["support_terms"])
        bad = [f for f in item["forbidden"] if norm(f) in ntext]
        if ok_support and not bad:
            return True, ""
        return False, ("unsupported quote" if not ok_support else "contradiction:%s" % bad)
    if v == "exact":
        ok = ntext == norm(item["gold"])
        return ok, ("" if ok else "text mismatch")
    if v == "label":
        ok = item["label"] in text
        return ok, ("" if ok else "label miss")
    return False, "unknown verifier"


def check(item: dict, ans, level: str) -> dict:
    text = ans.text or ""
    ntext = norm(text)
    answered = ans.decision == "ANSWER" and ans.error is None
    l2_ok = answered and norm(item["topic"]) in ntext

    if level == "L0":
        return {"passed": ans.error is None,
                "reason": "no exception" if ans.error is None else ans.error}
    if level == "L1":
        return {"passed": answered,
                "reason": "" if answered else "decision=%s error=%s" % (ans.decision, ans.error)}
    if level == "L2":
        return {"passed": l2_ok, "reason": "" if l2_ok else "topic miss"}
    if level == "L3":
        if not answered:
            return {"passed": False, "reason": "not answered"}
        # 论文 Table 1：每一级包含所有更低级的检查。L3 必须显式先过 L2，
        # 否则会出现“L3 过、L2 不过”的反例，阶梯就不再是嵌套的。
        if not l2_ok:
            return {"passed": False, "reason": "L2 failed: topic miss"}
        ok, reason = _verify_l3(item, text, ntext)
        return {"passed": ok, "reason": reason}
    if level == "L4":
        base = check(item, ans, "L3")
        if not base["passed"]:
            return {"passed": False, "reason": "L3 failed: " + base["reason"]}
        docs = _cited_docs(ans)
        passed = item["source_doc"] in docs
        return {"passed": passed, "reason": "" if passed else "provenance=%s" % docs}
    if level == "L5":
        base = check(item, ans, "L4")
        if not base["passed"]:
            return {"passed": False, "reason": "L4 failed: " + base["reason"]}
        ok, reason = _verify_l5(item, ans, text, ntext)
        return {"passed": ok, "reason": reason}

    raise ValueError("bad level " + level)


# --------------------------------------------------------------------------
# A-Lang 评分复刻（leaderboard.py 0.17.3）
# --------------------------------------------------------------------------
def _p95(xs: list[float]) -> float:
    s = sorted(xs)
    k = (len(s) - 1) * 0.95
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 2)


def score_panel(records: list[dict], asserted: bool = True) -> list[dict]:
    """records: {name, passed, error, latency_ms}. 返回带 score/rank 的行。"""
    by = {}
    for r in records:
        d = by.setdefault(r["name"], {"name": r["name"], "passed": 0, "total": 0,
                                      "errors": 0, "lats": []})
        d["total"] += 1
        d["passed"] += int(bool(r["passed"]))
        if r["error"]:
            d["errors"] += 1
        else:
            d["lats"].append(float(r["latency_ms"]))

    rows = []
    for name, d in by.items():
        rows.append({
            "name": name,
            "pass_rate": d["passed"] / d["total"] if d["total"] else 0.0,
            "error_rate": d["errors"] / d["total"] if d["total"] else 0.0,
            "p95_ms": _p95(d["lats"]) if d["lats"] else 0.0,
            "passed": d["passed"], "total": d["total"], "errors": d["errors"],
        })

    p95s = [r["p95_ms"] for r in rows]
    hi, lo = (max(p95s), min(p95s)) if p95s else (0.0, 0.0)
    span = hi - lo
    tolerance = max(1.0, 0.05 * hi)
    tied = span <= tolerance
    for r in rows:
        lat = 1.0 if tied else max(0.0, (hi - r["p95_ms"]) / span)
        if asserted:
            base = 0.5 * r["pass_rate"] + 0.3 * lat + 0.2
        else:
            base = 0.5 + 0.5 * lat
        r["lat_score"] = round(lat, 4)
        r["score"] = round(100.0 * base * max(0.0, 1.0 - r["error_rate"]) ** 2, 2)

    rows.sort(key=lambda r: (-r["score"], r["p95_ms"], r["name"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows
