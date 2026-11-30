"""多智能体评测范式（swarm）—— v1.0。

把「MCP 多智能体 / 网状拓扑」变成可断言的评测范式，对齐愿景 §3「工具调用 / MCP 多智能体 / 网状拓扑」。

三大范式（与 compare / eval_chunking / eval_toolcalls 同构）：

1. 消息路由评测 `eval_routing(router, cases)` —— 一个 query 进来，该路由到哪个节点、
   实际路由到了谁，测路由准确率 / 混淆矩阵 / 路由延迟。
2. 多智能体一致性 `eval_consistency(nodes, query)` —— 多个节点回答同一问题，
   测答案一致性（两两相似度）、共识（多数派）、歧义（离群节点）。
3. 网状拓扑评测 `eval_mesh(mesh, query)` —— 拓扑合法性（无环 / 可达 / 边引用有效）
   + 协作链路端到端延迟 + 每跳延迟。

    from alang import node, router, mesh, eval_routing, eval_consistency, eval_mesh

    weather = node("weather", mock_agent(handler=...), role="天气")
    finance = node("finance", mock_agent(handler=...), role="金融")
    r = router({"天气": weather, "股票": finance}, default=weather)

    rep = eval_routing(r, [("银川天气如何", "weather"), ("推荐一只基金", "finance")])

节点可以是任意 `load()` 可识别的后端，包括 `mcp_agent("mcp://...")` ——
于是「多个 MCP 服务器」天然构成一张多智能体网状拓扑，可统一评测。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

from .agent import Agent, Answer, load
from .embedding import make_embedding

# 文本相似度（复用 embedding 向量：L2 归一化后点积即余弦）
def _sim(a: list[float], b: list[float]) -> float:
    if not a or not b:
        return 0.0
    return sum(x * y for x, y in zip(a, b))


# --------------------------------------------------------------------------
# 节点 / 路由 / 拓扑
# --------------------------------------------------------------------------
@dataclass
class AgentNode:
    """拓扑中的一个智能体节点。agent 为任意 load() 可识别后端（含 MCP）。"""
    name: str
    agent: Any
    role: str = ""
    capabilities: list[str] = field(default_factory=list)

    def ask(self, question: str, turns: list[str] | None = None,
            session: str | None = None) -> Answer:
        return load(self.agent)(question, turns=turns, session=session)


def node(name: str, agent: Any, *, role: str = "",
         capabilities: Sequence[str] | None = None) -> AgentNode:
    return AgentNode(name, agent, role=role, capabilities=list(capabilities or []))


class Router:
    """消息路由器：按规则把 query 分派到节点。

    规则 matcher 可为：
    - str：关键词（query 含该词即命中）
    - callable(query) -> bool：谓词
    default 兜底；judge 为可选「判官 agent」（其返回文本 = 目标节点名，逐节点匹配）。
    """

    def __init__(self, routes: Mapping[str, Any] | Iterable[tuple[Any, Any]] | None = None,
                 *, default: AgentNode | None = None, judge: Any = None) -> None:
        self.rules: list[tuple[Any, AgentNode]] = []
        if isinstance(routes, Mapping):
            for matcher, nd in routes.items():
                self.rules.append((matcher, nd))
        else:
            self.rules = list(routes or [])
        self.default = default
        self.judge = judge

    def route(self, question: str) -> AgentNode | None:
        for matcher, nd in self.rules:
            if callable(matcher):
                if matcher(question):
                    return nd
            elif matcher is not None and str(matcher) in question:
                return nd
        if self.judge is not None:
            ans: Answer = load(self.judge)(question)
            target = (ans.text or str(ans.decision)).strip()
            for _, nd in self.rules:
                if target and (nd.name == target or nd.name in target):
                    return nd
        return self.default

    def route_name(self, question: str) -> str:
        nd = self.route(question)
        return nd.name if nd is not None else "(none)"


def router(routes: Mapping[str, Any] | Iterable[tuple[Any, Any]] | None = None,
           *, default: AgentNode | None = None, judge: Any = None) -> Router:
    return Router(routes, default=default, judge=judge)


@dataclass
class Mesh:
    """多智能体网状拓扑：节点 + 有向边 + 入口节点。

    edges 为 [(from, to)]。入口 entry 必须存在于 nodes。
    边语义：消息从上游节点流向下游（下游以「query + 上游输出」为上下文）。
    """
    name: str
    nodes: dict[str, AgentNode]
    edges: list[tuple[str, str]] = field(default_factory=list)
    entry: str = "router"

    def predecessors(self, name: str) -> list[str]:
        return [f for f, t in self.edges if t == name]

    def validate(self) -> list[str]:
        """返回拓扑问题列表（空 = 合法）。"""
        problems: list[str] = []
        if self.entry not in self.nodes:
            problems.append("入口 %r 不在节点集" % self.entry)
        names = set(self.nodes)
        for f, t in self.edges:
            if f not in names:
                problems.append("边起点 %r 不是已定义节点" % f)
            if t not in names:
                problems.append("边终点 %r 不是已定义节点" % t)
        # 环检测（DFS 三色）
        color: dict[str, int] = {n: 0 for n in names}  # 0=白 1=灰 2=黑
        adj: dict[str, list[str]] = defaultdict(list)
        for f, t in self.edges:
            adj[f].append(t)

        def _dfs(n: str) -> list[str]:
            stack: list[str] = []
            color[n] = 1
            for m in adj.get(n, []):
                if m not in color:
                    continue  # 边引用无效节点，已在前面记录问题
                if color[m] == 1:
                    stack.append("环路：%s → %s" % (n, m))
                elif color[m] == 0:
                    stack.extend(_dfs(m))
            color[n] = 2
            return stack

        for n in list(names):
            if color[n] == 0:
                problems.extend(_dfs(n))
        return problems

    def topo_order(self) -> list[str]:
        """拓扑排序（Kahn）。假定已 validate 无环。"""
        indeg = {n: 0 for n in self.nodes}
        adj: dict[str, list[str]] = defaultdict(list)
        for f, t in self.edges:
            if f in self.nodes and t in self.nodes:
                adj[f].append(t)
                indeg[t] += 1
        from collections import deque
        q: deque[str] = deque([n for n, d in indeg.items() if d == 0])
        order: list[str] = []
        while q:
            n = q.popleft()
            order.append(n)
            for m in adj.get(n, []):
                indeg[m] -= 1
                if indeg[m] == 0:
                    q.append(m)
        return order

    def flow(self, question: str) -> tuple[list[tuple[str, Answer]], dict[str, str]]:
        """从入口沿拓扑逐跳协作调用，返回 [(节点名, Answer)] 与 {节点名: 文本}。"""
        order = self.topo_order()
        outputs: dict[str, str] = {}
        hops: list[tuple[str, Answer]] = []
        for name in order:
            nd = self.nodes[name]
            upstream = [(p, outputs[p]) for p in self.predecessors(name) if p in outputs]
            ctx = question
            if upstream:
                ctx = question + "\n" + "\n".join("[%s]: %s" % (p, t) for p, t in upstream)
            ans = nd.ask(ctx)
            outputs[name] = ans.text or str(ans.decision)
            hops.append((name, ans))
        return hops, outputs


def mesh(name: str, nodes: Mapping[str, Any] | dict[str, AgentNode],
         edges: Sequence[tuple[str, str]] | None = None,
         entry: str = "router") -> Mesh:
    """构建网状拓扑。nodes 可为 {名: AgentNode} 或 {名: agent 后端}。"""
    nds: dict[str, AgentNode] = {}
    for k, v in nodes.items():
        nds[k] = v if isinstance(v, AgentNode) else AgentNode(k, v)
    return Mesh(name, nds, edges=list(edges or []), entry=entry)


# --------------------------------------------------------------------------
# 评测报告
# --------------------------------------------------------------------------
@dataclass
class RoutingReport:
    router: str
    total: int = 0
    correct: int = 0
    results: list[dict[str, Any]] = field(default_factory=list)
    confusion: dict[str, dict[str, int]] = field(default_factory=dict)
    latencies_ms: list[float] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return round(self.correct / self.total, 4) if self.total else 0.0

    @property
    def mean_latency_ms(self) -> float:
        return round(sum(self.latencies_ms) / len(self.latencies_ms), 2) if self.latencies_ms else 0.0

    def to_markdown(self) -> str:
        L = ["# 消息路由评测 · %s" % self.router, "",
             "| 指标 | 值 |", "|---|---|",
             "| 用例数 / 正确 | %d / %d |" % (self.total, self.correct),
             "| 路由准确率 | %.1f%% |" % (self.accuracy * 100),
             "| 平均路由延迟 | %.2f ms |" % self.mean_latency_ms, "",
             "| query | 期望 | 实际 | 结果 |", "|---|---|---|---|"]
        for r in self.results:
            L.append("| %s | %s | %s | %s |" % (
                r["query"], r["expected"], r["actual"],
                "✅" if r["correct"] else "❌"))
        if self.confusion:
            L.append("")
            L.append("### 混淆矩阵（期望 → 实际）")
            L.append("| 期望 \\ 实际 | %s |" % " | ".join(sorted(
                {k for d in self.confusion.values() for k in d})))
            L.append("|%s|" % "---|" * (1 + len(set(
                {k for d in self.confusion.values() for k in d}))))
            for exp, actuals in sorted(self.confusion.items()):
                L.append("| %s | %s |" % (exp, " | ".join(
                    str(actuals.get(k, 0)) for k in sorted(
                        {k for d in self.confusion.values() for k in d}))))
        return "\n".join(L)

    def report(self) -> "RoutingReport":
        print(self.to_markdown())
        return self


@dataclass
class ConsistencyReport:
    query: str
    answers: dict[str, str] = field(default_factory=dict)
    sims: dict[tuple[str, str], float] = field(default_factory=dict)
    avg_sim: dict[str, float] = field(default_factory=dict)

    @property
    def mean_similarity(self) -> float:
        return round(sum(self.sims.values()) / len(self.sims), 4) if self.sims else 0.0

    @property
    def consensus(self) -> str:
        return max(self.avg_sim, key=self.avg_sim.get) if self.avg_sim else ""

    def outliers(self, threshold: float = 0.3) -> list[str]:
        return [n for n, s in self.avg_sim.items() if s < threshold]

    def to_markdown(self) -> str:
        L = ["# 多智能体一致性 · %s" % self.query, "",
             "| 指标 | 值 |", "|---|---|",
             "| 平均两两相似度 | %.3f |" % self.mean_similarity,
             "| 共识节点 | %s |" % (self.consensus or "-"),
             "| 离群节点（<0.3） | %s |" % (", ".join(self.outliers()) or "无"), "",
             "| 节点 | 回答 | 平均相似度 |", "|---|---|---|"]
        for n, txt in self.answers.items():
            L.append("| %s | %s | %.3f |" % (n, txt[:40], self.avg_sim.get(n, 0.0)))
        return "\n".join(L)

    def report(self) -> "ConsistencyReport":
        print(self.to_markdown())
        return self


@dataclass
class MeshReport:
    name: str
    problems: list[str] = field(default_factory=list)
    hops: list[tuple[str, Answer]] = field(default_factory=list)
    end_to_end_ms: float = 0.0

    @property
    def valid(self) -> bool:
        return not self.problems

    @property
    def n_hops(self) -> int:
        return len(self.hops)

    def to_markdown(self) -> str:
        L = ["# 网状拓扑评测 · %s" % self.name, "",
             "| 指标 | 值 |", "|---|---|",
             "| 拓扑合法性 | %s |" % ("✅ 合法" if self.valid else "❌ " + "; ".join(self.problems)),
             "| 协作跳数 | %d |" % self.n_hops,
             "| 端到端延迟 | %.2f ms |" % self.end_to_end_ms, "",
             "| 节点 | 每跳延迟(ms) | 回答 |", "|---|---|---|"]
        for name, ans in self.hops:
            L.append("| %s | %.2f | %s |" % (name, ans.latency_ms or 0.0,
                                            (ans.text or str(ans.decision))[:40]))
        return "\n".join(L)

    def report(self) -> "MeshReport":
        print(self.to_markdown())
        return self


# --------------------------------------------------------------------------
# 评测入口
# --------------------------------------------------------------------------
def eval_routing(r: Router | Any, cases: Iterable[Any],
                 *, labels: Iterable[str] | None = None) -> RoutingReport:
    """对路由器做消息路由评测。

    cases: [(query, expected_node_name)] 或 [(query, expected, label)]。
    指标：路由准确率、混淆矩阵（期望→实际）、平均路由延迟。
    """
    rt = r if isinstance(r, Router) else router(r)
    results: list[dict[str, Any]] = []
    confusion: dict[str, dict[str, int]] = {}
    latencies: list[float] = []
    correct = 0
    for item in cases:
        if isinstance(item, (tuple, list)) and len(item) == 3:
            q, expected, _ = item
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            q, expected = item
        else:
            q, expected = item, None
        q = str(q)
        t0 = __import__("time").perf_counter()
        actual = rt.route_name(q)
        latencies.append((__import__("time").perf_counter() - t0) * 1000)
        ok = (actual == str(expected)) if expected is not None else (actual != "(none)")
        if ok:
            correct += 1
        confusion.setdefault(str(expected), {}).setdefault(actual, 0)
        confusion[str(expected)][actual] += 1
        results.append({"query": q, "expected": str(expected), "actual": actual, "correct": ok})
    return RoutingReport(router="router", total=len(results), correct=correct,
                         results=results, confusion=confusion, latencies_ms=latencies)


def eval_consistency(nodes: Sequence[Any], query: str, *,
                     embed_fn: Callable[[str], list[float]] | None = None) -> ConsistencyReport:
    """多个节点回答同一问题，测一致性。

    - answers: 各节点回答文本
    - sims: 两两相似度（默认 ngrams 确定性向量）
    - avg_sim: 每个节点到其他节点的平均相似度（识别共识 / 离群）
    - consensus: 平均相似度最高者（多数派）
    """
    emb = embed_fn or make_embedding("ngrams")
    nd_list: list[AgentNode] = []
    for n in nodes:
        nd_list.append(n if isinstance(n, AgentNode) else AgentNode(getattr(n, "name", "n%d" % len(nd_list)), n))
    answers: dict[str, str] = {}
    for nd in nd_list:
        ans = nd.ask(query)
        answers[nd.name] = ans.text or str(ans.decision)

    names = list(answers)
    vecs = {n: emb(answers[n]) for n in names}
    sims: dict[tuple[str, str], float] = {}
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            sims[(names[i], names[j])] = round(_sim(vecs[names[i]], vecs[names[j]]), 4)
    avg_sim: dict[str, float] = {}
    for n in names:
        others = [s for (a, b), s in sims.items() if a == n or b == n]
        avg_sim[n] = round(sum(others) / len(others), 4) if others else 0.0
    return ConsistencyReport(query=query, answers=answers, sims=sims, avg_sim=avg_sim)


def eval_mesh(m: Mesh, query: str) -> MeshReport:
    """评测网状拓扑：合法性 + 协作链路端到端/每跳延迟。"""
    problems = m.validate()
    if problems:
        return MeshReport(name=m.name, problems=problems)
    t0 = __import__("time").perf_counter()
    hops, _ = m.flow(query)
    end_to_end = (__import__("time").perf_counter() - t0) * 1000
    return MeshReport(name=m.name, problems=problems, hops=hops,
                      end_to_end_ms=round(end_to_end, 2))
