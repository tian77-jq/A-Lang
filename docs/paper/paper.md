# 智能体评测的下一层：从一个「打分器」到一套「修改器」

## A-Lang（alang-dsl）0.19.10 的设计思想、架构与工程实践

### Beyond a Scorer: A-Lang, a Zero-Dependency Python DSL for Actionable LLM-Agent Evaluation

**预印本 / 技术报告** · A-Lang-TR-2026-01（Rev. 2） · 版本 0.19.10 基线 + 组织级评审扩展 · 2026-12-20

**作者：** 田德盛（Desheng Tian），A-Lang 开源项目  
**代码仓库：** <https://github.com/tian77-jq/A-Lang>  
**在线首页：** <https://tian77-jq.github.io/A-Lang/>  
**预印本主页：** <https://tian77-jq.github.io/A-Lang/paper/>  
**Zenodo DOI：** <https://doi.org/10.5281/zenodo.25436066>

> 说明：本稿是开源项目 A-Lang 的技术报告与预印本，尚未经过同行评审。文中数字均对应公开仓库中的 A-Lang 0.19.10 实现与可复现实验；Rev. 2 在 2026-12-20 增补了第 7 节「从单体能力到组织级智能」，把近期四项多智能体实证研究转化为组织级评测清单，并同步进入 `alang review` 与 `alang lessons`（main 分支）。

## 摘要

现有智能体评测工具大多停留在「给出分数」，但分数既可能被弱断言透支，也无法直接转化为工程改动。本文介绍 A-Lang（`alang-dsl`）0.19.10 的设计思想与实现：用零第三方依赖的 Python 内嵌 DSL 统一评测、压测、诊断、知识库调参、架构评审和可观测性体检，把评测的交付物从分数变成可执行的优化建议；并通过 L0–L5 断言阶梯、Agent Zoo 判据校验、trace 可观测性以及业务/产品评审，说明如何让评测结论可解释、可复算、可落地。Rev. 2 进一步把视角从单体 Agent 扩展到多智能体组织：结合 ORGWorld、Cooperation Bench、TeamBench 与「多智能体稀释专家」等实证结果，提出角色边界、信息流（问/等/告知）、团队净增益与确定性治理四类组织级检查，并直接接入架构评审与踩坑库。

**关键词：** 智能体评测；Python 内嵌 DSL；断言阶梯；可观测性；知识库调参；架构评审；组织级评测

## Abstract

Most LLM-agent evaluation tools stop at producing a score. Such scores can be inflated by weak assertions and rarely translate into engineering actions. This report presents A-Lang (`alang-dsl` 0.19.10), a zero-dependency Python-embedded domain-specific language that unifies evaluation, stress testing, trace-based diagnosis, retrieval tuning, architecture review, and observability checks. A-Lang turns evaluation outputs from a scalar into prioritized, executable engineering advice. We describe its three-layer architecture, the L0-L5 assertion ladder, the Agent Zoo that audits the discriminating power of assertions, and lessons from reproducible experiments. In Revision 2 we extend the scope from single agents to multi-agent organizations, turning recent empirical findings (ORGWorld, Cooperation Bench, TeamBench, and evidence on expertise dilution) into four actionable organization-level checks: role boundaries enforced below the prompt, information flow (ask / wait / tell), team net gain over a solo baseline, and deterministic governance before LLM verification. We also state the limitations of the current implementation and release artifacts.

**Keywords:** agent evaluation; Python-embedded DSL; assertion ladder; observability; retrieval tuning; architecture review; organizational evaluation

---

做智能体项目的人，大多经历过这样的循环：改一版提示词，换一个模型，新增一个专家 Agent，再凭感觉说一句「好像更好了」。如果追问「好了多少、有没有退步、下一步应该改什么」，往往就会卡住。不是因为没有指标库，而是因为评测结果和工程决策之间还缺一层转换：一个分数并不能自动变成一条可执行的修改建议，更无法说明这条建议能省下多少 token、多少延迟，或者会不会让产品更难用。

