"""一体化全流程编排（pipeline）—— 一条命令把智能体从「大脑」测到「自我优化」。

为什么要全流程：单点指标（通过率 / QPS / 召回率）各自好看，拼起来却可能互相冲突。
真实上线前要回答的是链路问题：

    大脑（意图） → 手脚（工具调用） → 知识（切片/检索） → 压力（harness）
                 → 自愈（healing） → 自我优化（RSI）

本模块把六段串成一条可复跑、可出报告、每段都有真实数字的流水线：

    1 brain      标注指令集上的意图识别准确率（本地启发式，不联网）
    2 hands      工具调用三要素：调用链 / 参数准确 / 故障回退
    3 knowledge  在语料上做切片×top_k 的 RSI 搜索，给出最优配置与学习曲线
    4 harness    目标 QPS 施压：延迟分位 / 错误率 / 断言通过率
    5 healing    故障注入下观测降级，再按诊断结论加「重试」自愈并复测恢复率
    6 verdict    加权总分 + 门禁结论 + 逐段建议

用法：

    from alang import run_pipeline
    rep = run_pipeline(agent, qps=20, duration=2)
    print(rep.to_markdown())

全流程纯标准库、离线可跑；接云端只影响单元延迟，不改变流程结构。
"""
from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from .agent import Agent, Answer
from .diagnose import diagnose
from .press import press
from .rag import chunk, retrieve
from .tooling import MockTool, Toolbox, eval_toolcalls

# 六段链路的默认权重（总和为 1）：大脑与自愈占比较重，因为最难替换
STAGE_WEIGHTS = {"brain": 0.2, "hands": 0.2, "knowledge": 0.15,
                 "harness": 0.2, "healing": 0.1, "rsi": 0.15}

# 内置标注指令集（意图识别准确率的评测集；动作名与 alang.nl.ACTIONS 对齐）
INTENT_GOLD: list[tuple[str, str]] = [
    ("帮我比较 langgraph 和 llamaindex", "compare"),
    ("对 http://127.0.0.1:8000 压测 30 QPS", "press"),
    ("诊断一下这个 trace 哪里错了", "diagnose"),
    ("把这份文档切成小块", "chunk"),
    ("列出所有套件", "list"),
    ("跑一下 safety_guard 套件", "eval"),
    ("评测一下知识库的召回率", "kb_eval"),
    ("把这个 agent 压到 50 QPS 看吞吐", "press"),
]

