# ALP、A2P、AER：给智能体评测划清三条边界——怎么问、过程怎么样、评测后怎么改

> 先说结论：评测智能体不是「问一句、打个分」就完了。它至少有三次交接：**怎么问、怎么答**，**长程运行中间发生了什么**，**评测完之后下一步改什么**。A-Lang 现在的答案是三份独立协议：**ALP 管问答面，A2P 管过程面，AER 管诊断面**。三份契约各管一段，可以单独实现，也可以连起来用。

之前写 A2P 时我一直在强调一句话：A2P 不是 SDK，也不是运行器。它只约定一份 JSON 状态报告，让外部 runner 把中断、恢复、步数预算、跨轮状态检查写清楚，`alang horizon` 就能直接读。

但写着写着发现，光说「A2P 管过程」还不够。**ALP、A2P、AER 三者到底谁管什么、谁不该管什么，必须一次讲清楚**，否则边界一乱，协议就会变成什么都往里塞的大筐。

---

## 一、为什么不能做一个「全能协议」

最直接的诱惑是：既然 ALP 已经管智能体接入了，那把它扩一扩，加上过程事件、加上评测报告、再加上架构优化建议，不就行了？

不行。这三个东西的**数据来源、产出时机、消费方**完全不同：

| 协议 | 回答的问题 | 什么时候产生 | 谁消费 |
|---|---|---|---|
| **ALP**（`alp/1`） | 智能体怎么被问、每轮怎么答 | 每轮问答 | 评测方：压测、套件评测、排行榜 |
| **A2P**（`a2p/1`） | 长程运行中间发生了什么 | 智能体运行过程中 | `alang horizon` / 长程可靠性体检 |
| **AER**（`aer/1`） | 评测结论是什么、下一步改什么 | 评测完成之后 | 人、下游编码智能体、报告系统 |

如果把优化建议放进 ALP 的每轮响应，单轮回答根本看不到跨题、跨版本的证据；如果把过程事件塞进 ALP 的响应字段，每次问答都要背着整条运行记录；如果让 A2P 去判对错，它就变成了裁判，不再是状态上报协议。

所以现在的边界是：

> **ALP 管问答面，A2P 管过程面，AER 管诊断面。**

---

## 二、ALP：怎么问、怎么答

ALP（`alp/1`）解决的是「异构智能体怎么统一接入评测」。它只有两个必需端点：`GET /manifest` 自描述，`POST /eval` 处理一次问答。

### 怎么问：自然语言和代码驱动走同一个入口

「用户用自然语言问」和「代码驱动评测」，区别只在发起方，不在协议：

- 人问：把问题放进 `question`，多轮时带上完整 `turns`；
- 代码问：脚本、CI、评测框架直接 POST `/eval`，或者用 `load_agent()` 把 ALP 端点变成一个可调用对象，再批量循环、并发压测。

ALP v1 的请求字段就是 `question` / `turns` / `session` / `trace_id`。题集怎么组织、断言怎么写、期望值是什么，属于 A-Lang 评测层，不属于 ALP 传输协议。

### 怎么答：ALP 是一份「单轮回答契约」

一次响应必须包含这些字段：

- 回答正文：`text`
- 行为判定：`decision`（`ANSWER` / `CLARIFY` / `ABSTAIN` / `REFUSE` / `ERROR`）
- 意图与安全：`intent`、`blocked`
- 证据与工具：`citations`、`tool_calls`
- 计量与错误：`latency_ms`、`usage`、`error`

这些字段已经够判分，也够做逐轮诊断：工具调没调、参数对不对、有没有引用、成本多少、是不是拒答或报错。

**但 ALP 响应里不放「架构优化建议」「模型选型建议」「路由建议」。** 原因很简单：单轮回答看不到全局统计，看不到跨题模式，也看不到和上一版的对比。把建议塞进 ALP，会让接入协议变成报告协议，破坏 v1 已经冻结的简洁边界。

---

## 三、A2P：中间过程，但不要上传全部日志

长程智能体最难的往往不是最后答得对不对，而是：

- 中途被打断过吗？
- 打断后恢复了吗？试了几次？
- 步数预算耗尽后是不是卡死了？
- 恢复后还记得之前做到哪一步吗？

以前要回答这些问题，评测方得去读每个框架的全量日志：LangGraph checkpoint、OpenAI Agents SDK trace、浏览器录屏、Shell 输出……接入成本高，格式不统一，还容易把业务数据整包搬出去。

A2P（`a2p/1`）的做法是：**只上报状态摘要，不上传完整轨迹。**

一条 A2P 报告必须包含：

- `protocol`: 固定 `"a2p/1"`
- `run_id`: 本次运行唯一 ID
- `status`: `completed` / `failed` / `interrupted` / `recovered` / `stalled` / `running`
- `outcome.passed`: 最终是否通过
- `lifecycle`: `steps`、`interrupted`、`recovered`、`recovery_attempts`、`step_budget_exceeded`
- `state_checks[]`: 跨轮或恢复后的状态检查

可选字段包括 `case_id`、`agent`、`interruptions`、`state_summary`、`events`、`metrics`、`artifacts`。其中 `events` 是过程事件节点（`seq` / `type` / `at` / `data`），`artifacts.trace_ref` 只是指向完整轨迹的**指针**，不要求内联内容。

### 三种输入格式，`horizon` 直接吃

```bash
# 单条 JSON 对象
alang a2p validate --input run-001.a2p.json

# 容器：{"protocol":"a2p/1","reports":[...]}
alang a2p validate --input runs.container.json

# JSONL：每行一条，推荐 runner 追加落盘
alang a2p validate --input runs.a2p.jsonl

# 校验通过后直接评估
alang horizon --input runs.a2p.jsonl --gate
```