A-Lang（发布名 `alang-dsl`）想解决的正是这个问题。它没有把智能体评测做成又一套看板，而是把「评测、压测、诊断、架构评审、知识库调参、可观测性体检」写成同一门 Python 内嵌 DSL，让评测的终点从分数变成一份可以落地的修改方案。0.19.10 的核心增量也围绕这一点展开：断言阶梯、架构与产品评审、知识库调参、真实踩坑库和可观测性体检，最终都指向同一个输出格式——先给人话结论，再给证据，最后给 P0/P1/P2 建议。

---

## 1. 评测停在分数之后，真正的问题才开始

智能体评测最常见的第一种失真，是**断言太弱，分数却很高**。如果一套评测只检查「有没有返回」「`decision` 是不是 `ANSWER`」「引用列表是不是非空」，那么一个只会复述问题的复读机、一个把引用编号贴错的回答、一个用旧知识库数字作答的样本，甚至一个把工具参数填错的 Agent，都可能拿到满分。榜单上看起来 0.95 的分数，可能只证明「程序没崩」，并不能证明「答得对」。

第二种失真更隐蔽：**分数变化了，但团队不知道该改哪里**。分数从 0.82 掉到 0.76，可能是检索召回不足，可能是向量维度选择不合适，可能是工具参数约束太松，也可能是多智能体之间的职责边界不清。没有 trace、没有逐题断言、没有架构层面的分析，这个 0.76 只是一个结果，不是一条诊断。

所以 A-Lang 的基本判断是：**评测本身不是终点，评测是一个产生修改建议的诊断过程**。它至少要回答四个问题：

1. 这个分数是在什么断言强度下得到的，能支持多强的结论？
2. 如果分数不好，问题发生在哪里？是检索、工具调用、推理、引用，还是架构本身？
3. 如果要做修改，改什么？收益是什么？成本是什么？
4. 修改之后，如何用门禁防止回退？

这四问决定了后面的架构：评测、可观测性、知识库调参、架构评审和产品评审，不是五个彼此孤立的功能，而是同一条诊断链上的不同环节。

---

## 2. 为什么是 Python 内嵌 DSL，而不是新语言或画布

A-Lang 的第一层选择，是把智能体当成 Python 里的一个普通值。

```python
from alang import load, press

agent = load("mock")  # 也可以是 callable、MCP 服务、HTTP 适配器或真实模型
answer = agent("这份财报的营收口径是什么？")
print(answer)
```

`load()` 把不同后端统一成同一个 `Agent` 抽象；提问返回统一的 `Answer`；压测、套件、trace、诊断和报告都围绕这两个对象展开。A-Lang 不发明编译器，也不要求用户学习一门新语法。`.alang.py` 就是合法 Python，用户可以自然地使用 `for`、函数、pytest、CI 和版本管理。

这个选择背后有三个考虑。

第一，**通用语言的基础设施成本太高，且没有生态就难以生存**。编译器、类型系统、包管理、编辑器插件、调试器和社区生态，任何一项都不是一个评测工具应该重新发明的。SQLAlchemy、pytest、LangGraph 都证明了「寄生在宿主语言上的领域 DSL」是更现实的路径。

第二，**评测需要确定性，而自然语言不是确定性的**。评测的执行、断言、统计、超时和回归必须可复现；如果整条链路都交给模型自由发挥，结果无法比较。A-Lang 把确定性的执行层留在 Python 里，把判断层留给模型：规则负责计算和约束，模型负责理解和判断，二者不互相替代。

第三，**自然语言入口和 Python 入口应该汇入同一个内核**。今天的开发者习惯用自然语言描述目标，例如「帮我做一次知识库调参并给出优化建议」；A-Lang 允许自然语言入口把这句话翻译成结构化的动作，再交给同一套 `tune`、`review`、`verify` 执行。入口可以不同，但证据链和建议必须一致。底层接公开大模型 API、本地部署模型或自己的微调模型都可以，评测内核本身不依赖任何外部服务。

这也是「语言」二字的含义：它不是让用户写更多胶水代码，而是把评测领域里反复出现的动作——提问、断言、压测、故障注入、追溯、调参、评审——变成一套稳定、可组合、可审计的词汇。

---

## 3. 架构：三层解耦与一条主链

A-Lang 的整体结构可以概括为「语言本体独立、能力模块分层、平台后端可替换」。

