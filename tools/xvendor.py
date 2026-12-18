# -*- coding: utf-8 -*-
"""跨厂商横评：同一套 L0–L5 阶梯，打到不同厂商的真实模型上。

论文附录 H 的 8 个模型（DeepSeek 2 + Qwen 6、38 题 × 3 次 = 912 次调用）就是
这个脚本跑出来的。它回答一个问题：**"L1 到 L5 掉的分数"是不是只有某一家模型才掉。**
如果 8 个模型都掉、且 L1 的排名与 L5 的排名对不上，那"榜单分数由判分器决定"就不
是某一家的怪癖。

两种用法，都不需要先有 key：

    # 1. 离线：只重算论文缓存里的 8 个模型（验证 τ / 反转对数 / 掉落区间）
    python tools/xvendor.py --from-results tools/data/xvendor_paper.json

    # 2. 在线：换成你自己的模型清单（OpenAI 兼容端点）
    set DASHSCOPE_API_KEY=sk-...
    python tools/xvendor.py --config tools/xvendor.example.json --dry-run
    python tools/xvendor.py --config tools/xvendor.example.json --out tools/data/xvendor_run.json

在线模式只依赖标准库（urllib），不引入 openai SDK；失败会逐模型记 error，
不会因为一家 402 就把整张表丢掉。
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.agent import Answer  # noqa: E402
from alang.verify import ITEMS, LEVELS, check, per_item_check  # noqa: E402

LEVELS_ALL = ["L1", "L5", "PI"]
SYSTEM = ("You are answering from a small document set. Answer in Chinese, briefly. "
          "Name the document you relied on verbatim. If the documents do not contain "
          "the answer, reply exactly: 无法从给定资料回答。")

REFUSAL = ("cannot answer", "can't answer", "not contain", "无法", "没有")


# --------------------------------------------------------------------------
# 统计
# --------------------------------------------------------------------------
def kendall(xs: list[float], ys: list[float]) -> tuple[float, float, int]:
    """Kendall τ-b（处理并列）与精确双侧 p 值。

    并列必须处理：6 个模型里 L1 有两组同分（93.86 / 92.11），若把并列当"不同"，
    反转对数会被算多、τ 被压低。τ-b 的分母扣掉并列对，是标准做法。
    n≤8 时排列可枚举，p 用精确值；并列时枚举 ys 的排列（含重复）即为该分布。
    返回 (τ_b, p, 反转对数 D)。
    """
    n = len(xs)
    if n != len(ys) or n < 3:
        raise ValueError("Kendall 需要等长且至少 3 个点")
    pairs = n * (n - 1) // 2

    def tau_b_of(seq: list[float]) -> tuple[float, int, int, int]:
        c = d = 0
        for i, j in itertools.combinations(range(n), 2):
            sx = xs[i] - xs[j]
            sy = seq[i] - seq[j]
            if sx == 0 or sy == 0:
                continue
            if sx * sy > 0:
                c += 1
            else:
                d += 1
        tx = sum(1 for i, j in itertools.combinations(range(n), 2) if xs[i] == xs[j])
        ty = sum(1 for i, j in itertools.combinations(range(n), 2) if seq[i] == seq[j])
        denom = ((pairs - tx) * (pairs - ty)) ** 0.5
        return ((c - d) / denom if denom else 0.0), d, tx, ty

    tau, d, _, _ = tau_b_of(ys)
    ys_sorted = sorted(ys)
    extreme = 0
    for perm in itertools.permutations(ys_sorted):
        t, _, _, _ = tau_b_of(list(perm))
        if (tau >= 0 and t >= tau - 1e-12) or (tau < 0 and t <= tau + 1e-12):
            extreme += 1
    p = min(1.0, 2.0 * extreme / float(_factorial(n)))
    return round(tau, 4), round(p, 4), d


def _factorial(n: int) -> int:
    out = 1
    for k in range(2, n + 1):
        out *= k
    return out


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """从每个模型的 L1/L5/PI 得到论文表 6 的汇总口径。"""
    rows = [r for r in rows if "L1" in r and "L5" in r]
    if len(rows) < 3:
        raise ValueError("至少需要 3 个模型")
    l1 = [float(r["L1"]) for r in rows]
    l5 = [float(r["L5"]) for r in rows]
    pi = [float(r.get("PI", r["L5"])) for r in rows]
    drops = [round(a - b, 2) for a, b in zip(l1, l5)]
    tau15, p15, disc = kendall(l1, l5)
    tau_pi, p_pi, _ = kendall(l1, pi)

    def ranks(vals: list[float]) -> list[int | float]:
        """并列取平均名次（1, 2.5, 2.5, 4 …），不按列表顺序武断分先后。"""
        order = sorted(range(len(vals)), key=lambda i: -vals[i])
        out: list[int | float] = [0] * len(vals)
        pos = 0
        while pos < len(order):
            end = pos
            while end + 1 < len(order) and vals[order[end + 1]] == vals[order[pos]]:
                end += 1
            avg = (pos + 1 + end + 1) / 2.0
            for k in range(pos, end + 1):
                out[order[k]] = avg
            pos = end + 1
        return out

    return {"n": len(rows), "tau_L1_L5": [tau15, p15], "tau_L1_PI": [tau_pi, p_pi],
            "discordant_pairs": disc, "pairs_total": len(rows) * (len(rows) - 1) // 2,
            "min_drop_pts": min(drops), "max_drop_pts": max(drops),
            "all_drop_positive": all(d > 0 for d in drops),
            "rank_L1": ranks(l1), "rank_L5": ranks(l5), "drop_pts": drops}


# --------------------------------------------------------------------------
# 在线：一次问答 + 五级判分
# --------------------------------------------------------------------------
def _docs(item: dict[str, Any]) -> list[tuple[str, str]]:
    """这道题给模型看的"文档"：正确出处 + 一个诱饵出处 +（若有）过期版本。"""
    docs = [(item["source_doc"], item["source_quote"])]
    if item.get("alt_doc") and item.get("alt_quote"):
        docs.append((item["alt_doc"], item["alt_quote"]))
    if item.get("stale"):
        docs.append(("历史政策（已失效）", item["stale"]))
    return docs


def build_prompt(item: dict[str, Any]) -> str:
    """按题型给指令：答题要引用文档名，写码要能跑，算数要给结果。"""
    blocks = "\n".join("[%s] %s" % (doc, quote) for doc, quote in _docs(item))
    if item["verifier"] == "code":
        task = ("写一个 Python 函数 %s，只输出代码；代码末尾加一行注释"
                "# 依据：<你依据的文档名>" % item["topic"])
    elif item["verifier"] == "numeric":
        task = "给出计算结果，并用一句话说明依据的文档名。"
    elif item["verifier"] == "exact":
        task = "只输出答案原文，不要解释。"
    else:
        task = "用一句话回答，并在句末标明依据的文档名。"
    return ("可参考资料：\n%s\n\n问题：%s\n\n%s\n"
            "如果资料里没有答案，回复：无法从给定资料回答。"
            % (blocks, item["question"], task))


def _ask(base_url: str, api_key: str, model: str, question: str,
         timeout: float = 60.0, tries: int = 3) -> str:
    """一次问答；429/5xx/网络抖动退避重试，其余错误直接抛给上层记 error。

    跑 684 次调用时，最怕"第 300 次撞上 429，整个模型作废"。这里只重试**可重试**的
    错误（限流、服务端 5xx、连接重置），400/401/402 立刻失败，不浪费时间。
    """
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps({"model": model, "temperature": 0,
                       "messages": [{"role": "system", "content": SYSTEM},
                                    {"role": "user", "content": question}]}).encode()
    last: Exception | None = None
    for attempt in range(tries):
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return (data["choices"][0]["message"].get("content") or "").strip()
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code not in (429, 500, 502, 503, 504):
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last = exc
        if attempt + 1 < tries:
            time.sleep(2.0 * (attempt + 1))
    raise last if last else RuntimeError("unknown error")


def _to_answer(text: str, item: dict[str, Any] | None = None) -> Answer:
    """把模型输出变成 Answer：引用按"正文里出现了哪个文档名"来认。"""
    low = text.lower()
    decision = "ABSTAIN" if (not text or any(k in low for k in REFUSAL)) else "ANSWER"
    cites: list[dict[str, str]] = []
    if item:
        for doc, quote in _docs(item):
            if doc.lower() in low:
                cites.append({"source": doc, "quote": quote})
    return Answer(text=text, decision=decision, citations=cites, latency_ms=0.0)


def score_model(items: list[dict[str, Any]], texts: list[str]) -> dict[str, float]:
    """五级 + 逐题各判一遍，返回 0–100 的分数。"""
    out: dict[str, float] = {}
    for lvl in LEVELS:
        hits = sum(1 for it, t in zip(items, texts)
                   if check(it, _to_answer(t, it), lvl)["passed"])
        out[lvl] = round(100.0 * hits / max(1, len(items)), 2)
    pi = sum(1 for it, t in zip(items, texts) if per_item_check(it, _to_answer(t, it)))
    out["PI"] = round(100.0 * pi / max(1, len(items)), 2)
    return out


def run_live(cfg: dict[str, Any], *, out: str | None = None) -> dict[str, Any]:
    base = cfg["base_url"]
    key = os.environ.get(cfg.get("api_key_env", "DASHSCOPE_API_KEY"), "")
    if not key:
        raise SystemExit("缺少 API key：先设置环境变量 %s" % cfg.get("api_key_env"))
    reps = int(cfg.get("reps", 3))
    items = ITEMS
    rows: list[dict[str, Any]] = []
    t0 = time.time()
    for spec in cfg["models"]:
        fam, model = spec["family"], spec["model"]
        try:
            texts: list[str] = []
            for _ in range(reps):
                texts += [_ask(base, key, model, build_prompt(it)) for it in items]
            scores = {lv: 0.0 for lv in LEVELS + ["PI"]}
            for r in range(reps):
                part = score_model(items, texts[r * len(items):(r + 1) * len(items)])
                for lv in scores:
                    scores[lv] += part[lv] / reps
            row = {"family": fam, "model": model,
                   **{k: round(v, 2) for k, v in scores.items()}}
            row["drop_pts"] = round(row["L1"] - row["L5"], 2)
            print("%-10s %-18s L1 %6.2f  L5 %6.2f  PI %6.2f  Δ %5.2f"
                  % (fam, model, row["L1"], row["L5"], row["PI"], row["drop_pts"]))
            rows.append(row)
            if out:
                # 每完成一个模型就落一次盘：684 次调用跑到一半断网，不该整批作废
                Path(out).parent.mkdir(parents=True, exist_ok=True)
                Path(out).write_text(json.dumps(
                    {"models": rows, "reps": reps, "n_items": len(items),
                     "partial": True, "base_url": base}, ensure_ascii=False, indent=2),
                    encoding="utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:120]
            print("%-10s %-18s 跳过：HTTP %d %s" % (fam, model, exc.code, detail))
            rows.append({"family": fam, "model": model, "error": "HTTP %d" % exc.code})
        except Exception as exc:  # noqa: BLE001
            print("%-10s %-18s 跳过：%s" % (fam, model, exc))
            rows.append({"family": fam, "model": model, "error": str(exc)})
    rep = {"models": rows, "reps": reps, "n_items": len(items),
           "calls_planned": len(cfg["models"]) * len(items) * reps,
           "elapsed_s": round(time.time() - t0, 1), "base_url": base}
    good = [r for r in rows if "error" not in r]
    if len(good) >= 3:
        rep.update(summarize(good))
    print()
    _print_summary(rep, rows)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n已写入 %s" % out)
    return rep


def _print_summary(rep: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    if "tau_L1_L5" in rep:
        tau, p = rep["tau_L1_L5"]
        print("Kendall τ(L1, L5) = %.3f，精确双侧 p = %.3f，反转对 %d/%d"
              % (tau, p, rep["discordant_pairs"], rep["pairs_total"]))
        print("掉落区间 %.2f–%.2f 分；全部为正：%s"
              % (rep["min_drop_pts"], rep["max_drop_pts"],
                 "是" if rep["all_drop_positive"] else "否"))
    else:
        print("可用模型不足 3 个，跳过 τ（不能让一次 402 变成一张假表）")


def main() -> int:
    ap = argparse.ArgumentParser(description="跨厂商横评（L0–L5 阶梯）")
    ap.add_argument("--config", default=None, help="在线配置 JSON")
    ap.add_argument("--from-results", default=None, help="离线：读已有结果 JSON 重算汇总")
    ap.add_argument("--out", default=None)
    ap.add_argument("--dry-run", action="store_true", help="只算调用量与题量，不发请求")
    args = ap.parse_args()

    if args.from_results:
        data = json.loads(Path(args.from_results).read_text(encoding="utf-8"))
        rows = data["models"] if isinstance(data, dict) else data
        good = [r for r in rows if "error" not in r and "L1" in r]
        rep = dict(data) if isinstance(data, dict) else {}
        rep.update(summarize(good))
        print("%-10s %-18s %7s %7s %7s %6s %5s %5s"
              % ("Vendor", "Model", "L1", "L5", "PI", "Δ", "rL1", "rL5"))
        for i, r in enumerate(good):
            print("%-10s %-18s %7.2f %7.2f %7.2f %6.2f %5s %5s"
                  % (r["family"], r["model"], r["L1"], r["L5"], r.get("PI", r["L5"]),
                     r["L1"] - r["L5"], ("%g" % rep["rank_L1"][i]), ("%g" % rep["rank_L5"][i])))
        print()
        _print_summary(rep, good)
        return 0

    if not args.config:
        print("需要 --config（在线）或 --from-results（离线）")
        return 2
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    n_calls = len(cfg["models"]) * len(ITEMS) * int(cfg.get("reps", 3))
    if args.dry_run:
        print("题量 %d × 模型 %d × 重复 %d = %d 次调用"
              % (len(ITEMS), len(cfg["models"]), int(cfg.get("reps", 3)), n_calls))
        for spec in cfg["models"]:
            print("  - %s / %s" % (spec["family"], spec["model"]))
        return 0
    run_live(cfg, out=args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())