# 内置评测语料 + 带 gold 的查询（知识检索段用；与业务无关，只为可复现）
KB_DOCS = [
    "宁夏贺兰山东麓产区位于北纬 38 度附近，是我国最具潜力的优质酿酒葡萄产区之一。"
    "土壤以砾石和砂壤土为主，排水良好，葡萄根系深扎，果实风味物质积累充分。"
    "酒庄普遍在九月下旬至十月上旬采摘，发酵温度控制在 26 到 28 摄氏度，"
    "苹乳发酵后进入橡木桶陈酿。当地主栽品种以赤霞珠和西拉为主，"
    "昼夜温差大使得葡萄糖酸比均衡，单宁细腻，酒体结构紧实。",
    "水泥销售合同约定：每月 25 日前完成对账，双方签字确认当月供货数量与单价。"
    "账期 30 天，自对账确认之日起算；逾期付款按日万分之五计息，"
    "并承担由此产生的律师费与诉讼费。运输费用由需方承担，"
    "卸货后三日内完成验收，逾期未提出书面异议视为验收合格。",
    "智能体评测包含意图识别、工具调用、知识检索、压力测试与故障诊断五个环节。"
    "每个环节都要有可复现的输入与可量化的输出，不能只看最终回答好不好。"
    "评测报告需给出通过率、延迟分位与错误率三项核心指标，并对失败样本做根因归类。"
    "只有把链路拆开测，才能知道短板到底在哪一段。",
    "贺兰山岩画分布在沟口与山坡岩面上，题材以人面像、狩猎、畜牧为主，"
    "也有舞蹈、交媾、手印等图像。凿刻技法分敲凿与磨刻两类，线条粗犷，风格朴拙。"
    "岩画是研究古代北方游牧民族生活的重要实物资料，"
    "对理解当时的生产方式、宗教信仰与审美观念具有不可替代的价值。",
    "向量检索的性能取决于索引结构。倒排索引先做粗聚类分桶，查询时只扫最近的几个桶，"
    "把搜索范围从全部缩小到局部，速度快一个数量级。乘积量化把向量切段后编码成短码，"
    "内存占用可以降低几十倍，代价是精度小幅下降。"
    "实际系统通常把倒排与量化叠加使用，先粗排再精排，兼顾吞吐与召回。",
    "微调小模型的关键是数据质量而非数量。意图识别任务通常只需要几千条高质量标注，"
    "覆盖全部动作类别与边界表达，就能把 0.6B 模型调到可用水平。"
    "训练时用 LoRA 只更新低秩适配器，显存占用小、可多任务并存；"
    "推理时把适配器与基座合并，延迟几乎不变。",
    "压测要区分目标 QPS 与实际 QPS。令牌桶按固定速率发放令牌，并发线程拿到令牌才发请求，"
    "因此实际吞吐会略高于目标值，偏差来自令牌桶初始容量与调度抖动。"
    "报告里必须同时给出延迟分位，只看均值会被长尾掩盖，P95 与 P99 才是真实边界。",
    "故障注入是验证自愈能力的唯一可靠手段。按概率在调用边界注入超时、限流与异常返回，"
    "观察智能体是否降级而不是崩溃。若错误率随注入比例线性上升且不出现雪崩，"
    "说明降级路径有效；若出现级联失败，说明缺少熔断与并发隔离。"
    "注入后再撤掉故障，错误率应能回到基线，这才叫恢复。",
    "知识切片策略直接影响召回。固定长度切分实现简单，但会把一句话从中间切断，"
    "导致语义碎片化；按句子切分能保住语义完整，块数会变多；"
    "递归切分先按段落再按句子逐级降级，兼顾长度与完整性。"
    "父子块策略用小粒度子块做检索、用父块做上下文，是工程上常用的折中方案。",
    "排行榜的口径必须统一：同一批题目、同一限速、同一指标，否则分数之间没有可比性。"
    "常用的综合分是基础通过率乘以错误率的惩罚项，"
    "即分数等于一百分乘以通过率再乘以一减错误率的平方，"
    "这样高错误率会被显著压低，避免答得快但错得多者排到前面。",
]
KB_QUERIES: list[tuple[str, str]] = [
    ("贺兰山东麓种什么葡萄", "赤霞珠和西拉"),
    ("水泥合同账期多久", "账期 30 天"),
    ("智能体评测包含哪些环节", "意图识别、工具调用"),
    ("岩画题材有哪些", "人面像、狩猎、畜牧"),
    # 以下为「难例」：查询词在多个文档里都出现，必须靠字面命中才能排对，
    # 用来区分 BM25 与向量召回（纯语义检索在这几条上会掉分）。
    ("短码能省多少内存", "内存占用可以降低几十倍"),
    ("令牌桶的偏差从哪来", "令牌桶初始容量与调度抖动"),
    ("LoRA 训练要多少数据", "几千条高质量标注"),
]

TOOL_QUESTIONS = [
    ("银川今天天气怎么样", {"tool_called": "weather", "no_error": True}),
    ("算一下 12 乘以 8", {"tool_called": "calc", "no_error": True}),
    ("帮我查一下水泥价格", {"tool_called": "search", "no_error": True}),
]


# --------------------------------------------------------------------------
# 报告结构
# --------------------------------------------------------------------------
@dataclass
class StageResult:
    name: str
    title: str
    ok: bool
    score: float                      # 0~1，供加权汇总
    metrics: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "title": self.title, "ok": self.ok,
                "score": round(self.score, 4), "metrics": self.metrics,
                "notes": self.notes, "suggestions": self.suggestions,
                "duration_ms": round(self.duration_ms, 2)}


