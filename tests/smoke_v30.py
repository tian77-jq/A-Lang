"""v0.19.1 第三轮回归：按名字寻址 + 评测链路 + 检索基准性能。

来源：0.18.4 用户实测（命令行 16 条 / Python 63 项断言）确认的三个「按名字找后端」
入口全崩，以及 benchmark_search 慢 28 秒。本轮逐条核实并修复：

1. register(name, spec) 成功，但 load(注册名) 报「未知后端」——注册表只有 nl 认
2. 自然语言「评测 A 在 B 上」永远失败：_act_eval 写死 eval_suite(None, suite)
   （与 --local-only / core 都无关，任何环境必败）
3. benchmark_search 只测 flat 仍构建 IVF+PQ：400×16 维的 4 段 k-means 就是 28 秒
4. eval-intent 缺文件抛 FileNotFoundError 栈
5. 「有哪些算法」被 list 抢走（ACTIONS 无 algos）
6. 评测结果在 CLI 里甩出整块 RunResult(...) repr

跑法：python tests/smoke_v30.py（纯标准库，不联网）
"""
from __future__ import annotations

import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alang import algos, load, register, unregister  # noqa: E402
from alang.nl import _split_eval_targets, parse_intent, run  # noqa: E402

OK = 0


def check(cond: bool, msg: str) -> None:
    global OK
    assert cond, msg
    OK += 1
    print("  [PASS]", msg)


def group(title: str) -> None:
    print("\n" + title)


def main() -> int:
    group("A register 与 load 是同一个命名空间")
    register("smoke_mybot", "mock")
    check(load("smoke_mybot").name == "mock", "load(注册名) 解析到 mock")
    unregister("smoke_mybot")
    try:
        load("smoke_mybot")
    except ValueError as exc:
        check("未知后端" in str(exc), "unregister 后立刻失效：%s" % str(exc)[:30])
    else:
        raise AssertionError("注销后仍能加载")

    group("B 自然语言评测：被测对象必须真的传进去")
    it = parse_intent("帮我评测 mock 在 agent_baseline 上跑一遍", use_cloud=False)
    check(it.params.get("agent") == "mock" and it.params.get("suite") == "agent_baseline",
          "启发式拆出 agent/suite：%s" % it.params)
    check(_split_eval_targets("mock在agent_baseline上") == ("mock", "agent_baseline"),
          "「A在B上」按位置拆开")
    check(_split_eval_targets("agent_baseline") == (None, None), "单个词不硬拆")
    rep = run("帮我评测 mock 在 agent_baseline 上跑一遍", use_cloud=False)
    check(rep.metrics["pass_rate"] == 1.0 and rep.metrics["n_cases"] == 5,
          "自然语言评测跑通：5/5")

    group("C 只给套件名：明确报错，不静默传 None")
    try:
        run("帮我评测 agent_baseline", use_cloud=False)
    except ValueError as exc:
        check("被测 Agent" in str(exc), "缺 agent 时报清楚缺什么：%s" % str(exc)[:36])
    else:
        raise AssertionError("缺 agent 却执行了")

    group("D benchmark_search：只测 flat 就不该建 PQ")
    random.seed(2027)
    vecs = [[random.random() for _ in range(16)] for _ in range(400)]
    qs = [[random.random() for _ in range(16)] for _ in range(20)]
    t0 = time.perf_counter()
    rows = algos.benchmark_search(vecs, qs, k=5, methods=("flat",))
    elapsed = time.perf_counter() - t0
    check(len(rows) == 1 and rows[0].method == "flat", "只返回 flat 一行")
    check(elapsed < 0.5, "400×16/20 查询耗时 %.3fs（修复前 28s）" % elapsed)
    check(rows[0].avg_ms < 50, "单查询 %.3fms" % rows[0].avg_ms)

    group("E 意图：算法目录不再被 list 抢走")
    it2 = parse_intent("帮我看看有哪些算法", use_cloud=False)
    check(it2.action == "algos", "action=algos（拿到的是 %s）" % it2.action)
    from alang.nl import _ACTIONS
    check("algos" in _ACTIONS, "algos 已注册执行函数")

    group("F CLI：缺文件给提示，评测结果收成一行")
    p = subprocess.run([sys.executable, "-m", "alang", "eval-intent",
                        "--dataset", str(ROOT / "no_such.jsonl"),
                        "--model", str(ROOT / "no_such_model")],
                       capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
    check(p.returncode == 2, "缺文件 rc=2")
    check("数据集文件不存在" in p.stdout and "Traceback" not in p.stderr,
          "给友好提示，不抛栈")
    p2 = subprocess.run([sys.executable, "-m", "alang", "run",
                         "帮我评测 mock 在 agent_baseline 上跑一遍"],
                        capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
    check(p2.returncode == 0, "CLI 评测 rc=0")
    check("评测完成" in p2.stdout and "RunResult(meta=" not in p2.stdout,
          "输出是摘要行，不是对象 repr")

    print("\nsmoke_v30 全部通过（%d 项）" % OK)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