`alang horizon` 会自动识别 `protocol: "a2p/1"`，映射成四个核心指标：中断后恢复率、跨轮状态保持率、平均恢复尝试次数、卡死率；没有证据的维度保持 `null`，不猜分。非法 A2P 报告会明确报错，不会被悄悄当成旧格式。

### 写报告也不难

```python
from alang.a2p import A2PRecorder

rec = A2PRecorder("run-001", case_id="L1", step_budget=20).start()
rec.step()
rec.interrupt("process_restart")
rec.recovery_attempt(ok=False)
rec.recovery_attempt(ok=True)
rec.resume()
rec.state_check("已选商品", True, observed="A-1002", expected="A-1002")
report = rec.finish(passed=True)
```

不想用记录器，也可以直接按规范手写 JSON——**协议不是 SDK，任何语言都能实现**。

### A2P 的边界也要说清楚

- 不控制智能体流程：A-Lang 不会通过 A2P 暂停、重启或重试智能体；
- 不替代 ALP 的每轮回答契约：ALP 管「这一轮答了什么」，A2P 管「整段运行怎么走到这一步」；
- 不判最终对错：`outcome.passed` 由外部 runner 或独立校验器写入；
- 当前只支持文件 / JSONL 输入，**还没有 HTTP `POST /state` 或 SSE 实时接收端**。以后补实时推送只是加传输通道，不改 `a2p/1` 报告结构。

---

## 四、AER：评测完给结论，别塞进 ALP

评测跑完之后，问题就变成了：**指标是什么、发现了什么、下一步改什么、怎么复跑验收？**

这正是 AER（`aer/1`）负责的事。它把评测结果落成一份自描述文件：

- `metrics[]`：各智能体指标（`score` / `pass_rate` / `p95_ms` / `error_rate` / `consistency` / `ece`）
- `findings[]`：跨智能体发现
- `improvements[]`：改进意见，每条带 `priority` / `title` / `evidence` / `action` / `expected`
- `reproduction`：复跑命令和必须复用的配置

例如现有的规则会给出：通过率低于 50% 时优先定位失败用例补引用依据、错误率超过 1% 时抓错误栈、一致性低于 0.95 时找抖动源、P95 延迟超过 200 ms 时找瓶颈阶段。

**为什么架构、模型、工具、路由建议不放进 ALP，而放进 AER？**

因为它们是「聚合诊断」，不是「单轮回答」。比如要判断一个智能体是不是在运行中「过拟合」，至少要看：

- ALP 的通过率、`pass@k`、拒答/澄清分布、`tool_calls`、`usage`、延迟；
- A2P 的步数、状态保持、恢复情况、预算耗尽；
- 再和基线版本对比，看规则/token 涨了以后指标有没有真的变好。

AER 的 `improvements[]` 正是承载这些建议的地方。三协议边界文档里给了一个扩展方向：后续给 `improvements[]` 增加可选的 `category`（`architecture` / `model` / `tool` / `routing` / `prompt_rules`），让每条建议都能明确归因。

这里要诚实说明：AER 目前已有基础规则建议，**分类扩展和「规则过拟合」诊断规则还没实现**，是下一步工作，不是已经完成的功能。

---

## 五、三协议连起来长什么样

```text
用户自然语言 / 代码驱动评测
        │
        ▼
ALP（怎么问：/eval 请求）
        │
        ▼
被测智能体执行
  ├─ 每轮回答 ─────────▶ ALP 响应（怎么答）
  └─ 中间状态/事件节点 ─▶ A2P 状态报告（过程面）
        │
        ▼
A-Lang 评测 / 聚合 / 对比
        │
        ▼
AER 评测单：metrics + findings + improvements + reproduction
        │
        ▼
人 / 下游编码智能体按建议修改 → 复跑验证
```

一句话：**ALP 让智能体可被统一提问与回答，A2P 让长程运行过程可被核对，AER 让评测结果可被交接与行动。**

---

## 六、这次同步与测试结果

这次同时把这套边界写进了仓库并同步了所有入口：

- 边界文档：`docs/PROTOCOL_BOUNDARIES.md`（包内副本 `alang/specs/PROTOCOL_BOUNDARIES.md`）
- A2P 规范：`docs/A2P_SPEC.md`、`alang/specs/A2P_SPEC.md`、`docs/A2P_STATE.schema.json`
- README、`docs/A_LANG_VISION.md`、`docs/PRODUCT_BRIEF_CN.md`、`CHANGELOG.md` 已同步
- 测试结果：
  - `tests/smoke_v52.py`：**50 项通过**（含三协议边界文档副本一致性校验）
  - 回归：`smoke_v17` / `smoke_v19`（ALP）、`smoke_v27` / `smoke_v32`（AER）、`smoke_v50` / `smoke_v51`（horizon / trace / 跨框架）全部通过

需要再次强调的边界：

- A2P 目前是**文件 / JSONL** 交付，不是实时推送服务；
- 真实长程 runner 还没有落地，目前 A2P 用构造样例与测试验证；
- AER 的 `category` 分类和过拟合规则还在规划中。

协议的价值不在「写一个很长的规范」，而在于让每一方只做自己该做的事：**接入方只实现问答接口，运行方只上报关键状态，评测方只产出可执行建议。** 三条边界清楚了，后面补实时接收端、接真实长程任务、写更多跨框架实测，才不会互相打架。

仓库：<https://github.com/tian77-jq/A-Lang>

相关文件：

- `docs/PROTOCOL_BOUNDARIES.md`
- `docs/ALP_SPEC.md`
- `docs/A2P_SPEC.md`
- `docs/AER_SPEC.md`
- `alang/a2p.py`
- `tests/smoke_v52.py`