"""v0.9 冒烟：token 级指标 + 切片策略 + 知识库评测。

零外部依赖、确定性运行。断言失败抛异常，全部通过 exit 0。
"""
from alang import (Answer, Chunk, chunk, compare, estimate_cost, eval_chunking,
                   eval_knowledge_base, extract_triples, mock_agent, press,
                   retrieve)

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
# A. token 级指标（Answer.usage → input/output/cost/TTFT）
# --------------------------------------------------------------------------
print("=== A. token 级指标 ===")
ans = Answer(text="hi", usage={"input_tokens": 100, "output_tokens": 50,
                               "cost": 0.0007, "ttft_ms": 120.5})
ok("input_tokens", ans.input_tokens == 100)
ok("output_tokens", ans.output_tokens == 50)
ok("total_tokens", ans.total_tokens == 150)
ok("cost", ans.cost == 0.0007)
ok("ttft_ms", ans.ttft_ms == 120.5)

# OpenAI 风格 usage 键别名
ans2 = Answer(usage={"prompt_tokens": 30, "completion_tokens": 20})
ok("openai 键别名", ans2.input_tokens == 30 and ans2.output_tokens == 20
   and ans2.total_tokens == 50)

c = estimate_cost(1000, 500, model="deepseek-chat")
expect_c = round((1000 / 1e6) * 2.0 + (500 / 1e6) * 8.0, 6)
ok("estimate_cost(deepseek)", abs(c - expect_c) < 1e-9)
ok("estimate_cost 无 token 返回 None", estimate_cost(None, None) is None)

# press 聚合 token
def _h(q, turns, session):
    return Answer(text="ok", usage={"input_tokens": 10, "output_tokens": 5,
                                    "cost": 0.0001, "ttft_ms": 3.0})

rep = press(mock_agent(handler=_h, name="tk"), ["a", "b", "c"], qps=10000)
ok("press 聚合 token", rep.total_input_tokens == 30 and rep.total_output_tokens == 15
   and rep.total_tokens == 45)
ok("press 聚合成本", rep.total_cost is not None and rep.total_cost > 0)
ok("press 聚合 TTFT", len(rep.ttft_ms) == 3 and rep.avg_ttft_ms > 0)

# compare 多一列 token
cmp = compare(mock_agent(handler=_h, name="a"), mock_agent(handler=_h, name="b"),
              questions=["q1"])
ok("compare token 列", cmp.rows[0].total_tokens == 15 and cmp.rows[1].total_tokens == 15)
md = cmp.to_markdown()
ok("compare 报告含 token 表头", "token" in md)

# --------------------------------------------------------------------------
# B. 切片策略
# --------------------------------------------------------------------------
print("=== B. 切片策略 ===")
text = "银川是宁夏回族自治区的首府。沙坡头位于中卫市，是著名的沙漠景区。贺兰山位于银川西北，盛产葡萄酒。宁夏的硒砂瓜很有名。"

cs_fixed = chunk(text, "fixed", chunk_size=12, overlap=0)
ok("fixed 不超长", all(len(c.text) <= 12 for c in cs_fixed) and len(cs_fixed) > 1)

cs_sent = chunk(text, "sentence", max_sentences=2)
ok("sentence 按句打包", len(cs_sent) == 2)

cs_rec = chunk(text, "recursive", chunk_size=20)
ok("recursive 产出块", len(cs_rec) >= 1)

cs_pc = chunk(text, "parent_child", parent_size=24, child_size=8)
ok("parent_child 携带父块", all(c.meta.get("parent") for c in cs_pc))

cs_ont = chunk(text, "ontology", ontology_terms=["银川", "沙坡头", "贺兰山"])
ok("ontology 命中术语", any(c.meta.get("ontology_hits") for c in cs_ont))

ok("chunk 未知策略报错", _raises(lambda: chunk(text, "nope")))

# --------------------------------------------------------------------------
# C. 检索 + 切片评测
# --------------------------------------------------------------------------
print("=== C. 检索 + 切片评测 ===")
queries = [("宁夏的首府是哪里", "银川是宁夏回族自治区的首府"),
           ("沙坡头在哪里", "沙坡头位于中卫市")]

top = retrieve("宁夏的首府", cs_sent, k=1)
ok("词法检索命中", top and "银川" in top[0].text)

def _emb(t: str):
    # 确定性伪嵌入：长度 + 去重字符数
    return [float(len(t)), float(len(set(t)))]

top_v = retrieve("宁夏的首府", cs_sent, k=1, embed_fn=_emb)
ok("向量检索可跑", bool(top_v))

reps = eval_chunking(text, queries, chunkers=["sentence", "fixed"], k=3)
ok("eval_chunking 多策略", len(reps) == 2)
for r in reps:
    ok("eval_chunking recall[%s]" % r.strategy, r.recall > 0, "recall=%.2f" % r.recall)
ok("sentence 完整性=1.0", reps[0].integrity == 1.0)

# --------------------------------------------------------------------------
# D. 三元组 + 知识库评测
# --------------------------------------------------------------------------
print("=== D. 三元组 + 知识库评测 ===")
triples = extract_triples("银川是宁夏回族自治区的首府。沙坡头位于中卫市。")
ok("三元组抽取", any(t[0] == "银川" for t in triples)
   and any(t[0] == "沙坡头" for t in triples))

kb = eval_knowledge_base(
    [text], name="宁夏文旅知识库",
    ontology=["银川", "贺兰山", "沙坡头", "硒砂瓜"],
    domain="文旅", domain_terms=["沙漠景区", "葡萄酒"],
    queries=queries)
ok("本体论覆盖", kb.ontology_coverage == 1.0)
ok("索引召回", kb.vector_recall == 1.0)
ok("图谱三元组", len(kb.graph_triples) >= 2)
ok("领域覆盖", kb.domain_coverage == 1.0)


print()
if _fail:
    print("❌ 失败 %d 项" % _fail)
    raise SystemExit(1)
print("✅ v0.9 冒烟全部通过")