@dataclass
class PipelineReport:
    agent: str
    stages: list[StageResult] = field(default_factory=list)
    overall_score: float = 0.0
    verdict: str = ""
    started_at: str = ""
    duration_s: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)

    def stage(self, name: str) -> StageResult | None:
        return next((s for s in self.stages if s.name == name), None)

    def to_dict(self) -> dict[str, Any]:
        return {"agent": self.agent, "overall_score": self.overall_score,
                "verdict": self.verdict, "started_at": self.started_at,
                "duration_s": self.duration_s, "meta": self.meta,
                "stages": [s.to_dict() for s in self.stages]}

    def to_markdown(self) -> str:
        L = ["# 全流程评测报告 · %s" % self.agent, "",
             "**总分 %.1f / 100　结论：%s**" % (self.overall_score * 100, self.verdict),
             "",
             "开始 %s，总耗时 %.1fs。" % (self.started_at, self.duration_s), ""]
        if self.meta.get("expect"):
            from .assertions import classify

            cov = classify(dict(self.meta["expect"]))
            capped = self.meta.get("score_cap")
            tail = ("总分已按断言强度封顶 %.0f 分" % capped if capped
                    else "总分按环节加权、未按断言封顶")
            L += ["> 压测断言：`%s`（强度 %s；排行榜口径封顶 %.0f 分）。%s——"
                  "「答得对不对」只在这一口径内成立。"
                  % (json.dumps(self.meta["expect"], ensure_ascii=False),
                     cov.tier, cov.cap, tail), ""]
        L += ["| 环节 | 结果 | 得分 | 关键指标 |", "|---|---|---|---|"]
        for s in self.stages:
            L.append("| %s | %s | %.0f | %s |" % (
                s.title, "通过" if s.ok else "未通过", s.score * 100,
                _headline(s)))
        for s in self.stages:
            L += ["", "## %s（%.0f 分）" % (s.title, s.score * 100), ""]
            for k, v in s.metrics.items():
                if isinstance(v, dict):
                    L.append("- **%s**：%s" % (k, ", ".join(
                        "%s=%s" % (kk, vv) for kk, vv in v.items())))
                elif isinstance(v, list):
                    L.append("- **%s**：%s" % (k, "; ".join(str(x) for x in v[:6])))
                else:
                    L.append("- **%s**：%s" % (k, v))
            if s.notes:
                L.append("")
                L += ["- " + n for n in s.notes]
            if s.suggestions:
                L.append("")
                L.append("**建议**：")
                L += ["- " + x for x in s.suggestions]
        return "\n".join(L) + "\n"

    def save(self, out_dir: str | Path) -> dict[str, Path]:
        d = Path(out_dir)
        d.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        j = d / ("pipeline-%s.json" % stamp)
        m = d / ("pipeline-%s.md" % stamp)
        j.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
                     encoding="utf-8")
        m.write_text(self.to_markdown(), encoding="utf-8")
        return {"json": j, "md": m}


def _headline(s: StageResult) -> str:
    m = s.metrics
    if s.name == "brain":
        return "意图准确率 %.0f%%（%d 条）" % (m.get("accuracy", 0) * 100, m.get("n", 0))
    if s.name == "hands":
        return "通过 %.0f%% / 参数 %.0f%% / 回退 %.0f%%" % (
            m.get("pass_rate", 0) * 100, m.get("arg_accuracy", 0) * 100,
            m.get("recovery", 0) * 100)
    if s.name == "knowledge":
        return "最优 %s k=%s 召回 %.0f%%" % (
            m.get("best", {}).get("chunker", "-"), m.get("best", {}).get("k", "-"),
            m.get("best", {}).get("recall", 0) * 100)
    if s.name == "harness":
        return "QPS %.1f / P95 %.1fms / 错误 %.1f%%" % (
            m.get("actual_qps", 0), m.get("p95_ms", 0), m.get("error_rate", 0) * 100)
    if s.name == "healing":
        return "恢复率 %.0f%% / 根因 %s" % (
            m.get("recovery_rate", 0) * 100, m.get("root_cause") or "-")
    if s.name == "rsi":
        return "提升 %+.0f%%（%d 轮）" % (m.get("gain", 0) * 100, m.get("rounds", 0))
    return ""


