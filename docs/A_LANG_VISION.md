# A-Lang 愿景与路线图（构想沉淀）

> 本文把「A语言」背后的整套思想结构化，作为后续开发 Agent 的规格书与验收依据。
> 它不描述"已写完的代码"，而描述"要建成的东西"。诚实边界见 §6。

---

## 0. 一句话

**A-Lang = 评测中心之上的极简 DSL 语言面，目标是把「智能体评测」从「只测一个 agent 的对错」
升级为「一体化评测一切」——框架、知识库、工具调用、MCP 多智能体、压测延迟，在一个系统里直接测出来。**

---

## 1. 价值主张（为什么值得做）

现在的 AI 生态是割裂的：

| 维度 | 现状痛点 |
|---|---|
| 建 agent | 用 LangGraph / Dify 等，但评测靠手写脚本 |
| 测 agent | EvalScope / AgentCompass 重、难本地集成 |
| 测**框架** | 几乎没有"换框架对比测试"的现成工具 |
| 测**知识库** | 切片质量、检索质量只能靠体感，缺量化 |
| 测**工具调用 / MCP / 多智能体** | 分散在论文里，没有统一入库的评测范式 |

**A-Lang 的价值 = 把上面全部收口成一门语言，一行一个动作。** 开发者只需 `load()` 一个 agent，
就能 `print` / `for` / `press` / `eval`——注册、数据集绑定、金标评测、并发压测、故障注入、判官诊断，全在一门语言里。

---

## 2. 核心思想：从「测一个 Agent」到「一体化评测一切」

传统评测只回答一个问题：**这个 agent 答对了吗？**（decision 对不对、有没有越界）

A-Lang 要回答的是三层问题：

### 层 1 · 测产品（已具备）
测一个具体 agent 的对错、越界、延迟、通过率。`suite` + `eval_suite` + `press` 已覆盖。

### 层 2 · 测框架（换框架对比测试，待建）
**同一套评测套件，一键换成不同框架去跑**，横向对比：
- 主流框架（LangGraph / LangChain / LlamaIndex / Dify …）vs 支流框架
- 同一业务，换框架后通过率 / 延迟 / 成本 / 可维护性差多少？
- 输出**对比报告 + 针对性选型建议**（这是"给企业提建议"的落点）

### 层 3 · 测基础设施（待建）
任何业务的底座都是这几样，都要**入库化**成评测范式：
- **知识库**：切片（chunking）质量、检索命中率、企业级标准化知识库合规
- **工具调用**：调用链正确性、参数传递、错误回退
- **MCP 协议**：多智能体、协议兼容性、SSE 流式
- **多智能体网状拓扑**：新型网状拓扑下的消息路由、延迟、一致性

---

## 3. 六大评测范式（要"入库化"的基础能力）

这些是 A-Lang 的"护城河"——别人做单项，我们做**一体化**，且**每个范式都支持对比测试**：

| 范式 | 测什么 | 关键指标 |
|---|---|---|
| **知识库** | 切片策略、检索质量、企业标准化 | 命中率、召回、切片边界、幻觉率 |
| **工具调用** | tool calling 正确性、参数、回退 | 调用成功率、参数准确率、链路完整 |
| **MCP 多智能体** | 协议兼容、多 agent 协作 | 消息路由、协议握手、SSE 流式延迟 |
| **网状拓扑** | 新型网状拓扑下的智能体协作 | 路由延迟、一致性、容错 |
| **读写分压** | 智能体读/写路径分离压测 | 读 QPS、写 QPS、读写比、积压 |
| **压测延迟** | 高并发下的延迟与准确率 | TTFT、P50/P95/P99、上下文积压、准确率漂移 |

> 关键点：**这些指标通过内置模型（判官）测出来**，不是靠人工看。判官 = 本地启发式 + 云端大模型（DeepSeek 等）双后端。

---

## 4. 对比测试（主流 vs 支流）

这是商业化最硬的落点：

