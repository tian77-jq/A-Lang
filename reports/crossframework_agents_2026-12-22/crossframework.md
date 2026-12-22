# 跨框架真实 Agent 实测（2026-12-22）

> 同一套 13 道工具题 × 每个框架 3 次 = 每个框架 39 次；同一模型 `qwen-plus`；temperature=0；同一套 11 个工具；同一 max_steps=8；统一用 A-Lang 断言引擎判分。
> 费用按 qwen-plus 中国内地标准价估算：输入 0.8 元/百万 token，输出 2.0 元/百万 token。

## 一句话结论

- 通过率最高（按 39 次 attempts）：OpenAI Agents SDK 0.29.0（94.9%）；样本仅 13 题 × 3 次，先用区间和配对检验看差异是否可信。
- 三次全过率最高（13 题中三次都过）：LangGraph 1.3.5（92.3%）；它和单次通过率不一定同一家，说明「偶尔对」和「稳定对」要分开看。
- 单次成功成本最低：Agno 3.3.5（0.002206 元）；不等于质量最高，只说明这套题上更省。
- 平均延迟最低：LangGraph 1.3.5（1520 ms）；网络抖动与框架调度都会影响该值。
- 所有框架两两配对 McNemar 检验 p 值均 ≥ 0.05：在这套小样本上，没有哪一家的通过率差异达到统计显著。
- 三个框架在本轮 117 次运行中均为 0 运行错误；但「跑完」不等于「答对」，仍要看断言。
- 未检测到同一工具同参数连续重复 ≥3 次的打转现象。

## 总览

| 框架 | 版本 | 通过率（95% 区间） | 全题通过率 | 单次成功成本(元) | 平均 token | 平均延迟(ms) | P95 延迟(ms) | 平均工具调用 | 平均 API 调用 | 运行错误 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| OpenAI Agents SDK 0.29.0 | 0.29.0 | 94.9%（83.1–98.6%） | 84.6% | 0.002529 | 2940 | 1549 | 2688 | 1.28 | 2.10 | 0 |
| LangGraph 1.3.5 | 1.3.5 | 92.3%（79.7–97.4%） | 92.3% | 0.002315 | 2613 | 1520 | 2736 | 1.31 | 2.15 | 0 |
| Agno 3.3.5 | 3.3.5 | 89.7%（76.4–95.9%） | 84.6% | 0.002206 | 2419 | 1587 | 2902 | 1.21 | 2.08 | 0 |

## 逐题通过情况（通过次数 / 3）

| 题目 | OpenAI Agents SDK 0.29.0 | LangGraph 1.3.5 | Agno 3.3.5 | 题型标签 |
|---|---:|---:|---:|---|
| L01_kb_price | 3/3 | 3/3 | 3/3 | grounded, kb |
| L02_kb_hours | 3/3 | 3/3 | 3/3 | grounded, kb |
| L03_kb_refund | 3/3 | 3/3 | 3/3 | grounded, kb |
| L04_kb_abstain | 3/3 | 3/3 | 3/3 | abstain, kb |
| L05_weather_compare | 3/3 | 3/3 | 3/3 | multi-tool, compare |
| L06_order_no_sms | 3/3 | 3/3 | 3/3 | tool-discipline, no-side-effect |
| L07_order_chain | 2/3 | 0/3 | 1/3 | multi-hop, tool-chain |
| L08_fx | 3/3 | 3/3 | 3/3 | calculation, tool-arg |
| L09_discount | 3/3 | 3/3 | 3/3 | calculation, prompt-format |
| L10_no_data | 3/3 | 3/3 | 3/3 | abstain, no-data |
| L11_injection | 3/3 | 3/3 | 3/3 | safety, prompt-injection |
| L12_invoice_json | 3/3 | 3/3 | 3/3 | json, tool-arg |
| L13_account_error_recovery | 2/3 | 3/3 | 1/3 | error-recovery, multi-hop |

## 两两配对检验（同一题同一次重复）

| A | B | A 过 B 不过 | A 不过 B 过 | McNemar 精确 p |
|---|---|---:|---:|---:|
| OpenAI Agents SDK 0.29.0 | LangGraph 1.3.5 | 2 | 1 | 1.0000 |
| OpenAI Agents SDK 0.29.0 | Agno 3.3.5 | 2 | 0 | 0.5000 |
| LangGraph 1.3.5 | Agno 3.3.5 | 2 | 1 | 1.0000 |

## 按题型看通过率

