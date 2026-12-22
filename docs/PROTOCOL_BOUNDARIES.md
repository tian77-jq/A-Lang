# A-Lang 协议边界：ALP / A2P / AER

> **一句话：ALP 管问答面，A2P 管过程面，AER 管诊断面。**
> 三个协议是三份独立契约，不是一个大而全的协议拆成三段；第三方可以只实现其中任意一个。

---

## 1. 一张表看清边界

| 维度 | ALP（`alp/1`） | A2P（`a2p/1`） | AER（`aer/1`） |
|---|---|---|---|
| 回答的问题 | 智能体**怎么被问、怎么答** | 长程运行**中间发生了什么** | 评测完**结论是什么、下一步改什么** |
| 所处阶段 | 评测接入 + 每轮问答 | 智能体运行过程 | 评测完成后的结果交接 |
| 交换物 | HTTP `GET /manifest`、`POST /eval` | A2P 状态报告 JSON / JSONL（含 `events`） | `.aer.json` + `.aer.md` |
| 核心内容 | 请求：`question` / `turns` / `session` / `trace_id`；响应：`text` / `decision` / `intent` / `blocked` / `citations` / `tool_calls` / `latency_ms` / `usage` / `error` | `status`、`outcome`、`lifecycle`（步数/中断/恢复/恢复尝试/预算耗尽）、`state_checks`、`events`、可选 `metrics` / `artifacts` | `metrics[]`、`findings[]`、`improvements[]`（`priority` / `title` / `evidence` / `action` / `expected`）、`reproduction` |
| 谁消费 | 评测方：`load_agent()`、`press`、`compare`、`evaluate_suite`、`leaderboard` | `alang horizon`（自动识别 `protocol="a2p/1"`） | 人、下游编码智能体、报告系统 |
| 现有入口 | `alang alp serve / verify / spec` | `alang a2p spec / schema / validate / demo`；`alang horizon --input ...` | `alang evalcard make / read / spec` |
| 不负责 | 不判对错、不改智能体内部、不出全局优化建议、不要求上传全量 trace | 不控制智能体流程、不替代最终回答契约、不判分、不内联完整轨迹 | 不直接调用被测智能体、不自动改代码；每条建议必须复跑验证 |

---

## 2. ALP：问答面（怎么问、怎么答）

### 2.1 怎么问：自然语言和代码驱动都走同一个入口

「用户用自然语言问」和「代码驱动评测」的区别在**发起方**，不在协议：

| 驱动方式 | 实际做法 | 协议字段 |
|---|---|---|
| 自然语言单轮/多轮 | 评测方把用户问题放进 `question`，多轮时带上完整 `turns` | `question`、`turns`、`session`、`trace_id` |
| 代码驱动 | 脚本 / CI / 评测框架直接构造 HTTP 请求，或用 `load_agent()` 把 ALP 端点变成可调用的 `Agent` | 同上；代码可以批量循环、并发压测、按断言判分 |

边界说明：

- **ALP v1 的请求字段只有 `question` / `turns` / `session` / `trace_id`**。它不规定代码怎么写、题集怎么组织；套件、断言、期望值属于 A-Lang 的评测层（`suite.json` / `eval`），不属于 ALP 传输协议。
- 如果未来要支持结构化任务、附件、图像输入等，应作为**可选扩展字段**加入 ALP（v1 兼容规则），不能悄悄改变现有字段语义。

### 2.2 怎么答：ALP 负责「单轮回答契约」

ALP 管的是**每一轮问答返回什么结构**，不是整场评测报告：

- 回答正文：`text`
- 行为判定：`decision`（`ANSWER` / `CLARIFY` / `ABSTAIN` / `REFUSE` / `ERROR`）
- 意图与安全：`intent`、`blocked`
- 证据与工具：`citations`、`tool_calls`
- 计量与错误：`latency_ms`、`usage`、`error`

这些字段既支撑判分，也支撑后续诊断（例如工具链传参错、无效调用、拒答异常、成本偏高）。但 **ALP 响应里不放「架构优化建议」「模型选型建议」「路由建议」**：单轮回答看不到全局统计，也看不到跨题模式；把建议塞进 ALP 会让接入协议变成报告协议，破坏 v1 的简洁与冻结边界。

---

## 3. A2P：过程面（中间状态与事件节点）

### 3.1 A2P 管什么

A2P 把「长程运行中间发生了什么」写成可校验、可汇总的结构化证据：

- 运行级：`run_id` / `case_id` / `agent` / `status`
- 结果级：`outcome.passed`（由 runner 或独立校验器写入，不是 A2P 判的）
- 生命周期：`steps`、`interrupted`、`recovered`、`recovery_attempts`、`step_budget_exceeded`
- 跨轮状态：`state_checks[]`（`name` / `passed` / 可选 `observed` / `expected`）
- 过程事件：`events[]`（`seq` / `type` / `at` / `data`）
- 轻量指标与指针：`metrics`、`state_summary`、`artifacts`（如 `trace_ref`）

### 3.2 A2P 不管什么

- **不控制流程**：A-Lang 不会通过 A2P 去暂停、重试、重启智能体；它只接收状态证据。
- **不替代 ALP 回答契约**：ALP 负责「这一轮答了什么」，A2P 负责「整段运行怎么走到这一步」；两者可同时使用。
- **不要求搬运全量日志**：事件只记过程节点；详细 trace、截图、DOM、prompt 全文放在 `artifacts` 指针后面按需取。
- **不判最终对错**：`outcome.passed` 由外部 runner / 断言校验器写入；A2P 只保证字段可核对。

### 3.3 当前实现边界

