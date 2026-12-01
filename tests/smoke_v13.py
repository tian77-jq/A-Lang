"""smoke_v13 —— 读写分压（rw_split）+ 断点续跑（checkpoint）。

覆盖：split_press 读写请求数/读写比/写积压/复用后端/参数校验；
Checkpoint 原子落盘往返；checkpointed_press 无 checkpoint 首跑、断点续跑跳过已完成、
resume=False 重跑全部、结果聚合。全程确定性，不依赖网络。
"""
import json
import os
import tempfile
import time

for _k in ["DEEPSEEK_API_KEY", "OPENAI_API_KEY", "MOONSHOT_API_KEY",
           "ALANG_DIAGNOSE_API_KEY"]:
    os.environ.pop(_k, None)

from alang import (Answer, BacklogStats, Checkpoint, PathStats, RwReport,
                   checkpointed_press, mock_agent, split_press)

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


def _mk(delay: float = 0.0):
    def h(q, turns=None, session=None):
        if delay:
            time.sleep(delay)
        return Answer(text="a:" + q, decision="ANSWER")
    return mock_agent(handler=h, thread_safe=True)


# --------------------------------------------------------------------------
# 1. 读写分压
# --------------------------------------------------------------------------
read_agent = _mk(0.001)
write_agent = _mk(0.005)

rep = split_press(read_agent, write_agent,
                  read_questions=["r1", "r2", "r3"],
                  write_questions=["w1", "w2"],
                  read_qps=50, write_qps=10, duration=1.0, read_concurrency=2)
ok("split_press 类型", isinstance(rep, RwReport))
ok("split_press read/write 类型", isinstance(rep.read, PathStats)
   and isinstance(rep.write, PathStats) and isinstance(rep.backlog, BacklogStats))
ok("读请求数 = 50", rep.read.total == 50)
ok("写请求数 = 10", rep.write.total == 10)
ok("读写比 = 5:1", rep.ratio == 5.0)
ok("写积压有统计", rep.backlog.total == 10)

# duration=None → 用 questions 长度
rep2 = split_press(read_agent, write_agent,
                   read_questions=["r1", "r2", "r3"],
                   write_questions=["w1", "w2"],
                   read_qps=50, write_qps=10, read_concurrency=2)
ok("无 duration 读 n=3 写 n=2", rep2.read.total == 3 and rep2.write.total == 2)

# 写积压：写慢 + 高写 QPS → 排队 > 0
slow_write = _mk(0.02)
rep3 = split_press(read_agent, slow_write,
                   read_questions=["r1"], write_questions=["w1", "w2", "w3", "w4"],
                   read_qps=50, write_qps=200, read_concurrency=1)
ok("写积压 排队>0", rep3.backlog.queued > 0 and rep3.backlog.peak_depth > 0)

# write_agent=None 复用
rep4 = split_press(read_agent, None,
                   read_questions=["r1"], write_questions=["w1"],
                   read_qps=10, write_qps=10, read_concurrency=1)
ok("write_agent=None 复用", "复用" in rep4.notes[0])

# 参数校验
ok("空读题抛异常", _raises(lambda: split_press(
    read_agent, write_agent, read_questions=[], write_questions=["w"],
    read_qps=1, write_qps=1)))
ok("空写题抛异常", _raises(lambda: split_press(
    read_agent, write_agent, read_questions=["r"], write_questions=[],
    read_qps=1, write_qps=1)))
ok("qps<=0 抛异常", _raises(lambda: split_press(
    read_agent, write_agent, read_questions=["r"], write_questions=["w"],
    read_qps=0, write_qps=1)))

# --------------------------------------------------------------------------
# 2. 断点续跑
# --------------------------------------------------------------------------
tmpdir = tempfile.mkdtemp()
ckpath = os.path.join(tmpdir, "press.json")

# Checkpoint 基本往返
ck = Checkpoint(ckpath)
ck.save({"a": 1, "b": [1, 2, 3]})
ok("Checkpoint save→load 往返", ck.load() == {"a": 1, "b": [1, 2, 3]})
ok("Checkpoint exists", ck.exists() is True)
ok("Checkpoint 无 .tmp 残留", not os.path.exists(ckpath + ".tmp"))

calls = {"n": 0}

def _h(q, turns=None, session=None):
    calls["n"] += 1
    return Answer(text=q, decision="ANSWER")

agent = mock_agent(handler=_h, thread_safe=True)

# 首跑（无 checkpoint）
calls["n"] = 0
r0 = checkpointed_press(agent, ["q0", "q1", "q2", "q3", "q4"],
                        qps=50, checkpoint_path=ckpath, resume=True, flush_every=2)
ok("首跑 5 请求", calls["n"] == 5 and r0.total == 5)
st = Checkpoint(ckpath).load()
ok("首跑后 checkpoint 5 条", len(st["results"]) == 5)

# 断点续跑：构造 3/5 完成的 checkpoint，resume 应只跑 2 个
Checkpoint(ckpath).save({
    "version": 1, "agent": agent.name, "total": 5,
    "started_at": 100.0, "updated_at": 100.0,
    "results": {str(i): {"latency_ms": 1.0, "error": None}
                for i in range(3)},
})
calls["n"] = 0
r1 = checkpointed_press(agent, ["q0", "q1", "q2", "q3", "q4"],
                        qps=50, checkpoint_path=ckpath, resume=True)
ok("续跑只跑 2 个（跳过 3）", calls["n"] == 2)
ok("续跑后 total=5", r1.total == 5)
st1 = Checkpoint(ckpath).load()
ok("续跑后 checkpoint 5 条", len(st1["results"]) == 5)

# resume=False 重跑全部
calls["n"] = 0
r2 = checkpointed_press(agent, ["q0", "q1", "q2", "q3", "q4"],
                        qps=50, checkpoint_path=ckpath, resume=False)
ok("resume=False 重跑全部 5 个", calls["n"] == 5)

# agent 不匹配 → 不恢复（视为新跑）
Checkpoint(ckpath).save({
    "version": 1, "agent": "other", "total": 5,
    "started_at": 100.0, "updated_at": 100.0,
    "results": {str(i): {"latency_ms": 1.0, "error": None} for i in range(3)},
})
calls["n"] = 0
r3 = checkpointed_press(agent, ["q0", "q1", "q2", "q3", "q4"],
                        qps=50, checkpoint_path=ckpath, resume=True)
ok("agent 不匹配不恢复（重跑 5）", calls["n"] == 5)

# 带 expect 的 passed 聚合
def _h2(q, turns=None, session=None):
    return Answer(text=q, decision="ANSWER")

agent2 = mock_agent(handler=_h2, thread_safe=True)
r4 = checkpointed_press(agent2, ["q0", "q1", "q2"],
                        qps=50, checkpoint_path=os.path.join(tmpdir, "p2.json"),
                        expect={"decision": "ANSWER"}, resume=True)
ok("expect 断言 passed 聚合", r4.passed == 3 and r4.pass_rate == 1.0)

# 参数校验
ok("空题抛异常", _raises(lambda: checkpointed_press(
    agent, [], qps=1, checkpoint_path=ckpath)))
ok("qps<=0 抛异常", _raises(lambda: checkpointed_press(
    agent, ["q"], qps=0, checkpoint_path=ckpath)))

print()
if _fail:
    print("❌ 失败 %d 项" % _fail)
    raise SystemExit(1)
print("✅ v0.12 冒烟全部通过")