```text
自然语言入口 ──┐
               ├──► 统一执行层（python -m alang / DSL）
Python DSL ────┘          │
                           ├─ Agent / Answer（mock、callable、MCP、HTTP、模型 API）
                           ├─ Suite / Assertion / Verify（L0–L5 断言阶梯）
                           ├─ Press / Faults（压测、限速、故障注入）
                           ├─ Trace / Observe（结构化 span、延迟、错误、成本）
                           ├─ Tune / Review / Lessons（知识库、架构、业务、产品）
                           └─ Report（Markdown + JSON）
                                    │
                                    ▼
                          结论 → 证据 → P0/P1/P2 建议
```

第一层是**语言本体**，包括 `Agent`、`Answer`、`press`、`suite`、`tracer`、`virtual_env` 等基础抽象。它只依赖 Python 标准库，可单独拷贝运行。A-Lang 不强制用户接入某个平台，也不把评测锁进某个画布或云服务。

第二层是**评测与诊断能力**。这一层包含套件与断言注册表、L0–L5 断言阶梯、知识库调参、架构与产品评审、真实踩坑库、trace 可观测性体检，以及用于校验评测判据的 Agent Zoo。每个模块都能独立调用，也可以被 `pipeline` 串成一条流水线。

第三层是**后端和报告层**。后端可以是 mock、任意可调用对象、MCP 服务、HTTP 适配器、评测中心，或者任意 OpenAI 兼容模型端点；报告层统一输出 Markdown 与 JSON。A-Lang 不把 SDK 和平台绑死，平台可以是后端之一，而不是语言本身。

一条完整的主链大致如下：

```text
输入任务与数据
  → 运行套件 / 压测 / 故障注入
  → 收集 trace 与逐题断言结果
  → observe 定位慢、错、贵
  → verify 判断断言强度是否足够
  → tune 扫知识库切片与向量维度
  → review 判断架构是否过度设计或偏轻
  → 输出结论、证据、成本估计与 P0/P1/P2 修改建议
  → 进入 CI 门禁，防回退
```

这条链的输出格式刻意统一：**第一段先给人话结论，第二层给专业证据和分项表，最后一层才放机器可读的明细**。评测报告不应该是一堆日志的堆叠；它应该让非专业读者先看懂「要不要改」，再让专业读者按页码和断言逐项核对，最后让 CI 直接读取退出码和 JSON。这种渐进披露不是排版偏好，而是评测产品能否被真正使用的前提。

---

## 4. 评测的口径本身要被评测：断言阶梯与 Agent Zoo

A-Lang 0.19.10 最值得单独讲的设计，是它没有只增加断言数量，而是给断言本身分了级。

### 4.1 六级断言阶梯

| 级别 | 名称 | 判什么 | 能看见 | 看不见 |
|---|---|---|---|---|
| L0 | Liveness | 有没有返回 | 崩溃、空响应 | 所有内容错误 |
| L1 | Decision | `decision` / `no_error` | 该拒答却答了 | 答错、编引用 |
| L2 | Attribution | 引用 id 是否存在 | 凭空伪造的引用 | 引对文书但张冠李戴 |
| L3 | Content | 正文是否包含金标事实 | 数字错、答非所问 | 事实对但出处错 |
| L4 | Provenance | 引用是否指向具体文档 | 引错文档、断章取义 | 引用过期、代码跑不通 |
| L5 | Verification | 独立复核、重算或执行 | 过期数字、坏代码 | 需要外部世界的判断 |

这张表最重要的用法不是「L5 比 L1 高级」，而是**先确定结论需要哪一级，再检查断言够不够那一级**。只宣称「系统没崩」，L1 就够；要宣称「答案准确」，至少要到 L4 或 L5；不能拿 L1 的分数去和 L5 的分数直接比较。

`alang verify` 会把这件事做成可复跑的审计：用一组已知缺陷的变异体去测每一级的分辨力，输出 MS（变异得分）、Det（逐题检出率）、RV（排序能力）和校准后的分数。`pipeline --require-level L4` 则把断言强度变成 CI 门禁：断言只到 L1、却要求 L4，退出码直接为 1，报告照常生成。`--cap-score` 还会按断言强度封顶，例如只有弱断言时，即使原始分为 100，也会被压到 72 分，避免「高分空壳评测」骗过门禁。

