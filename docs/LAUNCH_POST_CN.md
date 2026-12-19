# A-Lang 0.19.10 发布传播文案（可直接改写发布）

> 用途：掘金 / 知乎 / V2EX / 小红书 / B站专栏 / Reddit r/LocalLLaMA / Hacker News。
> 原则：只讲可复现的事实与命令，不夸大，不拉踩；所有数据都能在仓库与在线页面核对。

## 1. 中文主文（掘金 / 知乎，约 1800 字）

### 标题候选

- 智能体评测不该只给分数：我把「改什么、省多少」做成了一个 Python 内嵌 DSL
- 评测完然后呢？A-Lang 0.19.10：把评测结果变成可执行的优化建议
- 0 依赖、离线可跑：一套 Python DSL 做智能体评测、压测、架构评审与可观测性体检

### 正文

做智能体项目时，最容易陷入一个循环：
改提示词、换模型、加一个专家 Agent，然后凭感觉说「好像好多了」。

真要回答「好了多少、有没有退步、下一步改什么」，往往会发现缺的不是一个指标库，
而是一条从**评测 → 诊断 → 建议 → 回归门禁**的完整链路。

这就是我开源 **A-Lang（`alang-dsl`）** 的原因：一个 Python 内嵌 DSL（不需要编译器、不学新语法），
核心零第三方依赖，离线就能跑。0.19.10 已在 GitHub Release 发布（附 wheel + sdist；PyPI 暂缓同步，当前仍是 0.19.9）。

#### 30 秒先看它能做什么

```bash
# 0.19.10 请从 GitHub Release 安装：
pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl

# 1) trace 可观测性体检：慢在哪、错在哪、钱花在哪，然后给 P0/P1/P2 建议
alang observe --demo

# 2) 架构与产品评审：13 个业务领域 × 9 种架构模式 × 9 个评测维度
alang review --preset fin_multiagent --md review.md

# 3) 知识库调参：切片策略 × 块大小 × 重叠 × 向量维度
alang tune --k 3 --md tune.md --json tune.json

# 4) 一条命令跑完整流水线（评测 + 压测 + 诊断）
alang pipeline --agent mock --qps 20 --duration 2 --out reports/pipeline
```

每条命令都会输出 Markdown + JSON，报告结构统一：**先结论、再证据、再建议**。

#### 0.19.10 解决的几个具体问题

1. **分数高不等于答得对**：新增断言阶梯 `verify`（L0–L5）与 `pipeline --require-level` 门禁。
   只判 `no_error` 的压测属于 L1，`--cap-score` 会把总分封顶在 72，避免一个高分的空壳评测骗过 CI。
2. **评测之后要给建议**：`alang tune` 会扫切片与向量维度，在召回/MRR 容差内推荐更省 token、更低延迟的配置；
   `alang review` 会指出架构是「匹配 / 过度设计 / 架构偏轻 / 可选更优」，并给出迁移路径——
   例如一个只做确定性规则核验的财报 Agent，上 4 专家多智能体可能是过度设计，收回单入口工作流能省 50%–80% 调用。
3. **真实踩坑做成可复用知识**：`alang lessons` 收录 11 类真实项目问题（多智能体职责漂移、确定性规则过载、
   无来源数字、意图标签空间错配、人工闸门缺失等），`review` 会按症状自动匹配。
4. **可观测性体检**：`alang observe` 直接读 trace JSONL（兼容 OTel 风格），给出延迟分位、失败聚类、
   根因候选、父子关系判定的循环告警、token/成本归因、7 维成熟度评分与 SLO 检查；
   `alang press` 现在会把线程池里的每次请求挂到批次根 span 下，层级和关键路径都能看见。
5. **诚实边界**：没有成本数据就说缺这一层，不编数字；断言太弱就拒绝给「质量」结论，不拿漂亮分数糊弄。

#### 为什么是 DSL + 自然语言

`load()` 一个 Agent 之后，可以像普通 Python 值一样 `for`、`press`、`eval`；
同一套动作也可以从自然语言入口触发（例如「帮我做知识库调优并给出优化建议」）。
你可以接公开大模型 API、本地部署模型或自己的微调模型，核心评测与压测不依赖任何外部服务。

#### 在线看结果

- 在线评测首页：https://tian77-jq.github.io/A-Lang/
- 仓库：https://github.com/tian77-jq/A-Lang
- PyPI：https://pypi.org/project/alang-dsl/0.19.10/

如果它对你有一点点用，欢迎 Star / 提 Issue 说一个你真实遇到的评测难题；
也欢迎把你在项目里踩过的 Agent 坑告诉我，下一版继续沉淀进 `lessons`。

## 2. V2EX / 短帖版（约 300 字）

做了一个开源项目 A-Lang：Python 内嵌 DSL，做智能体评测 + 压测 + 诊断 + 架构评审 + 知识库调参 + 可观测性体检，核心零依赖、离线可跑，刚发 0.19.10。

不是又一个打分库，重点在「评测完给建议」：
- `alang review` 判断架构是否过度设计/偏轻，给迁移路径
- `alang tune` 扫切片 × 向量维度，推荐省 token/延迟的配置
- `alang observe` 读 trace 给瓶颈、失败聚类、成本归因和 P0/P1/P2 建议
- `alang verify` 断言阶梯 L0–L5，太弱的断言直接拒绝宣称「质量」

在线首页：https://tian77-jq.github.io/A-Lang/
GitHub：https://github.com/tian77-jq/A-Lang
欢迎拍砖，尤其是评测口径和真实踩坑。

## 3. Reddit / Hacker News 英文帖

**Show HN: A-Lang – a Python DSL for agent evaluation, stress testing, and review**

I built A-Lang (`pip install alang-dsl`) because most eval tools stop at a score. It's a zero-dependency
Python-embedded DSL that chains evaluation, chaos/stress testing, diagnosis, observability checkup,
architecture review and retrieval tuning.

What v0.19.10 adds:
- `alang verify`: L0–L5 assertion ladder + CI gate; weak assertions cap the score instead of claiming quality.
- `alang review`: 13 domains × 9 architecture patterns × 9 evaluation axes; flags over-engineering vs under-specified designs and gives a migration plan.
- `alang tune`: sweeps chunking strategies, chunk sizes, overlap and vector dimensions; recommends the cheapest config within recall tolerance.
- `alang observe`: ingests trace JSONL (OTel-ish supported), reports latency percentiles, failure clusters, root-cause candidates, parent-aware loop detection, token/cost attribution, 7-dim observability score, SLO checks and P0/P1/P2 fixes.
- `alang lessons`: 11 real-world failure patterns (multi-agent role drift, rule overload, unsourced numbers, etc.) matched during review.

Zero third-party dependencies, offline demos, Markdown + JSON everywhere. Python 3.10+.

Home: https://tian77-jq.github.io/A-Lang/
GitHub: https://github.com/tian77-jq/A-Lang
Happy to hear where the evaluation models or heuristics are wrong.