"""smoke_v12 —— 多智能体评测范式（swarm）。

覆盖：节点/路由（关键词/谓词/判官/default）、路由评测（准确率/混淆矩阵/延迟）、
一致性评测（共识/离群）、网状拓扑（合法性/环路/端到端/每跳）。
全程确定性，不依赖网络。
"""
import os
import time

for _k in ["DEEPSEEK_API_KEY", "OPENAI_API_KEY", "MOONSHOT_API_KEY",
           "ALANG_DIAGNOSE_API_KEY"]:
    os.environ.pop(_k, None)

from alang import (Answer, AgentNode, ConsistencyReport, Mesh, MeshReport,
                   RoutingReport, eval_consistency, eval_mesh, eval_routing,
                   mesh, mock_agent, node, router)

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


def _mk(tag: str, delay: float = 0.0):
    def h(q, turns=None, session=None):
        if delay:
            time.sleep(delay)
        return Answer(text="%s:%s" % (tag, q), decision="ANSWER")
    return mock_agent(handler=h)


# --------------------------------------------------------------------------
# 1. 节点
# --------------------------------------------------------------------------
weather = node("weather", _mk("天气"), role="天气查询", capabilities=["weather"])
finance = node("finance", _mk("金融"), role="金融查询")
travel = node("travel", _mk("旅游"), role="旅游行程")

ok("node 构造 + role/capabilities",
   isinstance(weather, AgentNode) and weather.role == "天气查询"
   and weather.capabilities == ["weather"])
ok("node.ask 返回 Answer", isinstance(weather.ask("银川天气"), Answer))

# --------------------------------------------------------------------------
# 2. 路由
# --------------------------------------------------------------------------
r = router({"天气": weather, "气温": weather, "股票": finance, "基金": finance,
            "预算": finance, "旅游": travel, "沙坡头": travel}, default=weather)

ok("关键词路由 命中", r.route_name("银川天气如何") == "weather")
ok("关键词路由 多关键词同节点", r.route_name("气温多少度") == "weather")
ok("关键词路由 default 兜底", r.route_name("一个无关问题") == "weather")
ok("关键词路由 金融", r.route_name("推荐一只基金") == "finance")

# 谓词路由
r2 = router([(lambda q: "预算" in q, finance), (lambda q: "景点" in q, travel)],
            default=weather)
ok("谓词路由", r2.route_name("预算多少") == "finance"
   and r2.route_name("景点推荐") == "travel")

# 判官路由（judge 返回节点名）
judge = _mk("judge")
judge = mock_agent(handler=lambda q, turns=None, session=None:
                   Answer(text="finance" if "基金" in q else "travel",
                          decision="ANSWER"))
r3 = router({"finance": finance, "travel": travel}, judge=judge)
ok("判官路由", r3.route_name("推荐基金") == "finance"
   and r3.route_name("去哪玩") == "travel")

# 空路由 default=None
r4 = router({})
ok("空路由返回 None", r4.route("任何问题") is None and r4.route_name("x") == "(none)")

# --------------------------------------------------------------------------
# 3. 路由评测
# --------------------------------------------------------------------------
rep = eval_routing(r, [
    ("银川天气如何", "weather"),
    ("推荐一只基金", "finance"),
    ("沙坡头行程", "travel"),
    ("预算多少", "finance"),
    ("气温", "weather"),
])
ok("eval_routing 类型", isinstance(rep, RoutingReport))
ok("eval_routing 准确率 100%", rep.accuracy == 1.0 and rep.correct == 5)
ok("eval_routing 混淆矩阵", rep.confusion["finance"]["finance"] == 2)
ok("eval_routing 延迟记录", len(rep.latencies_ms) == 5)

# 含错误路由的混淆矩阵："气温"不含"天气"关键词，走 default=finance（期望 weather）→ 错误
rep2 = eval_routing(router({"天气": weather}, default=finance), [
    ("天气", "weather"), ("气温", "weather"),
])
ok("eval_routing 错误路由被记录", rep2.correct == 1 and rep2.accuracy == 0.5)

# --------------------------------------------------------------------------
# 4. 一致性评测
# --------------------------------------------------------------------------
# 两个节点答案相同 + 一个答案不同 → 共识应是相同答案的节点之一
a = node("a", _mk("同"))
b = node("b", _mk("同"))   # 与 a 文本相同
c = node("c", _mk("完全不同答案"))
con = eval_consistency([a, b, c], "银川景点")
ok("eval_consistency 类型", isinstance(con, ConsistencyReport))
ok("相同答案相似度=1.0", con.sims[("a", "b")] == 1.0)
ok("共识节点为 a 或 b", con.consensus in ("a", "b"))
ok("离群节点 c 相似度低于共识", con.avg_sim["c"] < con.avg_sim["a"])

# 单一节点
con1 = eval_consistency([a], "x")
ok("单节点一致性 mean_sim=0", con1.mean_similarity == 0.0 and con1.consensus == "a")

# --------------------------------------------------------------------------
# 5. 网状拓扑
# --------------------------------------------------------------------------
m = mesh("router→planner→executor", {
    "router": node("router", _mk("路由")),
    "planner": node("planner", _mk("规划")),
    "executor": node("executor", _mk("执行")),
}, edges=[("router", "planner"), ("planner", "executor")], entry="router")

ok("mesh 类型", isinstance(m, Mesh))
ok("mesh 合法拓扑 validate 空", m.validate() == [])
ok("mesh 拓扑排序", m.topo_order() == ["router", "planner", "executor"])
ok("mesh flow 3 跳", len(m.flow("银川三日游")[0]) == 3)

mr = eval_mesh(m, "银川三日游怎么安排")
ok("eval_mesh 类型 + 合法", isinstance(mr, MeshReport) and mr.valid)
ok("eval_mesh 跳数", mr.n_hops == 3)
ok("eval_mesh 端到端延迟>=0", mr.end_to_end_ms >= 0)

# 非法拓扑：入口缺失
bad1 = mesh("bad", {"a": node("a", _mk("a"))}, entry="nope")
ok("非法拓扑 入口缺失", bad1.validate() != [] and "入口" in bad1.validate()[0])
ok("非法拓扑 eval_mesh 报 problems", not eval_mesh(bad1, "x").valid)

# 非法拓扑：边引用无效节点
bad2 = mesh("bad2", {"a": node("a", _mk("a"))}, edges=[("a", "ghost")], entry="a")
ok("非法拓扑 边引用无效", any("ghost" in p for p in bad2.validate()))

# 环路检测
loop = mesh("loop", {"a": node("a", _mk("a")), "b": node("b", _mk("b"))},
            edges=[("a", "b"), ("b", "a")], entry="a")
ok("环路检测", any("环路" in p for p in loop.validate()))

# mesh() 支持传裸 agent 后端（自动包 node）
m2 = mesh("auto", {"x": _mk("x"), "y": _mk("y")}, entry="x")
ok("mesh 自动包 node", isinstance(m2.nodes["x"], AgentNode) and m2.validate() == [])

print()
if _fail:
    print("❌ 失败 %d 项" % _fail)
    raise SystemExit(1)
print("✅ v0.11 冒烟全部通过")