跨模型横评还能看到另一个现象：同一批模型，L1 排名和 L5 排名可能完全不同。曾在 6 个 Qwen 模型上跑过 38 题 × 3 次 × 6 模型 = 684 次调用，6 个模型从 L1 到 L5 全部出现正掉落，分差在 37.72 到 49.12 分之间；L1 排名第一的模型到 L5 掉到第三，L1 并列第 4.5 名的模型到 L5 升到第一。这些数字不能脱离题库和采样条件当作普遍真理，但它说明一个工程事实：**如果你只报一个总分，你甚至不知道排名代表什么**。

### 4.2 用 Agent Zoo 校验判据的分辨力

为了证明「换断言会换冠军」不是口头争论，A-Lang 附带了一个 Agent Zoo：三十个行为可以一句话说清的确定性智能体，各自只放大一种缺陷——编造型、假引用、复读机、空答、必崩、慢但正确、工具零调用、工具参数错误、过度调用、过度自信、欠自信、过期数字、关键词堆砌、引用张冠李戴等。然后用同一批题、九套不同强度的判据去跑它们。

一个典型结果是：只检查「有引用」的口径下，`near_miss_cite`（引用真实文档，但正文答的是另一件事）可以拿到 100%；只检查工具调用次数的口径下，`tool_fake_trace`（伪造轨迹、参数错误）也能拿到 100%。这些不是模型能力问题，而是判据看不见这类错误。

0.19.10 新增的 `citation_supports` 试图补上「引用指到文档」与「引用支持答案」之间的鸿沟：它要求正文里的数字在被引文档中出现，并要求正文与被引文档的最长连续匹配达到一定比例。实测中，三个诚实样本仍然保持 100%，而引用错配样本从 100% 降到 0%，关键词堆砌降到 17%，过期数字样本降到 8%。同时它明确写出边界：它不判断时效，不判断答非所问，需要评测方显式提供语料，短句天然宽松。**一个判据的价值，不只在于它能抓住什么，也在于它诚实说出自己抓不住什么。**

---

## 5. 把「细」做到能指导改动：知识库调参与可观测性

智能体评测的颗粒度，最终要落到工程参数上。A-Lang 在 0.19.10 里把两个最容易「看起来有指标、实际上没法改」的环节做细了。

### 5.1 知识库调参：切片、重叠与向量维度

`alang tune` 会扫描切片策略、块大小、重叠长度和向量维度。内置策略包括 fixed、recursive、sentence、parent_child、ontology；默认块大小为 128、256、512，默认向量维度覆盖 32 到 512。每轮输出块数、句尾完整性、recall@k、precision、MRR、平均上下文成本和耗时。

它不只是网格搜索，还会给出 P0/P1/P2 建议：

- 召回低：先检查切片是否切断语义单元，或增大 k / 调整块大小；
- 维持平：可能是块太碎、重叠过多，或检索器没有区分度；
- overlap 没有收益：直接降 overlap，省 token；
- fixed 句尾差：优先换 recursive 或 sentence；
- 召回饱和：在容差内选择维度更低、内存更省、延迟更低的配置。

向量维度尤其容易被忽略。向量越多，索引内存近似按 `向量数 × 维度 × 4 字节` 增长，检索延迟也随之变化；如果 256 维与 512 维的召回差距落在容差内，就没有必要为最后一点边际收益支付双倍内存和更高的响应时间。这个判断最终会反映到用户体验上：用户感知到的不是「向量维度 512」，而是「为什么这个问答要多等半秒、为什么成本更高」。

因此 `recommend_dim()` 和 `recommend_chunking()` 的原则是：**在召回和 MRR 容差之内，选择最省的配置**。评测建议必须包含成本约束，否则所谓的「最优」只是不计代价的堆资源。

### 5.2 可观测性：慢在哪、错在哪、钱花在哪

`alang observe` 读取 `alang.trace` 的 JSONL（兼容 OpenTelemetry 风格字段，也接受 JSON 数组和内存列表），做四件事：

