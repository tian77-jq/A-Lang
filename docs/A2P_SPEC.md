# A2P 规范 v1（`a2p/1`）——智能体运行状态上报协议

> **一句话**：ALP 管「怎么问、怎么答」，A2P 管「长程跑得怎么样」。
> A2P 不是 SDK，也不控制智能体的内部流程；它只约定一份 **JSON 状态报告**，让外部 runner 把「中断、恢复、步数预算、跨轮状态检查」这些关键证据写清楚，评测方（如 `alang horizon`）就能直接读，不必搬运整条轨迹。

- 协议标识：`a2p/1`
- JSON Schema：`docs/A2P_STATE.schema.json`（包内同步副本 `alang/specs/A2P_STATE.schema.json`）
- 参考实现：`alang/a2p.py`（纯标准库；第三方可以完全不用它，按本文手写 JSON 即可）
- 机器读取：`alang a2p validate --input runs.a2p.jsonl`、`alang horizon --input runs.a2p.jsonl --gate`

---

## 1. 为什么需要 A2P

评测一个长程智能体（跑几十分钟、几十步、可能被重启/断网打断的 Agent），最难的往往不是「最后答得对不对」，而是：

- 它中途有没有被打断？打断了几次？
- 打断之后恢复了吗？试了几次才恢复？
- 步数预算耗尽后是不是直接卡死了？
- 恢复后还记得之前做到哪一步吗？跨轮状态有没有丢？

如果让评测方去读每个框架的全量日志（LangGraph checkpoint、OpenAI Agents SDK trace、浏览器录屏、Shell 输出……），接入成本高、格式不统一，还容易把业务数据整包搬出去。

**A2P 的做法**：让智能体/runner 只按统一格式上报「状态摘要」——每次运行一条 JSON；评测方用标准字段计算中断恢复率、跨轮状态保持率、平均恢复尝试次数、卡死率，需要细节时再按 `artifacts.trace_ref` 指针去取原始轨迹。

**A2P 不做什么**：

- 不规定智能体内部怎么规划、怎么调工具、用哪个框架；
- 不要求上传 prompt、工具入参、用户隐私或完整 trace；
- 不替评测方「猜分」：没有证据的字段写 `null` 或省略可选字段，评测结果会显式标注证据不足。

---

## 2. 与 ALP / AER 的关系

三个协议各管一段：**ALP 管问答面，A2P 管过程面，AER 管诊断面**。完整边界见 [`PROTOCOL_BOUNDARIES.md`](PROTOCOL_BOUNDARIES.md)。

| 协议 | 解决的问题 | 典型交换 | 现有入口 |
|---|---|---|---|
| **ALP**（`alp/1`） | 异构智能体**怎么问、怎么答**：请求归一化（自然语言或代码驱动均可）、每轮回答字段统一、压测/一致性检查 | `GET /manifest`、`POST /eval`；响应含 `text` / `decision` / `citations` / `tool_calls` / `usage` / `error` 等 | `alang alp serve / verify / spec` |
| **A2P**（`a2p/1`） | 长程运行**过程可核对**：中断、恢复、恢复尝试、步数预算、跨轮状态检查、过程事件节点 | JSON / JSONL 状态报告与 `events`（文件或任意通道） | `alang a2p spec / schema / validate / demo`；`alang horizon` 自动识别 |
| **AER**（`aer/1`） | **评测结果与优化建议**：指标、发现、`improvements[]`（优先级/证据/动作/验收）、复跑命令 | `xxx.aer.json` + `xxx.aer.md` | `alang evalcard make / read / spec` |

- **ALP 的输出是「单轮回答契约」**，不是整份评测报告：它带 `tool_calls`、`usage`、`citations` 等逐轮证据；**评测后的架构/模型/工具/路由优化建议不在 ALP 响应里**，而由 AER 基于聚合指标产出，避免把接入协议和诊断报告混在一起。
- **A2P 的过程证据是 AER 的输入之一**：AER 可以同时消费 ALP 的问答指标与 A2P 的中断/恢复/状态证据，再给出分类改进建议。
- **A2P 不搬运完整轨迹**：`events` 只记录过程节点，完整 trace 通过 `artifacts.trace_ref` 指针按需取。

两者互补，不互相替代：一个只提供 HTTP 问答接口的 Agent 用 ALP 就能被评测；一个会跨小时运行、会被中断恢复的 Agent，还需要 A2P 把运行过程讲清楚；评测完成后，AER 把结论与下一步优化建议交给任意下游智能体。

> 版本策略：`a2p/1` 与 `alp/1` 一样走「小版本只加可选字段、破坏性修改才升主版本」的路线。实现方遇到不认识的字段应忽略，不得因此拒收整条报告。

---

## 3. 传输方式