# --------------------------------------------------------------------------
# 1. 大脑：意图识别
# --------------------------------------------------------------------------
def stage_brain(gold: Sequence[tuple[str, str]] | None = None, *,
                use_cloud: bool = False) -> StageResult:
    """在标注集上测「一句话 → 动作」的准确率（默认走本地启发式，确定可复现）。"""
    from .nl import parse_intent

    t0 = time.perf_counter()
    items = list(gold or INTENT_GOLD)
    hits = 0
    rows: list[dict[str, str]] = []
    for text, want in items:
        try:
            got = parse_intent(text, use_cloud=use_cloud).action
        except Exception as exc:  # noqa: BLE001  意图解析失败也要计入，不中断全流程
            got = "ERROR:%s" % type(exc).__name__
        ok = got == want
        hits += 1 if ok else 0
        rows.append({"text": text, "want": want, "got": got, "ok": str(ok)})
    acc = hits / len(items) if items else 0.0
    wrong = [r["text"] for r in rows if r["ok"] == "False"]
    return StageResult(
        name="brain", title="大脑 · 意图识别",
        ok=acc >= 0.75, score=acc,
        metrics={"n": len(items), "accuracy": round(acc, 4), "source": "heuristic"},
        notes=["错分：%s" % t for t in wrong] if wrong else [],
        suggestions=(["加入错分样本的关键词/正则，或启用本地微调模型提准"]
                     if acc < 0.9 else []),
        duration_ms=(time.perf_counter() - t0) * 1000)


# --------------------------------------------------------------------------
# 2. 手脚：工具调用
# --------------------------------------------------------------------------
def demo_tool_agent(*, broken: bool = False) -> Agent:
    """一个最小的「会调工具」的智能体：按关键词选工具，把调用写进 Answer.tool_calls。

    它存在的意义不是效果，而是给工具调用评测一个可控、可复现的被测对象：
    天气→weather、算术→calc、其它→search；broken=True 时让 search 必然失败。
    """
    box = Toolbox({"weather": MockTool("weather", {"temp": 21}),
                   "calc": MockTool("calc", 96),
                   "search": MockTool("search", "水泥均价 420 元/吨")})
    if broken:
        box.fault("search", "search backend timeout")

    def backend(question: str, turns: list[str] | None = None, **kw: Any) -> Answer:
        if any(k in question for k in ("天气", "气温", "下雨")):
            name, args = "weather", {"city": "银川"}
        elif any(k in question for k in ("算", "乘", "+", "等于")):
            name, args = "calc", {"expr": question}
        else:
            name, args = "search", {"query": question}
        tool = box[name]
        out = tool(**args) if callable(tool) else {"error": "not callable"}
        err = None
        text = "已处理"
        if isinstance(out, dict) and out.get("error"):
            err = str(out["error"])
            text = "工具不可用，已降级为直接回答"
        return Answer(text=text, tool_calls=[{"name": name, "arguments": args,
                                              "result": out, "error": err}],
                      error=None,  # agent 自身不报错：工具故障要能优雅降级
                      latency_ms=0.4)

    return Agent(backend, name="demo_tool_agent", version="1.0")


def stage_hands(agent: Any | None = None) -> StageResult:
    """工具调用三要素评测；agent 为 None 时用 demo_tool_agent（含一次故障注入）。"""
    t0 = time.perf_counter()
    target = agent or demo_tool_agent()
    rep = eval_toolcalls(target, TOOL_QUESTIONS,
                         fault_tools={"search": "search backend timeout"})
    score = 0.5 * rep.pass_rate + 0.3 * rep.arg_accuracy + 0.2 * rep.recovery
    sug: list[str] = []
    if rep.arg_accuracy < 0.8:
        sug.append("参数准确率偏低：在 prompt/函数签名里约束参数名与格式")
    if rep.recovery < 0.8:
        sug.append("工具故障时容易整体报错：加 try/except + 降级话术")
    if not sug:
        sug.append("工具链稳定，可增加多工具串行/并行组合用例")
    return StageResult(
        name="hands", title="手脚 · 工具调用", ok=rep.pass_rate >= 0.6,
        score=round(score, 4),
        metrics={"pass_rate": rep.pass_rate, "arg_accuracy": rep.arg_accuracy,
                 "recovery": rep.recovery, "call_success": rep.call_success,
                 "n": rep.total},
        notes=["调用链：" + " | ".join(
            "%s→%s" % (r.question[:10], "→".join(r.tool_calls) or "-")
            for r in rep.results)],
        suggestions=sug, duration_ms=(time.perf_counter() - t0) * 1000)