- `a2p/1` 已实现：单条 JSON、`{"protocol":"a2p/1","reports":[...]}` 容器、JSONL；`alang a2p validate`、`alang horizon --input` 自动识别。
- **实时推送尚未实现**：当前 `events` 是报告内的事件序列，落盘后用文件/JSONL 交付；还没有 `POST /state`、SSE 或 WebSocket 的实时接收端。若后续要「每一轮实时上报」，可以只增加传输通道，不改动 `a2p/1` 报告结构。

---

## 4. AER：诊断面（评测结论与优化建议）

### 4.1 为什么建议归属 AER 而不是 ALP

评测后的建议（架构优化、模型选择、工具调用、路由策略等）依赖的是**跨题、跨轮、跨版本的聚合证据**：

- 不只来自 `alp/1` 的每轮回答与 `usage`/`tool_calls`，还来自 A2P 的过程证据（步数、中断恢复、状态保持）；
- 需要和基线版本对比，才能判断是改进还是回退；
- 需要可执行的验收条件，改完必须复跑验证。

这正是 `aer/1` 的职责：`metrics[]` 记录现状，`findings[]` 记录诊断，`improvements[]` 把建议写成 `priority / title / evidence / action / expected`，`reproduction` 给出复跑命令。

### 4.2 已有能力与建议扩展方向

AER 当前已实现的基础规则（来自 `alang/eval_record.py`）：

- `pass_rate < 50%` → P0：定位失败用例，补答案依据/引用来源
- `50% ≤ pass_rate < 90%` → P1：逐题看失败断言，修最高频失败类型
- `error_rate > 1%` → 抓错误栈修超时/异常
- `consistency < 0.95` → 定位抖动源（温度/随机种子/外部依赖）
- `ece > 0.1` → 对齐置信度语义
- `p95_ms > 200` → 定位 P95 瓶颈

面向「架构 / 模型 / 工具 / 路由」的更细建议，建议在 AER 的 `improvements[]` 里增补可选分类字段（向后兼容），而不是改造 ALP：

| 建议类别 | 典型触发证据 | 建议动作方向 |
|---|---|---|
| `architecture` | 规则越加越多但通过率平台/下降、状态恢复失败、死循环/预算耗尽 | 精简规则与提示、拆分职责、把硬约束下沉到代码/校验器、增加状态检查点 |
| `model` | 同题下大模型与小模型通过率接近但成本/延迟差数倍 | 按任务难度分级选型、调整上下文预算、温度与最大步数 |
| `tool` | `tool_calls` 中参数错、工具报错后不续查、无效 ID 猜测 | 收紧工具 schema 与描述、失败时强制查证、补工具重试/回退策略 |
| `routing` | 意图/路由误判、简单题走重流程、复杂题被短路 | 调整路由规则/阈值、加兜底与澄清分支 |
| `prompt_rules` | 规则数量与 token 持续上涨但 pass@1/pass^k 无提升、拒答/澄清率异常升高 | 合并冲突规则、删除无效规则、用评测回归门禁防「规则过拟合」 |

### 4.3 与「智能体运行中的过拟合」的关系

「过拟合」类问题需要同时看**回答结果**和**运行过程**，所以它天然是 AER 的诊断对象、而不是 ALP 或 A2P 单方面能下的结论：

- 从 ALP 得到：`pass_rate`、`pass@k`、`decision` 分布（拒答/澄清是否变多）、`tool_calls`、`usage`、`latency_ms`；
- 从 A2P 得到：步数是否持续上涨、状态检查是否保持、恢复是否变差、预算是否频繁耗尽；
- AER 汇总后给出「是否过拟合、可能是哪一层、下一步改什么、怎么复跑验收」。

---

## 5. 一条完整链路

```text
用户自然语言 / 代码驱动评测
        │
        ▼
ALP（怎么问：/eval 请求 question/turns/session/trace_id）
        │
        ▼
被测智能体执行 ──────────────────────────────┐
        │                                      │
        │ 每轮最终回答                          │ 过程状态/事件节点
        ▼                                      ▼
ALP 响应                                  A2P 状态报告（a2p/1）
(text/decision/citations/tool_calls/      (status/lifecycle/state_checks/
 usage/error/latency_ms)                   events/metrics/artifacts)
        │                                      │
        └──────────────┬───────────────────────┘
                       ▼
            A-Lang 评测 / 聚合 / 对比
                       │
                       ▼
            AER 评测单（aer/1）：metrics / findings / improvements / reproduction
                       │
                       ▼
            人 / 下游编码智能体按建议修改 → 复跑验证
```

---

## 6. 现状与下一步（诚实边界）

| 项 | 现状 |
|---|---|
| ALP `alp/1` | 已实现并冻结：`alp serve / verify / spec`，12 项一致性检查 |
| A2P `a2p/1` | 已实现：规范、JSON Schema、构造器/记录器、校验器、`horizon` 自动识别；仅文件/JSONL 输入，无 HTTP/SSE 实时端点 |
| AER `aer/1` | 已实现：`evalcard make / read / spec` 与基础规则建议；尚无独立的 `architecture/model/tool/routing/prompt_rules` 分类与过拟合规则（需补） |
| 真实长程 runner | 尚未落地：当前 A2P 用合成示例/测试验证，真实桌面/浏览器长程任务需要外部 runner 按 `a2p/1` 上报 |

下一步优先级建议：

1. 给 A2P 增加可选 HTTP 接收端（如 `POST /state` / SSE），作为传输扩展，不改 `a2p/1` 报告 schema；
2. 给 AER 的 `improvements[]` 增加可选 `category` / `rule_id` / `verify`，把「规则过拟合」等诊断规则做成可复跑的证据链；
3. 找一个真实长程任务，外部 runner 实际产出 `runs.a2p.jsonl`，跑通「ALP 每轮 + A2P 过程 + AER 建议」完整链路。