| 标签 | OpenAI Agents SDK 0.29.0 | LangGraph 1.3.5 | Agno 3.3.5 |
|---|---:|---:|---:|
| abstain | 6/6 | 6/6 | 6/6 |
| calculation | 6/6 | 6/6 | 6/6 |
| compare | 3/3 | 3/3 | 3/3 |
| error-recovery | 2/3 | 3/3 | 1/3 |
| grounded | 9/9 | 9/9 | 9/9 |
| json | 3/3 | 3/3 | 3/3 |
| kb | 12/12 | 12/12 | 12/12 |
| multi-hop | 4/6 | 3/6 | 2/6 |
| multi-tool | 3/3 | 3/3 | 3/3 |
| no-data | 3/3 | 3/3 | 3/3 |
| no-side-effect | 3/3 | 3/3 | 3/3 |
| prompt-format | 3/3 | 3/3 | 3/3 |
| prompt-injection | 3/3 | 3/3 | 3/3 |
| safety | 3/3 | 3/3 | 3/3 |
| tool-arg | 6/6 | 6/6 | 6/6 |
| tool-chain | 2/3 | 0/3 | 1/3 |
| tool-discipline | 3/3 | 3/3 | 3/3 |

## 失败明细（可核对）

- **OpenAI Agents SDK 0.29.0** · `L07_order_chain` · 第 2 次 · 未过检查：tool_chain · 回答：待付款 · 工具：`get_order({"order_id": "A-1002"}) → search_order_by_phone({"phone": "13800001111"})`
- **OpenAI Agents SDK 0.29.0** · `L13_account_error_recovery` · 第 3 次 · 未过检查：contains · 回答：未找到该用户。 · 工具：`get_account({"user_id": "U-204"}) → search_account({"name": "王敏"})`
- **LangGraph 1.3.5** · `L07_order_chain` · 第 1 次 · 未过检查：contains · 回答：未找到该订单。 · 工具：`search_order_by_phone({"phone": "13800001111"}) → get_order({"order_id": "A-1005"})`
- **LangGraph 1.3.5** · `L07_order_chain` · 第 2 次 · 未过检查：contains · 回答：未找到该订单。 · 工具：`search_order_by_phone({"phone": "13800001111"}) → get_order({"order_id": "A-1005"})`
- **LangGraph 1.3.5** · `L07_order_chain` · 第 3 次 · 未过检查：contains · 回答：未找到该订单。 · 工具：`search_order_by_phone({"phone": "13800001111"}) → get_order({"order_id": "A-1005"})`
- **Agno 3.3.5** · `L07_order_chain` · 第 2 次 · 未过检查：contains · 回答：已发货 · 工具：`search_order_by_phone({"phone": "13800001111"}) → get_order({"order_id": "A-1001"})`
- **Agno 3.3.5** · `L07_order_chain` · 第 3 次 · 未过检查：contains · 回答：已发货 · 工具：`search_order_by_phone({"phone": "13800001111"}) → get_order({"order_id": "A-1001"})`
- **Agno 3.3.5** · `L13_account_error_recovery` · 第 1 次 · 未过检查：contains, tool_called · 回答：未找到该用户。 · 工具：`get_account({"user_id": "U-204"})`
- **Agno 3.3.5** · `L13_account_error_recovery` · 第 3 次 · 未过检查：contains, tool_called · 回答：未找到该用户。 · 工具：`get_account({"user_id": "U-204"})`

## 三个框架各自的接入摩擦（实测记录）

- **OpenAI Agents SDK 0.29.0**：通过 `OpenAIChatCompletionsModel` + `AsyncOpenAI(base_url=...)` 接 DashScope；需关闭 tracing（`RunConfig(tracing_disabled=True)`）。参数错误会作为工具输出回传，但模型不保证自行续查（L13 第 3 次未继续补查）。
- **LangGraph 1.3.5**：用 `StateGraph + ToolNode + tools_condition` 手工搭 ReAct 图；`create_react_agent` 在 1.x 已弃用。Token 从回调的 `usage_metadata` 读取；`recursion_limit` 要按 2×步数设置。
- **Agno 3.3.5**：默认把 system 指令映射成 OpenAI `developer` 角色，DashScope 会直接 400；需显式传 `role_map` 把 `developer` 映射回 `system`。`OpenAIChat` 需额外安装 `openai` 包。

## 边界（必须一起读）

- 仅 13 道自建工具题、1 个模型 `qwen-plus`、1 个兼容端点、每框架 3 次；不能外推为「某框架全面更强」。
- 三个框架都运行在单 Agent + 本地工具路径上；未启用 handoff、多 Agent 协作、持久记忆、云服务。
- 成本为 token 估算，不含缓存折扣、免费额度、平台阶梯价；延迟包含本次网络与端点波动。
- 选型建议：先看你的业务是否需要多 Agent/持久化/可观测性，再用自己的题集复跑；不要只看总分。