# --------------------------------------------------------------------------
# 3. 知识：切片 / 检索 + RSI 自我优化
# --------------------------------------------------------------------------
def rsi_search(evaluate: Callable[[dict[str, Any]], float],
               space: Sequence[dict[str, Any]], *, rounds: int = 8,
               seed: int = 2027) -> dict[str, Any]:
    """离散空间的 RSI（递归自我优化）搜索：UCB1 老虎机 + 历史最优曲线。

    - evaluate(params) -> score（越大越好），由调用方定义真实目标。
    - 先每个配置试一次（保证覆盖），之后按 UCB1 选点，兼顾利用与探索。
    - 返回 best / best_score / history / curve（每轮的最优值，用于看「有没有在学」）。
    """
    arms = [dict(x) for x in space]
    if not arms:
        raise ValueError("rsi_search 需要至少一个候选配置")
    rng = random.Random(seed)
    stats = [{"n": 0, "sum": 0.0} for _ in arms]
    history: list[dict[str, Any]] = []
    curve: list[float] = []
    best_score = float("-inf")
    best: dict[str, Any] | None = None
    total = max(rounds, len(arms))

    for t in range(total):
        if t < len(arms):
            idx = t
        else:
            # UCB1：均值 + 探索项；未探索过的臂优先（均值视为无穷大）
            def ucb(i: int) -> float:
                s = stats[i]
                if s["n"] == 0:
                    return float("inf")
                mean = s["sum"] / s["n"]
                return mean + (2.0 * (t and __import__("math").log(t) or 1.0)
                               / s["n"]) ** 0.5
            idx = max(range(len(arms)), key=ucb)
        params = arms[idx]
        score = float(evaluate(params))
        stats[idx]["n"] += 1
        stats[idx]["sum"] += score
        if score > best_score:
            best_score, best = score, dict(params)
        curve.append(round(best_score, 4))
        history.append({"round": t + 1, "params": params,
                        "score": round(score, 4), "best": round(best_score, 4)})
        if t >= len(arms) and len(set(curve[-3:])) == 1 and t > len(arms) + 2:
            break  # 连续多轮无提升，提前收敛
    rng.random()  # 保留随机源以便将来引入 ε-greedy 变体（当前 UCB 确定性）
    return {"best": best or {}, "best_score": round(best_score, 4),
            "history": history, "curve": curve, "rounds": len(history),
            "arms": arms}


def retrieval_utility(corpus: Sequence[str], queries: Sequence[tuple[str, str]],
                      *, chunker: str, k: int, lam: float = 0.4) -> dict[str, Any]:
    """检索效用 = 命中率 − λ × 平均取用上下文（千字）。

    只比命中率会奖励「切得越大越好」——块够大，什么都能命中，但真实系统要为
    每千字上下文付 token 与延迟。把成本项显式扣掉，指标才和上线体验一致。
    命中口径用 gold 原文是否完整出现在召回块里（子串），避免 bigram 部分重叠虚高。
    """
    text = "\n".join(corpus)
    chunks = chunk(text, chunker)
    hits = 0
    cost = 0
    for q, gold in queries:
        top = retrieve(q, chunks, k=k)
        cost += sum(len(c.text) for c in top)
        if any(gold in c.text for c in top):
            hits += 1
    n = max(1, len(queries))
    recall = hits / n
    avg_chars = cost / n
    return {"recall": round(recall, 4), "avg_context_chars": round(avg_chars, 1),
            "chunks": len(chunks),
            "utility": round(recall - lam * (avg_chars / 1000.0), 4)}


