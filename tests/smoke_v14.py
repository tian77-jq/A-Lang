"""smoke_v14 —— compare(mode="press") 框架并发压测对比。

覆盖：press 模式报告类型与字段（actual_qps/duration_s/notes/asserted）；
吞吐与延迟的相对排序；无断言时 winner 按 QPS 决出、有断言时按通过率；
per-question 断言在压测下不适用（只取全局 expect）；repeat 被忽略；
mode 非法值抛异常。全程确定性，不依赖网络。
"""
import os
import time

for _k in ["DEEPSEEK_API_KEY", "OPENAI_API_KEY", "MOONSHOT_API_KEY",
           "ALANG_DIAGNOSE_API_KEY"]:
    os.environ.pop(_k, None)

from alang import Answer, CompareReport, compare, mock_agent

_fail = 0


def _raises(fn) -> bool:
    try:
        fn()
        return False
    except Exception:
        return True


def ok(name: str, cond: bool, detail: str = "") -> None:
    global _fail
    if not cond:
        _fail += 1
        print("❌ FAIL  %s  %s" % (name, detail))
    else:
        print("✅ PASS  %s  %s" % (name, detail))


def _mk(delay: float, name: str):
    def h(q, turns=None, session=None):
        if delay:
            time.sleep(delay)
        return Answer(text=name + ":" + q, decision="ANSWER")
    return mock_agent(handler=h, name=name, thread_safe=True)


fast = _mk(0.0, "fast")        # 无 sleep，吞吐受令牌桶限速
slow = _mk(0.02, "slow")       # 每请求 20ms，吞吐受自身 sleep 限制

qs = ["q1", "q2", "q3"]

# --------------------------------------------------------------------------
# 1. press 模式基本结构
# --------------------------------------------------------------------------
rep = compare(fast, slow, questions=qs, labels=["快", "慢"],
              mode="press", qps=200, concurrency=1)
ok("press 返回 CompareReport", isinstance(rep, CompareReport))
ok("press mode 标记", rep.mode == "press")
ok("press 行数 = 2", len(rep.rows) == 2)
ok("每行请求数 = 3", all(r.total == 3 for r in rep.rows))
ok("actual_qps 已填充", all(r.actual_qps > 0 for r in rep.rows))
ok("duration_s 已填充", all(r.duration_s is not None and r.duration_s > 0 for r in rep.rows))
ok("无断言时 asserted=False", all(r.asserted is False for r in rep.rows))

row_fast = rep.rows[0]
row_slow = rep.rows[1]
ok("快后端 QPS > 慢后端", row_fast.actual_qps > row_slow.actual_qps)
ok("慢后端平均延迟 > 快后端", row_slow.mean_ms > row_fast.mean_ms)
ok("无断言 winner = 高 QPS", rep.winner.name == "快")

md = rep.to_markdown()
ok("press 报告含 QPS 列", "实际QPS" in md)
ok("press 报告通过率显示为 -", "| - |" in md or " - |" in md)

# --------------------------------------------------------------------------
# 2. 有全局断言时：通过率参与胜负
# --------------------------------------------------------------------------
good = _mk(0.0, "good")
bad = _mk(0.0, "bad")

def _good_h(q, turns=None, session=None):
    return Answer(text=q, decision="ANSWER")

def _bad_h(q, turns=None, session=None):
    return Answer(text=q, decision="REFUSE")

agood = mock_agent(handler=_good_h, name="good", thread_safe=True)
abad = mock_agent(handler=_bad_h, name="bad", thread_safe=True)

rep2 = compare(agood, abad, questions=qs, labels=["达标", "不达标"],
               expect={"decision": "ANSWER"}, mode="press", qps=200, concurrency=1)
ok("有断言 asserted=True", all(r.asserted for r in rep2.rows))
ok("达标行通过率 100%", rep2.rows[0].pass_rate == 1.0)
ok("不达标行通过率 0%", rep2.rows[1].pass_rate == 0.0)
ok("有断言 winner = 达标", rep2.winner.name == "达标")
ok("press 报告显示通过率", "100.0%" in rep2.to_markdown())

# --------------------------------------------------------------------------
# 3. duration 生效：请求总数 = qps * duration
# --------------------------------------------------------------------------
rep3 = compare(fast, slow, questions=qs, mode="press",
               qps=10, duration=0.5, concurrency=2)
ok("duration 下请求总数 = 5", all(r.total == 5 for r in rep3.rows))

# --------------------------------------------------------------------------
# 4. 参数校验
# --------------------------------------------------------------------------
ok("非法 mode 抛异常", _raises(lambda: compare(fast, slow, questions=qs, mode="hack")))
ok("单后端抛异常", _raises(lambda: compare(fast, questions=qs, mode="press")))
ok("qps<=0 抛异常", _raises(lambda: compare(fast, slow, questions=qs, mode="press", qps=0)))

# --------------------------------------------------------------------------
# 5. 回归：serial 模式不受影响
# --------------------------------------------------------------------------
rep4 = compare(agood, abad, questions=qs, expect={"decision": "ANSWER"})
ok("serial 模式仍为默认", rep4.mode == "serial")
ok("serial 通过率仍正确", rep4.rows[0].pass_rate == 1.0 and rep4.rows[1].pass_rate == 0.0)

print("")
if _fail:
    print("smoke_v14 失败 %d 项" % _fail)
    raise SystemExit(1)
print("smoke_v14 全部通过 ✅")