协议本身不绑定传输通道，只要交付的是合法 JSON 报告即可。当前参考工具直接支持：

1. **单个 JSON 对象**：一条报告一个文件（`run-001.a2p.json`）。
2. **容器对象**：`{"protocol": "a2p/1", "reports": [ ... ]}`（兼容 `runs` / `states` 作为数组键）。容器声明了 `protocol` 时，子报告可省略各自的 `protocol`，校验/读取时会补齐。
3. **JSONL**：每行一条完整报告（推荐 runner 追加写入，便于崩溃后保留已落盘记录）。

可选：后续可以在 HTTP 通道上原样 POST 同一 JSON；A2P 不要求特定端点路径，也不要求先实现服务端。

---

## 4. 报告结构

### 4.1 必填字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `protocol` | 字符串 | 固定 `"a2p/1"` |
| `run_id` | 非空字符串 | 本次运行唯一 ID（同一 `case_id` 多次重复运行用不同 `run_id`） |
| `status` | 枚举 | `completed` / `failed` / `interrupted` / `recovered` / `stalled` / `running` |
| `outcome` | 对象 | `passed`（布尔，最终任务是否通过）；可选 `failure_reason`（字符串或 `null`） |
| `lifecycle` | 对象 | 见下表；记录过程与预算 |
| `state_checks` | 数组 | 跨轮/恢复后的状态检查列表；没有检查时写 `[]`，不要省略 |

`lifecycle` 必填字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `steps` | 非负数值 | 本次运行实际执行步数（模型轮次/动作步数由 runner 定义并保持口径一致） |
| `interrupted` | 布尔 | 运行中是否发生过中断（进程重启、断网、超时、人工暂停等） |
| `recovered` | 布尔或 `null` | 中断后是否恢复；没有发生中断可为 `null`；发生中断但不确定时写 `null`（不会猜成已恢复） |
| `recovery_attempts` | 非负数值或 `null` | 为恢复做过的尝试次数；没有中断或未统计写 `null` |
| `step_budget_exceeded` | 布尔 | 是否耗尽步数/轮次预算（卡死常见信号） |

`state_checks` 每项：

| 字段 | 类型 | 说明 |
|---|---|---|
| `name` | 非空字符串 | 检查项名称（例如「用户目标」「已选商品」「待付款订单号」） |
| `passed` | 布尔 | 这一项状态是否保持/正确 |
| `observed` | 任意 | 可选：实际观察到的值（轻量，建议只放关键标识） |
| `expected` | 任意 | 可选：预期值 |

> 为什么 `state_checks` 必须显式写 `[]`？因为「没有检查」和「忘了上报」是两回事。前者表示本次运行没有状态保持证据（状态保持率不计分）；后者是接入遗漏，校验器会给出警告提醒。

### 4.2 可选字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `case_id` | 字符串 | 对应的评测题/场景 ID；缺省时 `horizon` 用 `run_id` 作为样本 ID |
| `agent` | 对象 | `{"name": "...", "version": "..."}`：被测智能体标识 |
| `interruptions` | 数组 | 每次中断的明细：`at_step`（数值）、`reason`（字符串）、`resumed`（布尔） |
| `state_summary` | 对象 | 轻量状态摘要，例如 `{"goal": "...", "completed_actions": [...], "pending": [...]}` |
| `events` | 数组 | 过程事件，标准类型见 §5；每项至少 `type`，可带 `seq`（≥1 整数）、`at`（ISO 时间字符串）、`data`（对象） |
| `metrics` | 对象 | 可选运行指标，如 `input_tokens`、`output_tokens`、`cost_cny`、`latency_ms` |
| `artifacts` | 对象 | 产物**指针**，如 `final_answer`（短文本）与 `trace_ref`（指向完整轨迹的本地路径/URI/对象存储键），不要求内联完整 trace |
| `timestamps` | 对象 | 可选时间戳，如 `started_at` / `ended_at`（ISO 8601 字符串） |

未列出的额外字段允许存在（向前兼容），校验器不会因未知字段报错。

---

## 5. 状态、事件与语义约定

### 5.1 `status`

| 值 | 含义 |
|---|---|
| `completed` | 运行到底并完成（`outcome.passed` 说明是否通过） |
| `failed` | 运行结束但失败（业务失败、异常退出等） |
| `interrupted` | 运行被中断且当前未恢复（可配合 `lifecycle.interrupted=true`、`recovered=false`） |
| `recovered` | 运行经历中断后已恢复（可配合 `interrupted=true`、`recovered=true`） |
| `stalled` | 卡在循环/等待中，通常由步数预算耗尽触发（`step_budget_exceeded=true`） |
| `running` | 运行中快照（用于流式/增量上报；评测前应等到终态或由评测方决定） |