def stage_knowledge(docs: Sequence[str] | None = None,
                    queries: Sequence[tuple[str, str]] | None = None,
                    *, rounds: int = 8) -> StageResult:
    """在语料上做「切片策略 × top_k」的 RSI 搜索，取「召回 − 上下文成本」最优配置。"""
    t0 = time.perf_counter()
    corpus = list(docs or KB_DOCS)
    qs = list(queries or KB_QUERIES)
    space = [{"chunker": c, "k": k}
             for c in ("fixed", "sentence", "recursive", "semantic", "parent_child")
             for k in (1, 2, 3)]
    cache: dict[tuple[str, int], dict[str, Any]] = {}

    def measure(chunker: str, k: int) -> dict[str, Any]:
        key = (chunker, k)
        if key not in cache:
            cache[key] = retrieval_utility(corpus, qs, chunker=chunker, k=k)
        return cache[key]

    def evaluate(p: dict[str, Any]) -> float:
        return float(measure(str(p["chunker"]), int(p["k"]))["utility"])

    res = rsi_search(evaluate, space, rounds=rounds)
    best = res["best"]
    base = measure("fixed", 2)
    gain = float(res["best_score"]) - float(base["utility"])
    sug = []
    if gain > 0.02:
        sug.append("把切片配置改为 %s + top_k=%d（效用 %+.1f%%）" % (
            best.get("chunker"), best.get("k"), gain * 100))
    else:
        sug.append("当前语料上切片策略差异不显著，扩大语料与查询集再评估")
    sug.append("把最优切片配置写回业务默认值，并纳入回归套件")
    return StageResult(
        name="knowledge", title="知识 · 切片检索", ok=bool(best),
        score=round(max(0.0, min(1.0, float(res["best_score"]))), 4),
        metrics={"best": {"chunker": best.get("chunker"), "k": best.get("k"),
                          "recall": measure(str(best.get("chunker", "fixed")),
                                            int(best.get("k", 1)))["recall"],
                          "utility": round(float(res["best_score"]), 4)},
                 "baseline": {"chunker": "fixed", "k": 2,
                              "recall": base["recall"],
                              "utility": round(float(base["utility"]), 4)},
                 "gain": round(gain, 4), "rounds": res["rounds"],
                 "arms_tried": len(cache)},
        notes=["学习曲线：" + " → ".join("%.2f" % x for x in res["curve"])],
        suggestions=sug, duration_ms=(time.perf_counter() - t0) * 1000)


# --------------------------------------------------------------------------
# 4. 压力：harness
# --------------------------------------------------------------------------
def stage_harness(agent: Agent, questions: Sequence[str], *,
                  qps: float = 20.0, duration: float = 2.0,
                  concurrency: int = 2,
                  expect: dict[str, Any] | None = None) -> StageResult:
    """目标 QPS 施压：看真实吞吐、延迟分位、错误率与断言通过率。"""
    t0 = time.perf_counter()
    rep = press(agent, list(questions) or ["你好"], qps=qps, duration=duration,
                concurrency=concurrency, expect=expect or {"no_error": True})
    passed = rep.pass_rate if rep.pass_rate is not None else 1.0 - rep.error_rate
    score = max(0.0, passed) * (1.0 if rep.p95_ms < 3000 else 0.7)
    sug = []
    if rep.error_rate > 0.01:
        sug.append("错误率 %.1f%% 超标：先看失败样本的 error 字段再定位" % (
            rep.error_rate * 100))
    if rep.p95_ms > 2000:
        sug.append("P95 延迟 %.0fms 偏高：加缓存或降低单请求工作量" % rep.p95_ms)
    if len(rep.latencies_ms) > 5 and rep.p95_ms > 3 * max(1.0, rep.p50_ms):
        sug.append("P95 是 P50 的 3 倍以上：存在长尾，查超时/重试与冷启动")
    return StageResult(
        name="harness", title="压力 · 负载测试", ok=rep.error_rate < 0.05,
        score=round(min(1.0, score), 4),
        metrics={"actual_qps": rep.actual_qps, "p50_ms": rep.p50_ms,
                 "p95_ms": rep.p95_ms, "max_ms": rep.max_ms,
                 "error_rate": rep.error_rate, "n": rep.total,
                 "target_qps": qps},
        notes=list(rep.notes), suggestions=sug,
        duration_ms=(time.perf_counter() - t0) * 1000)


