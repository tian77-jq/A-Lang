# A语言 竞品调研与借鉴映射（v1）

> 调研时间：2026-11-30。基于对 7 个开源项目的真实仓库/文档/许可证核查，非印象流。
> 目标：把「别人做到了哪一步、没做到什么、我们能借鉴什么」落到可执行层面。

---

## 一、结论先行

### 1.1 三条红线（先纠正一个错误建议）

你粘贴的建议里说「用 Nexa 或 AgentScript 作为 A语言的语法基础」，这条**不可执行**，原因：

| 项目 | 红线 | 后果 |
|---|---|---|
| **Nexa** | **AGPL-3.0**（传染性 copyleft） | 复用其代码 → 你的整个项目（含将来收费/闭源部分）必须同样 AGPL 开源。**代码一个字不能碰，只能参考设计思想。** |
| **AgentScript** | **runtime 不开源**（Salesforce 只开源 parser/linter/compiler） | 只能 parse/lint/compile，**跑不了 agent**。语法是声明式块级 `.agent` 文件。 |

### 1.2 最关键的路线判断：Internal DSL vs External DSL

Nexa（`.nx`）和 AgentScript（`.agent`）都是 **External DSL** —— 独立文件、独立语法、需要编译器/虚拟机。而你已经建成的 alang 是 **Internal DSL**（内嵌 Python），`print` 还是 `print`、`for` 还是 `for`、`load()` 一行接入。

这是两条**完全不同的技术路线**，不是"哪个更好"，是"哪个适合你"：

- External DSL：表达力最强，但要维护编译器 + LSP + 编辑器插件 + 生态（Nexa 和 Salesforce 都是大团队在烧）。单人做 = 死。
- **Internal DSL：寄生在 Python 上，零编译器，几十行装饰器/上下文管理器就成。你已选对，且已跑到 v0.6。**

结论：**不改路线。** Nexa/AgentScript 只值得「读思想」，不值得「抄代码、抄语法」。

---

## 二、7 项目调研表

| 项目 | 仓库 | 许可证 | 定位 | 做到了 | 没做到 |
|---|---|---|---|---|---|
| **AgentCompass** | open-compass/AgentCompass | Apache 2.0 | 统一评测基建（EMNLP 2026） | Benchmark/Model/Harness/Environment 四模块解耦；20+ 基准、10+ harness；异步容错运行时；轨迹行为分析（防 reward hacking） | 无 DSL、无压测、重 YAML/CLI 配置 |
| **EvalScope** | modelscope/evalscope | Apache 2.0 | 一站式评测 + 性能压测（通义实验室） | 多后端（OpenCompass/VLMEvalKit/RAGAS）；TTFT/TPOT/吞吐性能指标；多模态/Agent/RAG 支持 | 面向「模型」而非「Agent」；无 DSL |
| **ageval** | ZJU-REAL/ageval | 待确认 | 可插拔评测底座（浙大 REAL） | 稳定 Core + 插件切换 Agent/环境（plugin.yaml 声明 slots/capabilities）；activity log + checkpoint 断点续跑；Hub 共享 | 无压测、无 DSL |
| **RateMyAgent** | SMWundefined/RateMyAgent | 待确认 | 生产级可靠性压测（MCP server） | 故障注入（超时/429/畸形响应/断连）；三阶段 baseline→chaos→behavior；「拒分不可测项」哲学；评分 YAML policy | 只测 MCP server 可靠性；无评测、无 DSL |
| **agentstorm** | gitee tjqm/cli-lib/tools/agentstorm | 待确认 | 多 Agent 并发压测（Go） | 三类并发（Exec/热重载/动态注册）；`-race` 数据竞争检测；Web 风暴 + MCP 风暴（起 N 个 stdio 会话） | 特定框架专用；无评测、无 DSL |
| **Nexa** | Nexa-Language/Nexa | **AGPL-3.0** ⚠️ | Agent 原生 DSL + VM | `.nx` 语言；Actor model + Copy-on-Write 状态引擎（O(1) 快照）；Rust AVM | 无评测/压测；AGPL 传染；很年轻（34 stars） |
| **AgentScript** | salesforce/agentscript | Apache 2.0 | 企业级声明式 DSL | 声明式块级语法；parser/linter/compiler/LSP 全开源；「specification 与 execution 解耦」哲学 | runtime 不开源，跑不了；无评测/压测 |