1. 用户有一个 agent / 一套知识库 / 一个框架。
2. A-Lang 用**同一套评测套件**，对主流与支流方案各跑一遍。
3. 输出**可量化的对比报告**（通过率、延迟、成本、幻觉率……）。
4. 给出**针对性选型/优化建议**（"你的知识库切片用 512 token 比 1024 命中率高 11%"）。

**先开源，让所有人免费测；再收费，卖"企业级对比测试报告 + 针对性建议 + 云端高并发压测"。**

---

## 5. 架构：评测中心（专业后端）+ A-Lang（极简语言面）

- **评测中心**（`ALANG_EVALCENTER` 指向的 `core`）＝ 专业的评测引擎，但"太专业、一般人不好理解"。
- **A-Lang** ＝ 寄生在 Python 上的内嵌 DSL，把评测中心的能力翻译成"人人看得懂"的极简语法。

```
        A-Lang（语言面：load / print / for / press / eval / suite / diagnose）
                          │ 惰性桥接（_bridge / eval_suite / suite_from_json）
                          ▼
        评测中心 core（套件 / 适配器 / 判官 / 报告 / 落库）
                          │
      ┌─────────┬──────────┼──────────┬──────────┐
      ▼         ▼          ▼          ▼          ▼
   mock    mcp://   mcp+stdio://  callable   企业适配器(local_lora / rag_knowledge / …)
```

**寄生 Python 的意义**：换任何框架、任何库，`print` 还是 `print`、`for` 还是 `for`——语言不变，后端随意换。这正是"换框架对比测试"的语法基础。

---

## 6. 现状（v0.16，已本地验收）

诚实边界：以下是**已经真实跑通并有命令/测试证据**的能力（`tests/acceptance.py` + `smoke_v08/v09/v10/v11/v12/v13/v14/v15`）：