# --------------------------------------------------------------------------
# 5. 自愈：故障注入 → 诊断 → 重试 → 复测
# --------------------------------------------------------------------------
def stage_healing(agent: Agent, questions: Sequence[str], *,
                  fault_rate: float = 0.3, qps: float = 15.0,
                  duration: float = 1.5) -> StageResult:
    """三拍：注入故障看降级 → 诊断根因 → 加「重试」自愈 → 复测恢复率。

    这是「healing」最朴素但真实的一环：不假设有魔法，只验证
    「知道错在哪 + 加一层重试能把错误率压回去」。
    """
    t0 = time.perf_counter()
    qs = list(questions) or ["你好"]
    broken = press(agent, qs, qps=qps, duration=duration, fault_rate=fault_rate,
                   fault_seed=7, expect={"no_error": True})
    d = diagnose()  # 读当前 trace（press 已写入 span）
    healed = _with_retry(agent, tries=2)
    fixed = press(healed, qs, qps=qps, duration=duration, expect={"no_error": True})
    recovery = (broken.error_rate - fixed.error_rate) / broken.error_rate \
        if broken.error_rate > 0 else 1.0
    recovery = max(0.0, min(1.0, recovery))
    score = 0.5 * recovery + 0.5 * (1.0 - fixed.error_rate)
    sug = []
    if recovery < 0.5:
        sug.append("单靠重试压不住：需从后端超时/限流/回退策略入手")
    sug.append("把「%s」类根因（%s）加入排错知识库，做成自动巡检项" % (
        getattr(d, "category", "?"), getattr(d, "root_cause", "")[:40]))
    return StageResult(
        name="healing", title="自愈 · 故障与恢复", ok=recovery >= 0.5,
        score=round(score, 4),
        metrics={"injected_error_rate": broken.error_rate,
                 "recovered_error_rate": fixed.error_rate,
                 "recovery_rate": round(recovery, 4),
                 "root_cause": getattr(d, "root_cause", "")[:60],
                 "category": getattr(d, "category", ""),
                 "source": getattr(d, "source", "")},
        notes=["诊断置信度 %.2f" % float(getattr(d, "confidence", 0.0) or 0.0),
               "注入故障 %d 次 / 请求 %d 次" % (
                   (broken.fault_stats or {}).get("injected", 0), broken.total)],
        suggestions=sug, duration_ms=(time.perf_counter() - t0) * 1000)


def _with_retry(agent: Agent, *, tries: int = 2) -> Agent:
    """给智能体套一层「失败重试」自愈：只在 Answer.error 或异常时重试。"""
    def backend(question: str, turns: list[str] | None = None, **kw: Any) -> Answer:
        last: Answer | None = None
        for _ in range(max(1, tries)):
            try:
                ans = agent(question, turns=turns or [question])
            except Exception as exc:  # noqa: BLE001  重试要吞掉单次异常
                last = Answer(text="", decision="ERROR",
                              error="%s: %s" % (type(exc).__name__, exc))
                continue
            if not ans.error:
                return ans
            last = ans
        return last or Answer(text="", decision="ERROR", error="retry exhausted")

    return Agent(backend, name="%s+retry" % agent.name,
                 version=getattr(agent, "version", "1.0"), thread_safe=True)


# --------------------------------------------------------------------------
# 6. 汇总
# --------------------------------------------------------------------------
def _verdict(score: float) -> str:
    if score >= 0.9:
        return "可上线（各项均衡，建议灰度）"
    if score >= 0.75:
        return "基本可用（有短板，先补齐再放量）"
    if score >= 0.6:
        return "需整改（短板明显，不建议对外）"
    return "不可用（先修阻断项）"


