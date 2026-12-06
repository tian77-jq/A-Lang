"""v0.19.1 补充回归：`alang run ... --local-only` 崩溃链路。

复现来源：0.18.4 用户在 Python 3.12 干净环境实测，
`alang run "帮我对 mock 压测一下，qps 10，持续 1 秒" --local-only`
→ ModuleNotFoundError: No module named 'core'（_bridge.py:33）。

根因是三个缺陷叠加，不是单一 bug：
A. _extract_targets 无「目标名合法性」概念：把「qps 10」的 10、「持续 1 秒」
   当成后端名，targets = ['mock', '10', '持续1秒']
B. load(str) 把所有裸字符串都当评测中心适配器名，直接 import core
C. _act_press 只用 agents[0]，却把全部 targets 逐个 load，让无关词炸掉命令

顺带修掉：qps 参数只认「10qps」语序，「qps 10」被静默忽略（限速失效）。

跑法：python tests/smoke_v29.py（纯标准库，不联网）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alang._bridge import evalcenter_available  # noqa: E402
from alang.agent import load  # noqa: E402
from alang.nl import NLIntent, _act_press, _extract_targets, parse_intent  # noqa: E402

OK = 0


def check(cond: bool, msg: str) -> None:
    global OK
    assert cond, msg
    OK += 1
    print("  [PASS]", msg)


def group(title: str) -> None:
    print("\n" + title)


def main() -> int:
    group("A 目标抽取：参数不该被当成后端名")
    cases = [
        ("帮我对 mock 压测一下，qps 10，持续 1 秒", "press", ["mock"]),
        ("10qps 压测 mock 3 秒", "press", ["mock"]),
        ("对 mock 和 echo 压测，qps 50，持续 2 秒", "press", ["mock", "echo"]),
        ("比较 mock 与 mock2 的回答质量", "compare", ["mock", "mock2"]),
        ("把这篇文章按固定长度切片，每 200 字", "chunk", ["这篇文章按固定长度"]),
    ]
    for text, action, want in cases:
        got = _extract_targets(text, action)
        check(got == want, "「%s」→ %s" % (text[:20], got))
    check(all(not t.isdigit() for t in
              _extract_targets("qps 10，持续 1 秒，并发 20 压测 mock", "press")),
          "纯数字不进入 targets")

    group("B 限速参数：两种语序都要认")
    forward = parse_intent("帮我对 mock 压测一下，qps 10，持续 1 秒", use_cloud=False)
    check(forward.params.get("qps") == 10, "「qps 10」→ qps=10（修复前被丢掉）")
    check(forward.params.get("duration") == 1, "「持续 1 秒」→ duration=1")
    backward = parse_intent("10qps 压测 mock 3 秒", use_cloud=False)
    check(backward.params.get("qps") == 10, "「10qps」→ qps=10（原语序不回归）")

    group("C 未知后端：报可操作的错，不伪装成缺模块")
    for spec in ("10", "持续1秒", "", "foo_backend"):
        try:
            load(spec)
        except ValueError as exc:
            check("未知后端" in str(exc),
                  "load(%r) → ValueError：%s" % (spec, str(exc)[:34]))
        except ModuleNotFoundError as exc:  # 修复前就是这样
            raise AssertionError("load(%r) 仍抛 ModuleNotFoundError：%s" % (spec, exc))
    check(evalcenter_available() is False, "本机无 core：evalcenter_available()=False")

    group("D press 只用首个目标：脏 targets 不该炸命令")
    it = NLIntent(action="press", targets=["mock", "10", "持续1秒"], params={},
                  confidence=0.7, source="test")
    report = _act_press(it, {"qps": 200.0, "duration": 0.2}, None)
    check(report.total > 0, "targets 含脏词仍跑完：%d 次请求" % report.total)

    group("E 端到端：--local-only 那条命令")
    from alang.nl import run
    result = run("帮我对 mock 压测一下，qps 10，持续 1 秒", use_cloud=False)
    check(hasattr(result, "to_markdown"), "返回压测报告对象")
    check(8 <= result.total <= 12,
          "按 qps=10 跑了 %d 次（默认 100 会跑 100 次）" % result.total)
    check(result.errors == 0, "错误 0 次")

    print("\nsmoke_v29 全部通过（%d 项）：--local-only 崩溃链路已修" % OK)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