- ✅ 语言跑起来：`load` / `print` / `for` / `press` / `suite` / `eval` 全范式
- ✅ 拉数据集：13 套件 / 8 适配器；`suite_from_json` + `verify_roundtrip` 零丢失；`eval_suite` 真实跑套件出报告
- ✅ 参数准确传入：`press(qps=100,duration=1)` → 精确 total=100、actual_qps≈100.8；`expect` 正反例；并发护栏降级
- ✅ 接大模型：已继承 DeepSeek API，`diagnose` 真实返回 `source=api confidence=0.98`
- ✅ 故障注入：`press(fault_rate=0.3)` 注入统计 + 排除注入后的真实错误率
- ✅ **框架对比**：`compare()` 同套题横向对比通过率/延迟/错误率/**token 成本**（smoke_v08）
- ✅ **token 级指标**：`Answer.usage` → input/output/cost(¥)/TTFT；`press` 聚合、`compare` 多一列（smoke_v09）
- ✅ **切片策略**：6 种 chunker + `eval_chunking()` 检索质量（recall/precision/MRR/粒度/完整性）（smoke_v09）
- ✅ **知识库评测**：`eval_knowledge_base()` 本体论覆盖/索引召回/图谱三元组/垂直领域（smoke_v09）
- ✅ **自然语言驱动**：`parse_intent`/`run`（本地启发式意图识别 + DeepSeek 大模型深度推理，实测 `source=api`）（smoke_v10）
- ✅ **工具调用评测**：`eval_toolcalls()` + `Answer.verify` 工具断言（tool_called/tool_arg/tool_chain/tool_error），测调用链/参数/错误回退（smoke_v11）
- ✅ **语义切片落地**：`make_embedding("ngrams")` 本地确定性向量（可替换微调小模型）+ OpenAI 兼容 `/embeddings`；`semantic` chunker 缺省即可用（smoke_v11）
- ✅ **知识图谱评测**：`eval_graph()` 实体识别+别名消歧、关系密度、矛盾检测（正/负 tail 归一后判冲突）（smoke_v11）
- ✅ **Model Card 规范**：`model_card()`/`ModelCard` 结构化开源微调模型说明书（基座/参数/数据/许可证/评测）（smoke_v11）
- ✅ **MCP 多智能体/网状拓扑**：`swarm.py` 的 `node`/`router`/`mesh` + `eval_routing`（路由准确率/混淆矩阵/延迟）/`eval_consistency`（多 agent 一致性/共识/离群）/`eval_mesh`（拓扑合法性/端到端+每跳延迟）；节点可为任意 load() 后端含 `mcp_agent`，真实 MCP 服务已实测挂节点跑通 3 跳协作链路（smoke_v12）
- ✅ **读写分压**：`split_press()` 读/写路径分离压测，测读 QPS/写 QPS/读写比/延迟/错误率 + 写路径积压（平均/P95 排队、峰值深度、积压率），复用 press 令牌桶底座（smoke_v13）
- ✅ **断点续跑**：`checkpointed_press()` 增量原子落盘（.tmp + os.replace），中断后 resume 跳过已完成请求；`Checkpoint` 类通用可复用（smoke_v13）
- ✅ **框架并发压测对比**：`compare(mode="press")` 复用 `press()` 令牌桶底座，对每个后端施加目标 QPS 压力，横向对比实际吞吐/延迟/错误率（有断言时按通过率决胜负，无断言按 QPS）（smoke_v14）
- ✅ **算法库（应用型）**：`algos.py` 的降维（RP 随机投影/PCA 主成分）、聚类（k-means++）、检索加速（IVF 倒排桶/PQ 乘积量化），每个算法带「解决什么问题/带来什么提升/一句话原理/复杂度」的人话元数据 + `describe_algorithm()`/`list_algorithms()`（smoke_v15）
- ✅ **检索加速 + 降维落地**：`fast_retriever()` 预嵌入 + 可选降维 + IVF/PQ 索引（查询与语料共用同一变换）；`benchmark_search()` 实测 flat/ivf/pq 的吞吐/召回/加速比（IVF 实测约 4x 加速）（smoke_v15）
- ✅ **模型 API 驱动**：`api_agent()` 把任意 OpenAI 兼容 `/chat/completions`（DeepSeek/千问/OpenAI/Moonshot）包成 Agent，喂给所有算子（smoke_v15）
- ✅ **A-Lang Studio 工作台**：`python -m alang serve` 起本地 Web 界面（纯标准库 server + 单页前端），配模型 API、点选范式、跑评测、看报告；含 `/api/config`（key 脱敏持久化）/`/api/run`（press/compare/chunking/kb/benchmark）/`/api/algorithms`（smoke_v15 实测全端点）
- ✅ **意图识别微调模型**：`alang-intent-0.6b-v1`（Qwen3-0.6B + LoRA），用 A-Lang 自建 7 类动作意图集微调；`parse_intent()` 三级后端（云 API → 本地小模型 → 启发式）惰性接入；训练/推理共用一份提词；数据生成器 + 训练脚本 + 真实 base-vs-tuned 评估 + 模型卡全链路（smoke_v16；真实指标见 `docs/INTENT_MODEL_CARD.md`）
- ✅ **DeepSeek-V4-Pro 默认接入**：`config.BUILTIN_ENDPOINTS` 默认模型切到 `deepseek-v4-pro`（2026-08 GA，1M 上下文）；`PRICING` 增补 v4-pro/flash 峰谷价，`estimate_cost(..., peak=True)` 支持高峰 ×2；本地部署只需把 `base_url` 指到自己的 vLLM/SGLang 服务（无 key 亦可）
- ✅ **自创评测协议（ALP）**：`protocol.py` 的 `alp_serve()` 把第三方智能体包装成标准库 HTTP 服务（`/manifest` 自描述 + `/eval` 评测），`load_agent()` 把任意 ALP 服务加载成 Agent，直接喂给 press/compare/eval_suite——「第三方用协议封装一次，即可直接评测」，无需 import 我们的库（smoke_v17 实测协议回环 + 压测 + 错误路径；第三方接入看 `docs/ALP_QUICKSTART.md`）
- ✅ **运行状态上报协议（A2P）与评测单（AER）**：`a2p/1` 用 JSON/JSONL 状态报告记录长程运行的中断、恢复、步数预算与跨轮状态检查，`alang horizon` 自动识别（smoke_v52）；`aer/1` 把评测指标、发现、改进建议（`priority/evidence/action/expected`）与复跑命令交接给下游（smoke_v27）。三协议边界：**ALP 问答面 / A2P 过程面 / AER 诊断面**，见 `docs/PROTOCOL_BOUNDARIES.md`
- ✅ **评测中心（bench）**：`Dataset`（JSONL 数据集加载/保存/统计/分层切分）、`label_intents()`（大模型数据标注）、`evaluate_intent()`（本地小模型跑数据集出准确率/各类 P/R/F1/混淆矩阵）、`trust_report()`（可信度：准确率 + ECE 校准 + 置信度缺口）、`verify_code()`/`verify_across_environments()`（大模型生成代码可执行性验证，跨多 Python 环境真跑）、`latency_stats()`（p50/p95/p99 线性插值百分位）（smoke_v18）
- ✅ 代码质量：29 模块职责单一，类型标注覆盖率 99%，18 套测试（15 套纯标准库全绿；3 套依赖外置 `core` 评测中心）

**尚未实现**（构想阶段）：云端高并发（多租户云压测）、
真实 embedding / 判官微调模型的落地（PyTorch 训练，接口位已留好）。

---

## 7. Roadmap（分阶段）

### v0.8 —— 指标补全 + 框架对比测试基座（已完成）
- [x] `compare(*agents, questions=…, suite=…)` —— 框架对比测试（同套题横向对比通过率/延迟/错误率/token 成本，已实现 + smoke_v08 验证）
- [x] `Answer.usage` + `PressReport` token 级指标（TTFT / 成本 / token 数，已实现 + smoke_v09 验证）
- [x] `compare(mode="press")` 并发对比（v0.13，复用 press 令牌桶底座，按吞吐/延迟/错误率排名 + smoke_v14 验证）
- [ ] `press(mode="mcp_storm")` 多进程 MCP 并发压测（借鉴 agentstorm）

### v0.9 —— 知识库 + 切片 + 自然语言（已完成）
- [x] 切片策略评测：6 种 chunker + `eval_chunking()` 检索质量
- [x] 知识库评测：`eval_knowledge_base()` 本体论覆盖 / 索引召回 / 图谱三元组 / 垂直领域
- [x] 自然语言驱动：`parse_intent()` / `run()`（本地启发式意图识别 + 大模型深度推理）
- [x] 语义切片落地：`make_embedding("ngrams"|"api")` + `semantic` chunker 缺省可用（v0.10）
- [ ] 对接主流知识库框架（LangChain / LlamaIndex / 向量库）做对比（`compare` 已能复用 load() 通吃）

### v0.10 —— 工具调用 + 图谱 + 微调模型规范（已完成）
- [x] 工具调用评测：`eval_toolcalls()` + `Answer.verify` 工具断言（调用链/参数/错误回退）
- [x] 知识图谱评测：`eval_graph()` 实体别名消歧 / 关系密度 / 矛盾检测
- [x] Model Card 规范：`model_card()` / `ModelCard`（基座/参数/数据/许可证/评测）

### v0.11 —— MCP 多智能体 / 网状拓扑（已完成）
- [x] 多智能体评测范式 `swarm.py`：`node`/`router`/`mesh`（关键词/谓词/判官路由）
- [x] 消息路由评测 `eval_routing`（准确率/混淆矩阵/延迟）
- [x] 多智能体一致性 `eval_consistency`（两两相似度/共识/离群）
- [x] 网状拓扑评测 `eval_mesh`（合法性/环路/端到端+每跳延迟）
- [x] N 个 MCP 服务器 = 一张网状拓扑（`mcp_agent` 挂节点，真实 stdio MCP 实测）

### v0.12 —— 读写分压 + 断点续跑（已完成）
- [x] 读写分压 `split_press()`：读/写路径分离压测（读 QPS/写 QPS/读写比/延迟/错误率）
- [x] 写路径积压（backlog）：平均/P95 排队、峰值队列深度、积压率（写串行消费测排队）
- [x] 断点续跑 `checkpointed_press()`：增量原子落盘（.tmp + os.replace），resume 跳过已完成
- [x] 通用 `Checkpoint` 类（save/load/exists/clear，原子写）

### v0.13 —— 框架并发压测对比（已完成）
- [x] `compare(mode="press")`：复用 `press()` 令牌桶底座，对每个后端施加目标 QPS 压力
- [x] 横向对比实际吞吐（QPS）/ 延迟 / 错误率；有断言按通过率、无断言按 QPS 决胜负
- [x] `CompareRow` 增补 actual_qps/duration_s/notes/asserted；报告增 QPS 列（smoke_v14）

### v0.14 —— 算法库 + 检索加速 + 本地工作台（已完成）
- [x] `algos.py` 算法库：降维（RP/PCA）、聚类（k-means++）、检索加速（IVF/PQ），
      每个算法带应用型人话元数据 + `describe_algorithm()`/`list_algorithms()`
- [x] `fast_retriever()` 预嵌入 + 降维 + IVF/PQ 索引；`benchmark_search()` 吞吐/召回/加速比
- [x] `api_agent()` 模型驱动：任意 OpenAI 兼容端点 → Agent（DeepSeek/千问/OpenAI/Moonshot）
- [x] A-Lang Studio 本地工作台：`python -m alang serve`（stdlib server + 单页前端，点选式评测）

### v0.15 —— 意图识别微调模型（已完成）
- [x] **意图识别小模型**：`alang-intent-0.6b-v1`（Qwen3-0.6B + LoRA r=16），基于 A-Lang 自建
      7 类动作意图集（1156 训练 / 170 dev / 157 holdout，模板级隔离）在 Intel XPU 上微调
- [x] 数据与脚本：`scripts/build_intent_dataset.py`（规则合成 + 最小对比对 + 4-gram 隔离）、
      `train_intent.py`（训练/推理共用提词）、`evaluate_intent.py`（先定基线后评估，base vs tuned）
- [x] 接入 `parse_intent()` 三级后端：云 API → 本地小模型 → 启发式，`source` 如实标注；本地模型
      无法解析为 7 类时回退启发式、不猜（smoke_v16）
- [x] 模型卡：`emit_intent_modelcard.py` 从真实 train_meta + 评估 JSON 生成 `docs/INTENT_MODEL_CARD.md`，
      数字全部来自实测、缺失如实标注
- [ ] 判官 / embedding 微调模型（接口位已留好，下一批）
- [x] 发布 PyPI；开源（MIT）对外 —— 已发布为 **`alang-dsl`**（`alang` 名被占用，`pip install alang-dsl` → `import alang`）

### v0.16 —— 自创评测协议 + 评测中心 + DeepSeek-V4-Pro（已完成）
- [x] **自创评测协议 ALP**：`alp_serve()` / `load_agent()` —— 第三方智能体封装一次即可接入
      press/compare/eval_suite，协议纯 JSON + 标准库，无需 import 我们的库（smoke_v17）
- [x] **评测中心 bench**：`Dataset` 数据集管理（分层切分）+ `label_intents` 大模型标注 +
      `evaluate_intent` 意图指标 + `trust_report` 可信度（ECE）+ `verify_code` 代码可执行性验证 +
      `latency_stats` 统一延迟百分位（smoke_v18）
- [x] **DeepSeek-V4-Pro 默认接入**：默认模型 `deepseek-v4-pro`，PRICING 峰谷价，支持本地部署
      （base_url 指向自建 vLLM/SGLang）
- [x] CLI 命令：`alang eval-intent` / `alang label-intents` / `alang verify-code`（产品即程序）

### v0.16.1 —— 第三方接入落地（已完成）
- [x] **接入指南 `docs/ALP_QUICKSTART.md`**：5 分钟三步走（写 agent → 起 ALP 服务 → load_agent 压测），
      含 `/manifest` + `/eval` 字段表、curl 自测清单、六个真实坑（kwargs 签名、Content-Length、
      异常要回 ERROR、字段白名单、qps>0、两份延迟别混看）、版本兼容规则
- [x] **两个可跑示例**：`examples/alp_third_party.py`（零依赖纯标准库实现协议，证明「协议≠SDK」）、
      `examples/alp_quickstart.py`（`alp_serve` 三行封装 → press / compare 出报告）
- [x] `alp_serve(quiet=True)` 默认不打访问日志（接入方控制台干净）
- [x] `smoke_v19` 把指南里的每条声明真跑一遍（零依赖接入+压测 / 坏 JSON 回 ERROR / **kw 包装 / 默认静默）

### v0.17 —— 报告导出 + 排行榜（已完成）
- [x] **`alang/report.py` 报告导出**：`report_html()` 自动分派五类结果（PressReport /
      CompareReport / IntentEvalReport / trust_report / ExecReport）→ 单文件 HTML（内联 CSS、
      指标卡片、纯 CSS 条形图、@media print、无 CDN 无 JS）；`write_html()` 落盘；后端名一律转义
- [x] **`alang/leaderboard.py` 排行榜**：N 个 ALP 服务 / Agent / callable 批量接入，
      同题同限速跑分，透明打分 + 排名 + Markdown / JSON / HTML 导榜（smoke_v21）
- [x] 打分口径经两次修正定稿：错误率由「0.4 权重」改为**平方乘性惩罚**（防止秒崩服务靠延迟登顶），
      延迟改为 min-max 归一化并加**噪声容差**（亚毫秒 / 5% 内视为抖动，不让抖动决定名次）
- [x] CLI `alang leaderboard --target ... --out board.html --json board.json`
- [x] 示例 `examples/leaderboard_demo.py`：快手 / 稳手 / 崩手三服务同题跑分，直接产出 HTML 榜单

### v1.0 —— 云端高并发 + 商业化
- [ ] 云端高并发模拟压测（本地优先 + 云压测）
- [ ] 云端工作台（多租户、企业级/个人级分层）
- [ ] 企业级对比测试报告 + 针对性建议（收费）

---

## 8. 已埋伏笔（评测中心里已有的地基）

评测中心 `adapters/` 下已经埋好了构想的地基，后续直接在这上面长：

| 适配器 | 对应构想 |
|---|---|
| `local_lora` | 接**微调模型**（本地 LoRA） |
| `rag_knowledge` | 知识库评测 |
| `aikb_runner` | AI 知识库（企业知识库）runner |
| `researchos_runner` | ResearchOS 治理评测 |
| `period_passthrough` / `cement_sales` / `helan` / `hengjian` | 多领域业务适配器 |

---

## 9. 商业化路径

1. **开源**（MIT）：让所有人免费把 A-Lang 当"一体化评测语言"用，建立心智 + 社区。
2. **收费**：卖**企业级对比测试报告 + 针对性建议 + 云端高并发压测**（本地测免费、云端压测/报告收费）。
3. **创业**：A-Lang 作为"智能体质量基础设施"，对标的是"任何业务的基础都是知识库 + 工具调用 + MCP"这一普适需求。

### 9.1 模型即产品（微调模型开源 + 增值）

在 A-Lang 产品线的同时，推出**基于本产品的微调小模型**，并开源：

- **三类可微调小模型**：
  1. **意图识别模型**（评测指令 → action/targets/params，`parse_intent` 的本地后端）
  2. **判官模型**（Answer 判分 / 故障分类，`diagnose` 的本地后端）
  3. **embedding 模型**（语义切片 / 向量检索，`make_embedding` 的本地后端）
- **开源义务**：用 `model_card()` 公开 **基座模型 / 参数量 / 微调方法 / 数据来源 / 许可证 / 评测结果**，
  让所有人可复现、可审计（对齐 HF Model Card 惯例）。
- **增值收费**：开源「本地小模型」免费；卖「云端大模型深度推理 + 企业级微调定制 + 托管推理」。

> 关键点：A-Lang 的架构早已为「本地小模型 + 云端大模型」留好接口——`parse_intent` / `diagnose` /
> `make_embedding` 都是"后端可插拔"，换模型不换语言面。微调模型只是"把接口换成自己的小模型"。