1. 慢在哪：span 的 P50/P90/P95/P99、trace 端到端延迟、吞吐、最慢 span、自身耗时归因和每条 trace 的关键路径；
2. 错在哪：按 span 名和错误签名聚类失败、给出根因候选、用父子关系判断重复调用和递归循环；并列的 root span 不会被误报成循环；
3. 钱花在哪：token 和成本按模型、按环节归因，缺少数据时直接说明缺少；
4. 成熟度：从关联、完整、错误可见、延迟、成本、失败归因和容量披露七个维度评分，给出 healthy/degraded/failing/empty 判定与 SLO 检查，并输出 P0/P1/P2 建议。

这里有一个很小的工程细节，足以说明可观测性为什么要做到链路层：`alang press` 使用线程池并发压测时，每个 worker 的 `agent.ask` span 原来和 press 根 span 不是一条 trace，导致整批请求在 `observe` 里被看成互不相关的散点。0.19.10 增加了 `TraceRecorder.bind(trace_id, parent_id)`，让 worker 继承批次的 trace 上下文；于是批处理的关键路径、并发耗时的归因和慢请求定位才真正连得起来。

如果 trace 不连成链，后面的所有诊断都只能靠猜。

---

## 6. 架构评审与业务知识：不是所有 Agent 都需要多智能体

很多团队在做智能体时有一种默认冲动：任务复杂就上多智能体，效果不好就再加一个专家、加一轮辩论。结果常常是调用次数翻倍、延迟上升、职责边界变模糊，遇到一个规则明确的业务，反而比单入口工作流更容易出错。

A-Lang 的 `alang review` 把这个问题做成了可解释的架构评审。它内置 13 个业务领域（12 个垂直领域 + 通用兜底） × 9 种架构模式 × 9 个评测维度；输入一份任务画像，包含复杂度、确定性需求、知识密度、工具依赖、多轮程度、独立视角需求、风险合规和成本压力八个轴，输出：

- 当前架构与任务的匹配判断：匹配、过度设计、架构偏轻、可选更优；
- 推荐架构及其与当前架构的迁移路径；
- 技术、业务、产品和评测四个层面的 P0/P1/P2 建议；
- 产品就绪度扣分项与下一步评测命令清单。

举一个真实的对比：财报核验这类任务，很多步骤是确定性计算、口径复算和引用核对。如果主要工作是「取数、核对、标注来源」，那么把它写成单入口工作流，把规则和计算留在代码里，只在需要解释和判断的节点调用模型，往往比四个专家 Agent 互相协商更准确、更便宜、更可审计；在多专家结构下，额外调用量可能是单入口工作流的两到五倍，而在典型流程里把确定性步骤收回代码，能省下 50% 到 80% 的模型调用。反过来，产业研究、尽调、复杂方案评审这类需要独立视角和交叉复核的任务，多智能体才有明确收益。

这也是「智能体评测」必须包含业务和产品视角的原因。技术层面的分数只能说明系统在当前任务上表现如何，不能回答「这个架构值不值得」「产品能不能让用户信任」「哪些承诺超出了证据」。所以 A-Lang 把从真实项目中沉淀的 15 条踩坑案例做成了 `alang lessons`：多智能体职责漂移、确定性规则过载、无来源数字、意图标签空间错配、多智能体超时、人工闸门缺失、渐进披露不足、文档口径漂移、自评口径夸大、先多专家后单入口、评测集与诚实拒答，以及 Rev. 2 新增的四条组织级案例——角色边界未落到权限层、协作三漏（不问/不等/不告知）、团队稀释专家意见、LLM 验证者误通过。`review` 会按症状词、领域和架构自动匹配相关案例。

其中一条经验尤其重要：**规则、模型、工具应该有明确分工**。安全边界、计算和校验适合确定性代码；开放判断适合模型；结果核验和呈现又要回到可追溯的证据。规则太多会压死模型本来应该承担的判断，模型太自由又会污染本来可以算准的数字。好的 Agent 架构不是「全模型化」，也不是「全规则化」，而是把每一层放在它擅长的位置上。

---

## 7. 从单体能力到组织级智能：评测对象是「组织」而不只是「Agent」