def run_pipeline(agent: Agent | None = None, *,
                 qps: float = 20.0, duration: float = 2.0,
                 concurrency: int = 2,
                 questions: Sequence[str] | None = None,
                 rounds: int = 8,
                 stages: Sequence[str] | None = None,
                 out_dir: str | Path | None = None,
                 expect: dict[str, Any] | None = None,
                 cap_score: bool = False) -> PipelineReport:
    """跑完六段链路，返回汇总报告（可选落盘 JSON + Markdown）。

    - agent: 被测对象；None 时用 demo_tool_agent()（自带工具，便于端到端自检）。
    - stages: 只跑指定环节（如 ["harness","healing"]），默认全跑。
    - rounds: RSI 搜索轮数。
    - expect: 压测段用的断言；不给就是 `{"no_error": true}`（只判"没报错"，相当于阶梯 L1）。
      「总分 0.8」在这种口径下也只能说明服务活着，说明不了答得对。
    - cap_score: 把总分按断言强度封顶（weak 72 / medium 88 / none 55），与排行榜同一口径。
      默认关闭：一开就会让历史分数不可比，属于口径变更，应由调用方显式选择。
    """
    target = agent or demo_tool_agent()
    qs = list(questions or [q for q, _ in TOOL_QUESTIONS] + ["你是谁", "3 月销售额是多少"])
    want = set(stages) if stages else {"brain", "hands", "knowledge",
                                       "harness", "healing", "rsi"}
    eff_expect = dict(expect) if expect else {"no_error": True}
    rep = PipelineReport(agent=getattr(target, "name", "agent"),
                         started_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                         meta={"qps": qps, "duration": duration,
                               "concurrency": concurrency, "rounds": rounds,
                               "expect": eff_expect})
    t0 = time.perf_counter()

    if "brain" in want:
        rep.stages.append(stage_brain())
    if "hands" in want:
        rep.stages.append(stage_hands())
    if "knowledge" in want:
        rep.stages.append(stage_knowledge(rounds=rounds))
    if "harness" in want:
        rep.stages.append(stage_harness(target, qs, qps=qps, duration=duration,
                                        concurrency=concurrency, expect=eff_expect))
    if "healing" in want:
        rep.stages.append(stage_healing(target, qs, qps=qps,
                                        duration=max(1.0, duration / 2)))
    if "rsi" in want:
        rep.stages.append(_stage_rsi(rep, target, qs, qps=qps,
                                     duration=max(1.0, duration / 2)))

    rep.duration_s = round(time.perf_counter() - t0, 3)
    weight = {s.name: STAGE_WEIGHTS.get(s.name, 0.1) for s in rep.stages}
    norm = sum(weight.values()) or 1.0
    raw = round(sum(s.score * weight[s.name] for s in rep.stages) / norm, 4)
    if cap_score:
        from .assertions import classify

        cap = classify(eff_expect).cap / 100.0
        rep.meta["score_cap"] = round(cap * 100, 1)
        if raw > cap:
            rep.meta["raw_overall_score"] = raw
            raw = round(cap, 4)
    rep.overall_score = raw
    rep.verdict = _verdict(rep.overall_score)
    if out_dir is not None:
        rep.save(out_dir)
    return rep


def _stage_rsi(rep: PipelineReport, agent: Agent, questions: Sequence[str],
               *, qps: float, duration: float) -> StageResult:
    """闭环一段：拿 harness/healing 的实测结论，调参后复测，量化「有没有变好」。

    可调参数来自真实存在的旋钮：并发度（对线程安全后端）与重试次数。
    score = 断言通过率 × (1 - 错误率)，与排行榜口径一致。
    """
    t0 = time.perf_counter()
    base = rep.stage("harness")
    base_score = float(base.score) if base else 0.0
    space = [{"concurrency": c, "retry": r} for c in (1, 2, 4) for r in (1, 2)]

    def evaluate(p: dict[str, Any]) -> float:
        target = _with_retry(agent, tries=int(p["retry"]))
        r = press(target, list(questions), qps=qps, duration=duration,
                  concurrency=int(p["concurrency"]), expect={"no_error": True})
        pr = r.pass_rate if r.pass_rate is not None else 1.0 - r.error_rate
        return pr * (1.0 - r.error_rate)

    res = rsi_search(evaluate, space, rounds=6)
    gain = float(res["best_score"]) - base_score
    notes = ["学习曲线：" + " → ".join("%.2f" % x for x in res["curve"])]
    if base_score >= 0.999:
        notes.append("基线已满分，本轮无可优化空间（真实服务通常有长尾可压）")
    return StageResult(
        name="rsi", title="自我优化 · RSI 闭环", ok=gain >= 0,
        score=round(max(0.0, min(1.0, float(res["best_score"]))), 4),
        metrics={"baseline": round(base_score, 4),
                 "best": round(float(res["best_score"]), 4),
                 "gain": round(gain, 4), "rounds": res["rounds"],
                 "params": res["best"]},
        notes=notes,
        suggestions=["把最优参数固化进部署配置，并纳入下一轮回归"],
        duration_ms=(time.perf_counter() - t0) * 1000)