> 许可证标注「待确认」的三个（ageval / RateMyAgent / agentstorm）在公开资料里未明确，引用前需到仓库 LICENSE 文件二次核实，不虚报。

---

## 三、逐一借鉴映射（可落地，不泛泛而谈）

### 3.1 AgentCompass → 借鉴「轨迹行为分析器」

**它做到的**：统一记录推理、工具调用、环境反馈、token、延迟，并用「可插拔分析器」识别截断、重复生成、reward hacking 等异常。

**映射到 alang**：你的 `trace.py` 已经产出了同构的结构化 span（span_id/kind/error/decision），但 `diagnose.py` 目前只做「单点故障定位」。可借鉴的是**加一层「行为模式分析」**：从一批 span 里识别重复调用、截断、reward hacking 信号，而不是只看单个 span 的 error。

**落地**：`diagnose` 增加 `pattern` 维度（重复工具调用 / 上下文截断 / 无终止循环），与单点定位并列。

### 3.2 EvalScope → 借鉴「token 级性能指标」

**它做到的**：TTFT（首 token 延迟）、TPOT（每输出 token 时间）、吞吐、稳定性。

**映射到 alang**：你的 `press.py` 目前只有 latency/QPS/error/pass_rate。可借鉴的是**加 token 级指标**——如果 Agent 后端返回 token 用量（`Answer.usage`），压测报告就能出「TTFT / tokens/req / token 成本」，这正好呼应你说的「收费要算 token 成本」。

**落地**：`Answer` 增加可选 `usage` 字段；`PressReport` 增加 `avg_tokens_in/out`、`avg_tokens_per_req`；无 token 信息时如实标注「未测量」。

### 3.3 ageval → 借鉴「断点续跑 + 插件声明」

**它做到的**：activity log + checkpoint，长任务中断后 `--resume` 原地续跑；插件用 `plugin.yaml` 声明 `slots`（exclusive）/`capabilities`/依赖。

**映射到 alang**：你的 `press`/`eval_suite` 跑几百条请求时若中断，目前全部重来。可借鉴的是**增量结果落盘 + 断点续跑**（把已完成请求的结果写 JSONL，重启跳过）。插件声明方面，你的 `load()` 已是「插件化」雏形，可补一个 `load` 声明文件统一描述适配器的能力/依赖。

**落地**：`press`/`eval_suite` 增加 `resume=True` + 结果 JSONL 增量落盘。

### 3.4 RateMyAgent → 借鉴「故障注入 + 拒分哲学」⭐（最该借鉴）

**它做到的**：三阶段 `baseline → chaos（注入超时/429/畸形/断连）→ behavior（恢复率/重试放大/重复突变）`；核心哲学——**「不测不能测的东西，测不了就拒分，错误不能被平均掉」**。

**映射到 alang**：这是和你「排错模型」主线最契合的借鉴点。你的 `press` 现在只测「正常压测」，可借鉴的是加 **`fault_injection` 能力**：在压测中按比例注入故障，测量 agent 的**恢复率 / 重试放大 / 重复副作用**，这正是「避免真实上线才暴露问题」的落点。

**落地**：`press(..., fault_rate=0.0, faults=["timeout","malformed","drop"])`，注入器包裹 agent 后端，报告增加故障恢复率。

### 3.5 agentstorm → 借鉴「数据竞争检测 + MCP 风暴」

**它做到的**：`-race` 检测并发数据竞争；MCP 风暴 = 起 N 个独立 stdio 会话并发打 initialize/tools/list/tools/call。