第 6 节回答的是「该不该上多智能体」；但只要组织真的被搭起来，评测对象就变了：一个单 Agent 很能打，不代表由多个 Agent 组成的团队、流水线或模拟公司能把一件完整工作做完。近期一篇中文产业观察文章（银翼AI评测室，2026-12-20）把这一变化概括为「从单体能力走向组织级智能」[5]。为了避免二手转述失真，我们回到它引用的四篇原始论文，核验了实验设置与关键数字，再把其中能落成工程检查的部分接入 A-Lang。

### 7.1 四项实证给出的共同结论

| 研究 | 实验设置（摘要） | 关键发现 | 对评测的直接含义 |
|---|---|---|---|
| **ORGWorld** [1] | 56 家模拟公司、9 小时工作日、9 个业务系统、公司手册、15 位模拟同事、18 个前沿模型 | 最高模型仅解决 69.6% 的工作日，第二名 55.4%，13 个模型低于 20% | 单点问答/检查通过 ≠ 能维持一整天的工作状态；要测动态状态、时间约束与禁止行为 |
| **Cooperation Bench** [2] | 75 个任务（25 公开 + 50 私有）、物业模拟公司、11 类服务、287 个工具、22 个模型 | 最好模型仅 38.7%；失败主要归为 **Not Ask / Not Wait / Not Tell**，69/75 个任务里「不问」最常见 | 工具调用成功 ≠ 协作成功；要测缺信息是否主动问、审批未到是否等待、变化是否通知 |
| **TeamBench** [3] | 851 个任务模板 / 931 个实例，Planner、Executor、Verifier 角色隔离 | 仅靠提示词约束时，Verifier 试图改 Executor 代码的情况是沙箱隔离的 3.6 倍；Verifier 通过了 49% 未过确定性评分器的提交；去掉 Verifier 反而提升平均 partial score | 角色边界要落到权限/沙箱层；LLM 验证者不能替代确定性门禁 |
| **Multi-Agent Teams Hold Experts Back** [4] | ICML 2026，自组织 LLM 团队 vs 最佳单体专家，多个 ML 基准 | 团队常低于最佳专家，最高损失 41.1%；整合式折中与平均意见会稀释专家判断 | 「团队一定优于单体」是未经验证的假设；必须测 team − solo 净增益与专家权重 |

这四项研究来自不同任务环境，数字不能当作普适定律，但它们指向同一个工程结论：**组织级可靠性不是把多个 Agent 放在同一个对话里就会自动涌现的，它取决于角色边界、信息流、治理与可验证的组织产出。**

### 7.2 六维组织级评测框架

我们把上述证据整理成六个可检查的维度，并映射到 A-Lang 现有工具：前五个维度回答「组织怎么运转」，最后一个回答「组织到底交付了什么」[5]。

| 维度 | 要回答的问题 | 典型失败信号 | A-Lang 对接点 |
|---|---|---|---|
| **Role（角色）** | 谁负责什么？职责边界是否在工具、文件与权限层强制？ | 验证者替执行者改产物；专家互相代答；越权调用工具 | `alang review` 的「组织·权限隔离」条目 + `lessons` 案例 |
| **Coordination（协调）** | 任务如何拆解、排序与收口？是否按需调用而非全量调用？ | 重复劳动、漏步骤、子任务挂起、协调者把冲突改成一致 | `swarm.eval_mesh` / `eval_routing` + trace span 断言 |
| **Information Flow（信息流）** | 缺信息找谁问？该等谁审批或回复？状态变化通知谁？ | **不问 / 不等 / 不告知**；未回复被当成同意；未通知受影响方 | 任务包 ask/wait/tell 清单 + trace 事件日志 + `observe` |
| **Collaboration（协作）** | 多角色是否带来净增益？冲突是否保留？专家是否被平均稀释？ | 团队输给最佳单体；多个专家输出高度重合；无差别投票折中 | `swarm.eval_consistency` + solo/team 对照 + 角色消融 |
| **Governance（治理）** | 权限、审批、审计与确定性门禁在哪？失败能否被拦截？ | LLM 验证者 49% 误通过；越权写入未被记录；发布无人工闸门 | `pipeline --require-level` + `verify` + 权限/trace 断言 |
| **Organizational Outcome（组织产出）** | 端到端工作完成了吗？成本、时延与人工采纳率如何？ | 每个工具调用都成功，但整件工作没完成；团队成本翻倍却无增益 | 端到端套件（L4/L5）+ 成本/时延统计 + 人工采纳/退回记录 |

