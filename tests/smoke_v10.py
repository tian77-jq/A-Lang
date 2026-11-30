"""v0.10 冒烟：自然语言驱动层（意图识别 → DSL）。

确定性运行：通过清空 key 环境变量强制走本地启发式后端，避免网络依赖。
"""
import os

# 隔离 key：既清环境变量，也 patch resolve_diagnose 强制走本地启发式（不依赖网络/配置）
for _k in ["DEEPSEEK_API_KEY", "OPENAI_API_KEY", "MOONSHOT_API_KEY",
           "ALANG_DIAGNOSE_API_KEY"]:
    os.environ.pop(_k, None)

import alang.nl as _nl
_nl.resolve_diagnose = lambda *a, **k: (None, None, "deepseek-chat", "test")

from alang import (Answer, clear_registry, mock_agent, parse_intent, register,
                   run, unregister)

_fail = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global _fail
    mark = "✅" if cond else "❌"
    print("%s %s%s" % (mark, name, ("  " + detail) if detail else ""))
    if not cond:
        _fail += 1


# --------------------------------------------------------------------------
# A. 意图识别（启发式）
# --------------------------------------------------------------------------
print("=== A. 意图识别（启发式）===")
it = parse_intent("帮我比较 langgraph 和 llamaindex")
ok("compare 意图", it.action == "compare" and "langgraph" in it.targets
   and "llamaindex" in it.targets)
ok("compare source=heuristic", it.source == "heuristic")

it = parse_intent("压测 my_agent 100 qps 5 秒")
ok("press 意图+qps+duration", it.action == "press" and it.params.get("qps") == 100
   and it.params.get("duration") == 5)

it = parse_intent("用句子切片这段文本")
ok("chunk 意图+策略", it.action == "chunk" and it.params.get("strategy") == "sentence")

it = parse_intent("评测这个知识库的本体论")
ok("kb_eval 意图", it.action == "kb_eval")

it = parse_intent("列出所有套件")
ok("list 意图", it.action == "list")

it = parse_intent("帮我诊断这个报错")
ok("diagnose 意图", it.action == "diagnose")

# --------------------------------------------------------------------------
# B. 自然语言驱动 run() → DSL
# --------------------------------------------------------------------------
print("=== B. run() 自然语言驱动 ===")

def _lg(q, turns, session):
    return Answer(text="A:" + q, decision="ANSWER")

def _li(q, turns, session):
    return Answer(text="B:" + q, decision="ANSWER")

register("langgraph", mock_agent(handler=_lg, name="langgraph"))
register("llamaindex", mock_agent(handler=_li, name="llamaindex"))

rep = run("帮我比较 langgraph 和 llamaindex",
          questions=[("你好", {"decision": "ANSWER"}),
                     ("测试", {"decision": "ANSWER"})])
ok("run→compare 报告", hasattr(rep, "winner") and len(rep.rows) == 2
   and rep.n_questions == 2)

# run → chunk（通过 overrides 传 text）
cs = run("用固定长度切片", text="银川是首府。沙坡头在中卫。", strategy="fixed",
         chunk_size=10)
ok("run→chunk", len(cs) >= 2)

# run → kb_eval（通过 overrides 传 docs/ontology）
kb = run("评测这个知识库", docs=["银川是宁夏首府。沙坡头位于中卫市。"],
         ontology=["银川", "沙坡头"], queries=[("首府", "银川是宁夏首府")])
ok("run→kb_eval", hasattr(kb, "ontology_coverage") and kb.ontology_coverage == 1.0)

# run → press
pr = run("压测 mock", qps=1000, duration=None, questions=["q1", "q2"])
ok("run→press", hasattr(pr, "actual_qps") and pr.total == 2)

# --------------------------------------------------------------------------
# C. 注册表管理
# --------------------------------------------------------------------------
print("=== C. 注册表管理 ===")
ok("unregister", unregister("langgraph") is None)
clear_registry()
ok("clear_registry", True)


print()
if _fail:
    print("❌ 失败 %d 项" % _fail)
    raise SystemExit(1)
print("✅ v0.10 冒烟全部通过")