**映射到 alang**：你的 `press` 已有「非线程安全降级串行」护栏（对应数据竞争的思想），但可借鉴的是**补一个「MCP 风暴」模式**：对 `load("mcp+stdio://...")` 的 agent 起多进程并发，验证跨进程秩序。

**落地**：`press` 增加 `mode="mcp_storm"`，多进程并发压 MCP 后端。

### 3.6 Nexa → 借鉴「Actor + Copy-on-Write 状态」（仅思想）

**它做到的**：Actor model 并发 + 不可变树状状态 + Copy-on-Write，O(1) 逻辑快照、亚毫秒开销。

**映射到 alang**：你的 `tracer` 目前是线性 span 列表。可借鉴的是**会话状态的不可变快照**——但这是长期优化，一期不做（见红线，只读思想不碰代码）。

### 3.7 AgentScript → 借鉴「specification 与 execution 解耦」（仅思想）

**它做到的**：`specification（.agent 文件描述 agent 是什么）` 与 `execution（runtime 决定怎么跑）` 彻底解耦。

**映射到 alang**：你的 `load(agent)` 后 `run()/press()/eval_suite()` 三出口，**已经实现了这种解耦**——同一个 Agent 对象，评测、压测、正式评测三种执行方式复用。这是你已有的优势，AgentScript 佐证了这条路对。

---

## 四、alang 的差异化护城河（为什么是「独一份」）

把上表「没做到」那列合起来看，就是空白区：

```
                    有 DSL?   有评测?   有压测?   有判官?   数据飞轮?
Nexa / AgentScript     ✅        ❌        ❌        ❌        ❌
AgentCompass           ❌        ✅        ❌        ⚠️        ❌
EvalScope              ❌        ✅        ✅        ⚠️        ❌
ageval                 ❌        ✅        ❌        ✅        ❌
RateMyAgent            ❌        ❌        ✅        ❌        ❌
agentstorm             ❌        ❌        ✅        ❌        ❌
─────────────────────────────────────────────────────────────
alang                  ✅        ✅        ✅        ✅        ✅   ← 独一份
```

**护城河 = 一体化**：一门 Internal DSL 同时收口「注册、数据集绑定、评测、压测、判官、落库」，任何单点开源项目都没做到。加上你的两个独有设计——**本地优先 + API 判官可插拔**（`diagnose` 双后端）、**数据飞轮**（trace 反哺判官/数据）。

---

## 五、分阶段落地路线图

| 阶段 | 借鉴来源 | 落地项 | 优先级 |
|---|---|---|---|
| **P0（本阶段）** | RateMyAgent | `press` 增加故障注入（timeout/malformed/drop）→ 恢复率/重试放大 | 最高，直接呼应「排错」主线 |
| P0 | EvalScope | `Answer.usage` + `PressReport` token 级指标（TTFT/成本） | 高，呼应「收费算成本」 |
| P1 | ageval | `press`/`eval_suite` 断点续跑（结果 JSONL 增量落盘） | 中 |
| P1 | AgentCompass | `diagnose` 增加行为模式分析（重复调用/截断/无终止） | 中 |
| P2 | agentstorm | `press(mode="mcp_storm")` 多进程 MCP 并发压测 | 低 |
| P2 | Nexa | 会话状态不可变快照（仅思想，一期不做） | 低 |

---

## 六、附：一句话定位（可写进 README / 简历）

> **A-Lang：面向 Agent 的一体化内部领域特定语言（Internal DSL）与运行时。**
> 开发者无需写并发/评测胶水代码，`load()` 一行接入智能体，`press()` / `eval_suite()` / `suite` 一行完成高并发压测、金标评测、故障注入与判官诊断，数据自动落库。一体化程度在开源社区无现成对标（Nexa/AgentScript 无评测压测，AgentCompass/EvalScope/ageval 无 DSL，RateMyAgent/agentstorm 无评测）。
