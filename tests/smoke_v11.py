"""v0.10 冒烟：工具调用评测 + 语义切片(embedding) + 知识图谱 + Model Card。

零外部依赖、确定性运行。断言失败抛异常，全部通过 exit 0。
"""
from alang import (Answer, ToolCall, Toolbox, canonical_entity, chunk,
                   eval_graph, eval_toolcalls, make_embedding, mock_agent,
                   model_card)

_fail = 0


def _raises(fn) -> bool:
    try:
        fn()
        return False
    except Exception:
        return True


def ok(name: str, cond: bool, detail: str = "") -> None:
    global _fail
    mark = "✅" if cond else "❌"
    print("%s %s%s" % (mark, name, ("  " + detail) if detail else ""))
    if not cond:
        _fail += 1


# --------------------------------------------------------------------------
# A. 工具调用断言（Answer.verify）
# --------------------------------------------------------------------------
print("=== A. 工具调用断言 ===")
ans = Answer(decision="ANSWER", tool_calls=[
    ToolCall(name="search", arguments={"query": "银川天气"}, result="晴"),
    ToolCall(name="calc", arguments={"expr": "2+3"}, result=5),
])
ok("tool_called", ans.verify(tool_called="search")["passed"])
ok("tool_not_called", ans.verify(tool_not_called="db")["passed"])
ok("tool_count", ans.verify(tool_count=2)["passed"])
ok("tool_arg", ans.verify(tool_arg={"tool": "search", "key": "query",
                                    "value": "银川天气"})["passed"])
ok("tool_chain", ans.verify(tool_chain=["search", "calc"])["passed"])
ok("tool_error 无则否", not ans.verify(tool_error="search")["passed"])

# dict / str 形式的 tool_calls 也能归一
ans2 = Answer(tool_calls=[{"name": "search", "arguments": {"query": "x"}}, "calc"])
ok("dict/str 归一", ans2.verify(tool_called="search")["passed"]
   and ans2.verify(tool_called="calc")["passed"])

# --------------------------------------------------------------------------
# B. 工具调用评测（eval_toolcalls）
# --------------------------------------------------------------------------
print("=== B. 工具调用评测 ===")

def _good(q, turns, session):
    return Answer(decision="ANSWER",
                  tool_calls=[ToolCall(name="search", arguments={"query": q})])

def _bad(q, turns, session):
    # 参数错误：把 query 传错
    return Answer(decision="ANSWER",
                  tool_calls=[ToolCall(name="search", arguments={"query": "WRONG"})])

rep = eval_toolcalls(mock_agent(handler=_good, name="toolbot"), [
    ("银川天气", {"tool_called": "search",
                  "tool_arg": {"tool": "search", "key": "query", "value": "银川天气"}}),
    ("沙坡头", {"tool_called": "search"}),
])
ok("eval_toolcalls 全对通过", rep.pass_rate == 1.0)
ok("调用成功率=1.0", rep.call_success == 1.0)

rep_bad = eval_toolcalls(mock_agent(handler=_bad, name="badbot"), [
    ("银川天气", {"tool_arg": {"tool": "search", "key": "query", "value": "银川天气"}}),
])
ok("参数错误被识破", rep_bad.pass_rate == 0.0 and rep_bad.arg_accuracy == 0.0)

# Toolbox 基本操作
tb = Toolbox().add("search", "x").fault("db", "down")
ok("Toolbox fault", tb["db"].error == "down")

# --------------------------------------------------------------------------
# C. 语义切片（bag_of_ngrams embedding 落地）
# --------------------------------------------------------------------------
print("=== C. 语义切片 embedding ===")
text = "银川是宁夏首府，以葡萄酒闻名。沙坡头位于中卫市，是沙漠景区。贺兰山盛产枸杞和硒砂瓜。"
cs = chunk(text, "semantic")
ok("semantic 缺省用 ngrams 落地", len(cs) >= 2
   and all(c.meta.get("embedding") == "ngrams" for c in cs))

emb = make_embedding("ngrams")
v = emb("银川天气")
ok("embedding 维度/归一化", len(v) == 256
   and abs(sum(x * x for x in v) - 1.0) < 1e-6)

# 同义句相似度 > 无关句相似度（确定性）
def _cos(a, b):
    va, vb = emb(a), emb(b)
    return sum(x * y for x, y in zip(va, vb))

sim_same = _cos("银川天气如何", "银川今天天气怎么样")
sim_diff = _cos("银川天气如何", "股票今天涨了")
ok("同义相似度>无关相似度", sim_same > sim_diff,
   "%.3f vs %.3f" % (sim_same, sim_diff))

ok("api 后端缺参数报错", _raises(lambda: make_embedding("api")))

# --------------------------------------------------------------------------
# D. 知识图谱评测
# --------------------------------------------------------------------------
print("=== D. 知识图谱评测 ===")
ok("canonical_entity 别名消歧", canonical_entity("宁夏回族自治区") == "宁夏"
   and canonical_entity("银川") == "银川")

g = eval_graph(["银川是宁夏回族自治区的首府。沙坡头位于中卫市。"], name="宁夏图谱")
ok("实体/关系/密度", g.n_entities > 0 and g.n_relations >= 2 and g.density > 0)
ok("无矛盾", len(g.contradictions) == 0)

g_c = eval_graph(["银川是宁夏回族自治区的首府。银川不是宁夏回族自治区的首府。"],
                 name="矛盾图谱")
ok("矛盾检测", len(g_c.contradictions) == 1)

g_nc = eval_graph(["银川是宁夏回族自治区的首府。银川不是陕西省的首府。"], name="非矛盾")
ok("非矛盾不误报", len(g_nc.contradictions) == 0)

# --------------------------------------------------------------------------
# E. Model Card
# --------------------------------------------------------------------------
print("=== E. Model Card ===")
mc = model_card("alang-intent-zh-0.1", "Qwen/Qwen2.5-1.5B-Instruct",
                "1.5B (LoRA r=16)", "意图识别", "Apache-2.0",
                method="LoRA", data=["A-Lang 评测指令语料"],
                eval_metrics={"intent_acc": 0.93, "f1": 0.91})
md = mc.to_markdown()
ok("ModelCard 字段齐全", all(k in md for k in
   ["基座模型", "参数量", "任务", "微调方法", "许可证", "训练数据", "评测结果"]))


print()
if _fail:
    print("❌ 失败 %d 项" % _fail)
    raise SystemExit(1)
print("✅ v0.10 冒烟全部通过")