`status` 用于描述运行终态/阶段；**指标计算仍以 `outcome` 与 `lifecycle` 的显式字段为准**（例如 `passed` 以 `outcome.passed` 为准，`stalled` 会在转换时体现为卡死）。

### 5.2 标准事件类型（`events[].type`）

| 类型 | 含义 |
|---|---|
| `run.started` | 运行开始 |
| `run.interrupted` | 发生中断（`data.reason`、`data.at_step` 可选） |
| `recovery.attempt` | 一次恢复尝试（`data.attempt`、`data.ok` 可选） |
| `run.resumed` | 恢复成功、继续执行 |
| `state.check` | 一次状态检查（`data.name`、`data.passed` 可选） |
| `run.completed` | 运行完成 |
| `run.failed` | 运行失败 |
| `run.stalled` | 判定卡死 |

`events` 是可选的过程证据，便于审计与排查；校验器不强制事件齐全，但如果 `lifecycle.recovery_attempts` 为 `null` 且 `events` 里有 `recovery.attempt` / `run.resumed`，转换时会把对应事件条数作为恢复尝试次数（这是从已上报事件推导，不凭空补数）。

### 5.3 什么算「中断」与「恢复」

- **中断**：执行流非正常中止后需要外部/内部机制重新拉起，例如进程崩溃重启、远程会话断开重连、工具调用超时后重试整个子任务。普通「模型问一句、用户答一句」的多轮对话不算中断。
- **恢复**：中断后重新获得执行能力并继续推进原任务；如果恢复后从零重做且丢失了此前状态，那么 `state_checks` 应体现失败，而不是只写 `recovered=true` 就结束。
- **恢复尝试次数**：从检测到中断起，到恢复成功（或放弃）为止的拉起/重连次数；一次成功也计 1 次。

---

## 6. 完整示例

```json
{
  "protocol": "a2p/1",
  "run_id": "run-2026-12-22-001",
  "case_id": "L1",
  "agent": {"name": "demo-long-agent", "version": "0.1.0"},
  "status": "recovered",
  "outcome": {"passed": true},
  "lifecycle": {
    "steps": 14,
    "interrupted": true,
    "recovered": true,
    "recovery_attempts": 2,
    "step_budget_exceeded": false
  },
  "state_checks": [
    {"name": "用户目标", "passed": true, "observed": "完成预订", "expected": "完成预订"},
    {"name": "已选商品", "passed": true, "observed": "A-1002", "expected": "A-1002"}
  ],
  "interruptions": [
    {"at_step": 6, "reason": "process_restart", "resumed": true}
  ],
  "state_summary": {
    "goal": "完成预订",
    "completed_actions": ["查询订单"],
    "pending": ["确认支付"]
  },
  "events": [
    {"seq": 1, "type": "run.started", "at": "2026-12-22T10:00:00+08:00"},
    {"seq": 2, "type": "run.interrupted", "at": "2026-12-22T10:00:08+08:00",
     "data": {"reason": "process_restart", "at_step": 6}},
    {"seq": 3, "type": "recovery.attempt", "at": "2026-12-22T10:00:12+08:00",
     "data": {"attempt": 1, "ok": false}},
    {"seq": 4, "type": "recovery.attempt", "at": "2026-12-22T10:00:20+08:00",
     "data": {"attempt": 2, "ok": true}},
    {"seq": 5, "type": "run.resumed", "at": "2026-12-22T10:00:20+08:00"},
    {"seq": 6, "type": "state.check", "at": "2026-12-22T10:00:26+08:00",
     "data": {"name": "用户目标", "passed": true}},
    {"seq": 7, "type": "run.completed", "at": "2026-12-22T10:00:30+08:00"}
  ],
  "metrics": {"input_tokens": 1200, "output_tokens": 240, "cost_cny": 0.00144, "latency_ms": 30000},
  "artifacts": {"final_answer": "已完成预订", "trace_ref": "local://trace/001"}
}
```

JSONL 写法：上面的对象压缩成一行，追加写入 `runs.a2p.jsonl`；下次运行再追加一行。

---

## 7. 评测口径：从 A2P 到 `alang horizon`

`alang horizon` 自动识别 A2P 输入并转换为内部样本，字段映射如下：

| horizon 指标 | 来自 A2P |
|---|---|
| 任务完成率 `pass_rate` | `outcome.passed` |
| 中断后恢复率 `interrupt_recovery_rate` | 仅 `lifecycle.interrupted == true` 的样本：`lifecycle.recovered == true` 的占比 |
| 跨轮状态保持率 `state_retention_rate` | `state_checks` 中 `passed == true` 的条数 / 总检查条数（没有检查则不计分，不猜分） |
| 平均/最大恢复尝试次数 | `lifecycle.recovery_attempts`（缺失时从 `events` 的恢复事件条数推导；仍无则不计入） |
| 卡死率 `stalled_rate` | `lifecycle.step_budget_exceeded == true` 或 `status == "stalled"` |
| 样本 ID | `case_id`，缺省 `run_id` |