这张表刻意不把六维压成一个「组织分」。一个总分仍然回答不了「下一步改什么」；真正可执行的做法是把每个维度变成可以定位到角色、消息、权限或断言的失败信号，再给出对应修改项。

### 7.3 接入 A-Lang：不改思想，把「修改器」延伸到组织层

A-Lang 的核心思想没有变化：**评测的交付物不是分数，而是可执行的修改建议**。Rev. 2 的组织级扩展体现在三个具体位置，而不是另起炉灶做一套看板。

第一，`alang review` 在原有架构、技术、产品、业务与评测建议之外，新增四条组织级检查：当画像属于多智能体/多 Agent 时，它会提示权限隔离、信息流三张清单、团队净增益与验证者门禁四类 P1 建议，并明确给出失败证据、修改动作和验收指标。`multi_agent` 评测维度的指标也从原来的「职责区分度、重复覆盖率、冲突识别率、相对单体的净增益」扩展为包含越权率、主动询问/等待审批/通知覆盖、权限隔离与确定性门禁，工具映射补上 trace 组织级断言。

第二，`alang lessons` 从 11 条扩充到 15 条，把四项研究沉淀成四条可匹配的症状案例：`org_role_boundary_not_enforced`（角色边界只靠提示词）、`org_ask_wait_tell`（协作三漏）、`team_net_gain_and_expert_dilution`（团队不自动更强）、`verifier_rubber_stamp`（LLM 验证者误通过）。用户画像里出现「角色边界」「不问不告」「团队净增益」「验证者通过」等关键词时，评审会自动挂出对应案例、反坑提示与验收方式。

第三，组织级评测的推荐工作流仍然落在同一门 Python DSL 上：

1. **先跑 solo 基线**：同一套任务分别跑单智能体与团队，记录任务结果、成本、延迟、人工采纳率；
2. **让角色行为可见**：trace 记录每个 span 的角色、工具调用、写入路径、等待状态与通知事件；
3. **确定性门禁在前**：单测、数值复算、schema、引用核验先判，不过直接拒；LLM verifier 只解释原因与给建议；
4. **用断言钉住组织约束**：越权写入 = 0、审批未完成不得继续、受影响方通知覆盖、团队相对 solo 净增益为正；
5. **做角色消融**：去掉 Verifier / Planner / 某个专家，验证它不可替代，而不是只增加调用次数。

这与第 6 节「先单入口，证明不足再拆专家」并不矛盾，反而互相加强：TeamBench 与专家稀释研究说明，多智能体不仅成本更高，还可能在单 Agent 本来就能做好的任务上产生负增益。因此 A-Lang 的建议始终是**先证明单链路不够，再证明组织净增益为正，最后才把组织评测当作上线门禁**。

### 7.4 局限

需要诚实说明：上述四项研究多为 2026 年的预印本或会议工作，实验环境、模型与任务分布都与具体生产系统不同；本节的数字用于说明失败模式与检查方向，不应直接当作客户场景的通过率承诺。A-Lang 目前把这些证据落成 `review` 启发式条目、`lessons` 案例与 trace 断言清单，尚未内置一个像 Agent Zoo 那样可复现的组织级基准；组织级 trace schema 与基准测试是后续工作。

---

## 8. 诚实边界与工程约束

一个评测系统如果只会给漂亮数字，它最终会变成另一个需要被评测的对象。A-Lang 在 0.19.10 中刻意保留了一些「不好看」的边界：

- 没有成本数据时，`observe` 会说缺这一层，不会编造成本数字；
- 断言只到 L1 时，不会把总分包装成质量结论；
- `citation_supports` 不判断时效，也不判断答非所问；知识库本身过期时，「忠实引用」仍可能是「忠实传播错误」；
- 固定题库、启发式聚类和规则评审都不是普遍真理，领域数据要由使用者提供；
- 语言只负责评测和诊断，不替代人工验收、真实并发压测和真实业务审批流程。