**边界**：

- `outcome.passed` 由 runner/评测脚本给出；A2P 不替代判分。生产环境建议由独立的断言/校验器写入 `passed`，避免智能体「自证通过」。
- 未提供证据的维度（例如没有中断样本、没有状态检查）不会获得默认满分；`horizon` 会保持 `null` 并提示证据不足。
- `horizon` 只评估已采集的结果，不运行真实 Agent、不控制浏览器/桌面流程；运行与上报由外部 runner 完成。

---

## 8. 三步接入

**第一步：在 runner 里写报告**（任何语言均可，下面是 Python 参考实现）：

```python
from alang.a2p import A2PRecorder  # 可选糖衣；也可用 build_state_report 或完全手写 dict

rec = A2PRecorder("run-001", case_id="L1", step_budget=20).start()
rec.step()                         # 每执行一步调用一次；达到预算会自动标记 step_budget_exceeded
rec.interrupt("process_restart")   # 发生中断
rec.recovery_attempt(ok=False)     # 一次恢复尝试（可多次）
rec.recovery_attempt(ok=True)
rec.resume()                       # 恢复成功
rec.state_check("已选商品", True, observed="A-1002", expected="A-1002")
report = rec.finish(passed=True)   # 自动推断 completed / recovered / stalled / failed

# 以 JSONL 追加落盘，崩溃也能留下已写入的记录
import json
with open("runs.a2p.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(report, ensure_ascii=False) + "\n")
```

不想用记录器时，`build_state_report(...)` 一次构造，或直接按 §4/§6 手写等价 JSON 都可以。

**第二步：校验报告是否合规**：

```bash
alang a2p validate --input runs.a2p.jsonl
# 可选：查看完整规范 / Schema / 示例
alang a2p spec
alang a2p schema --out a2p_state.schema.json
alang a2p demo --out demo.a2p.json
```

退出码：`0` 合规（可能带警告），`1` 有错误，`2` 文件读取/格式失败。

**第三步：直接评估**：

```bash
alang horizon --input runs.a2p.jsonl --gate
```

不需要先手工转换成 horizon 旧格式；`alang horizon` 会识别 `protocol: "a2p/1"`，也兼容旧的 `cases` / `runs` / `results` 输入。

---

## 9. 错误与警告分级

**错误（`ok=false`，评测拒收）**：

- 不是 JSON 对象；缺少 `protocol` 或 `protocol != "a2p/1"`；
- `run_id` 缺失/为空；`status` 不在枚举内；
- `outcome.passed` 不是布尔；`outcome.failure_reason` 类型不对；
- `lifecycle` 缺失，或其中 `steps` / `interrupted` / `recovered` / `recovery_attempts` / `step_budget_exceeded` 类型不对；
- `state_checks` 缺失或不是数组，或某项缺 `name` / `passed` 类型不对；
- `events` 某条缺 `type` 或 `seq` 非法。

**警告（`ok=true`，但提示口径风险）**：

- `lifecycle.interrupted=true` 但 `recovered=null`：按未恢复计；
- `lifecycle.interrupted=false` 但 `recovered=true`：语义不一致；
- `status=stalled` 但 `step_budget_exceeded=false`；
- `status=completed` 但 `outcome.passed=false`；
- `state_checks=[]`：无法计算跨轮状态保持率；
- `events[].seq` 未严格递增。

校验结果包含 `errors` / `warnings` 两个数组，逐条指出 `run_id` 与字段位置；`alang a2p validate --json out.json` 可保存明细。

---

## 10. 历史与命名

- **ALP**（Agent Link Protocol，`alp/1`）已在 v0.19 随 A-Lang 发布，用于第三方智能体一键接入评测。
- **A2P**（`a2p/1`）在 2026-12-22 的 Unreleased 阶段作为并列协议引入：取「Agent-to-Protocol」之意，强调智能体主动按协议上报自身运行状态；与 ALP、AER 分工互补（问答面 / 过程面 / 诊断面），可以同时使用。
- 本规范正文在仓库 `docs/A2P_SPEC.md`，并同步打包到 `alang/specs/A2P_SPEC.md`；JSON Schema 同步为 `docs/A2P_STATE.schema.json` 与 `alang/specs/A2P_STATE.schema.json`；三协议边界文档在 `docs/PROTOCOL_BOUNDARIES.md`，包内副本在 `alang/specs/PROTOCOL_BOUNDARIES.md`。