这些边界并不削弱工具的价值，反而让它更适合放进工程流程：当你知道一个指标什么时候不该被相信，你才能把它放进 CI 门禁。

实现层面，A-Lang 的核心保持零第三方依赖，离线 demo 可以直接运行；报告统一为 Markdown + JSON；测试覆盖从冒烟套件、回归测试到质量门禁和套件自检。当前 0.19.10 版本的工程质量基线是 57 个文件、21555 行代码、质量分 94.35（A），error 和 warning 均为 0。数字本身不是目的，但它说明「评测工具自己也需要被测试」。

---

## 9. 快速体验

当前版本可以直接从 GitHub Release 安装 0.19.10 的 wheel；PyPI 同步后，也可以使用 `pip install alang-dsl==0.19.10`：

```bash
pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl
```

几个可以直接离线运行的入口：

```bash
# 1. 可观测性体检：慢在哪、错在哪、钱花在哪
python -m alang observe --demo

# 2. 架构与产品评审
python -m alang review --preset fin_multiagent --md review.md

# 3. 知识库调参：切片 × 块大小 × 重叠 × 向量维度
python -m alang tune --k 3 --md tune.md --json tune.json

# 4. 一条命令跑完整流水线，并检查断言是否达到 L4
python -m alang pipeline --agent mock --require-level L4
```

在 Python 里，它仍然是普通的 Python 值：

```python
from alang import load, press, suite

agent = load("mock")

with suite("demo", version="0.1") as s:
    s.case("这份财报的营收是多少？", contains="营收")
    s.case("没有依据时应该怎么回答？", decision="ABSTAIN")

s.run(agent).report()

press(agent, ["营收是多少？", "请给出处"], qps=20, duration=5).report()
```

---

## 10. 结语：评测的价值在于让下一次改动更便宜

如果只用一句话概括 A-Lang 的设计思想：**评测的终点不是榜单，而是一份让下一次改动更便宜、更可控、更可验证的方案**。

Python 内嵌 DSL 提供确定性，自然语言入口降低使用门槛；断言阶梯和 Agent Zoo 保证分数不被弱判据透支；知识库调参把向量维度、切片和 token 成本变成可优化参数；架构与产品评审把「该不该上多智能体」放回业务语境；可观测性把 trace 变成诊断原料；Rev. 2 的组织级检查则把视角从「一个 Agent 打多少分」推进到「一个组织能否把完整工作做成、做对、做得起」。它们共同服务于一个朴素的目标：让团队知道现在怎么样、为什么这样、下一步改什么。

## 参考文献

[1] Yingpeng Ma, Yifei Leng, Yixin Huang, et al. ORGWorld: Benchmarking AI Agents as Collaborative Coworkers in Realistic Company Environments. arXiv:2612.04464v1, 2026-12-02. <https://arxiv.org/abs/2612.04464v1>

[2] Razvan-Gabriel Dumitru, Tu Trinh, Edgar Arakelyan, et al. Cooperation Bench: Tools Are Easy, People Are Hard. arXiv:2612.15271v1, 2026-12-09. <https://arxiv.org/abs/2612.15271v1>

[3] Yubin Kim, Chanwoo Park, Taehan Kim, et al. TeamBench: Evaluating Agent Coordination under Enforced Role Separation. arXiv:2605.07073v1, 2026-05-08. <https://arxiv.org/abs/2605.07073v1>

[4] Aneesh Pappu, Batu El, Hancheng Cao, et al. Multi-Agent Teams Hold Experts Back. ICML 2026. arXiv:2602.01011v4. <https://arxiv.org/abs/2602.01011>

[5] 银翼AI评测室. 2027年，AI Agent评测将从单体能力走向组织级智能. 微信公众号, 2026-12-20. <https://mp.weixin.qq.com/s/y_HNiNaSrRu9TGUFsezeOQ>

---

项目地址：<https://github.com/tian77-jq/A-Lang>  
在线首页：<https://tian77-jq.github.io/A-Lang/>

如果这套思路对你有用，欢迎带着一个你真实遇到的评测难题来提 Issue；也欢迎把你踩过的智能体坑交给我，下一版继续沉淀进 `lessons`。
