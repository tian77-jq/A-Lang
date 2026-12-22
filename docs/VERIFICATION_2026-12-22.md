# 实测补记：价格在线抓取 + 真实 trace 接入（2026-12-22）

这两项是前一篇《ALP、A2P、AER：给智能体评测划清三条边界》里明确标注「仍待验证」的内容。本文只记录真实跑过的结果，不把「有适配器/有解析器」说成「已经在线跑通」。

## 一、官方模型价格在线抓取

### 脚本与定时任务

- 脚本：`scripts/update_pricing.py`、`alang/pricing_store.py`、`alang/pricing_catalog.json`
- 一键包装：`scripts/run_pricing_update.cmd`
- 定时任务：Windows 计划任务 `A-Lang Pricing Sync`（每日 09:00；`scripts/install_pricing_task.ps1` 可重装）
- 日志：`reports/pricing_update.log`

### 已跑通的部分（Anthropic 官方公开价页）

直接请求官方定价页解析（`https://claude.com/pricing`，无需登录）：

- 解析到 **17 个 Claude 模型**；
- 本次更新：新增 15 个目录中没有的型号（Fable / Opus / Sonnet / Haiku 各代），补充 `claude-sonnet-5.6` 的缓存命中价，`claude-opus-5.6` 价格核对未变；
- 核对值（USD / 百万 token）：

| 模型 | 输入 | 输出 | 缓存命中 |
|---|---:|---:|---:|
| claude-fable-5.2 | 8.00 | 40.00 | 0.20 |
| claude-opus-5.6 | 4.00 | 20.00 | 0.20 |
| claude-sonnet-5.6 | 2.00 | 10.00 | 0.10 |
| claude-haiku-5.5（≤100K） | 0.10 | 0.50 | 0.01 |
| claude-haiku-5.5（>100K） | 0.50 | 2.50 | 0.05 |

目录另存了按 `fx_usd_cny = 7.1` 折算的人民币价：`claude-opus-5.6` 为 28.4 / 142.0 / 1.42 元，`claude-sonnet-5.6` 补上缓存命中 0.71 元；Haiku 5.5 的 >100K 阶梯写入 `long_context`（threshold=100000）。

### OpenAI 直连边界（当前网络被 403）

- `urllib` 和本地 Chrome 直连 `https://developers.openai.com/zh-Hans/api/docs/pricing?latest-pricing=flex` 与 `https://developers.openai.com/api/docs/pricing` 均返回 **HTTP 403 Forbidden**（地区/出口限制），不是解析器的问题；
- 通过可访问官方页面的只读抓取工具拿到同一页文本后，用脚本的解析入口验证：
  - `gpt-6.3-astra`：短上下文 8 / 40，缓存命中 0.4，长上下文 16 / 60（阈值 272,000）；
  - `gpt-6.2-sol`：2 / 10，缓存 0.1；
  - `gpt-6.1-terra`：1 / 5，缓存 0.05；
  - `gpt-6-luna`：0.1 / 0.5，缓存 0.01；
- 脚本已做**逐 URL 回退 + 解析成功才停**：一个 URL 返回 200 但页面是地区受限/改版时，会继续尝试下一个 URL；`--source all --allow-partial` 用于定时任务，在一个来源失败时仍保留成功来源的更新并记录失败；
- 所以当前诚实状态是：**Anthropic 在线抓取已自动跑通；OpenAI 解析器对官方页面文本已验证通过，但该出口网络仍需可访问官方域名（或通过可信只读代理）才能全自动更新**。失败的来源不会覆盖原目录。

## 二、真实 trace 接入验证

验证脚本：`python scripts/verify_real_trace.py`（隔离依赖在 `.agent_cross_vendor/`，模型为 `qwen-plus`，通过 DashScope 兼容接口真实调用，题集取 `data/lineage_smolagents_suite.json` 第 1 题）。

| 框架 | 版本 | 真实运行方式 | 自动识别格式 | A-Lang 读出的 span / trace | tokens（输入/输出） | 错误 span | 可观测性分 |
|---|---|---|---|---|---:|---:|---:|---:|
| OpenAI Agents SDK | 0.29.0 | `Agent` + `function_tool`，自定义 `TracingProcessor` 收 SDK 原生 `trace.span` export | `openai-agents` | 7 span / 1 trace | 766（728 / 38） | 0 | 96.0（A） |
| LangGraph | 1.3.5 | `StateGraph` + `ToolNode`，`BaseCallbackHandler` 记录 chain / llm / tool run | `langgraph` | 9 span / 1 trace | 724（686 / 38） | 0 | 96.0（A） |

两次真实执行都调用了 `kb_search(query="学生票", mode="exact")`，输出均含「学生票 34 元」和 `doc#ticket-price`。`alang observe --trace ... --trace-format auto` 与显式 `--trace-format openai-agents|langgraph` 都返回 0，且自动/显式模式 span 数一致（22 项检查全过）。

完整证据：

- `reports/trace_verify_2026-12-22/summary.json`（22 项检查）
- `reports/trace_verify_2026-12-22/openai_agents_raw.json` + `openai_agents_observe_auto.md`
- `reports/trace_verify_2026-12-22/langgraph_raw.json` + `langgraph_observe_auto.md`
- 运行日志：同目录 `*_run.log`

### 尚未覆盖的边界

- 本次没有单独用真实模型跑 Pydantic AI / OTel exporter 的 OTLP 链路（该格式仍为适配器单测 + 合成样本）；
- `qwen-plus` 不在当前官方价格目录里，因此两份报告都能读出 token，但成本显示为 0（不是实际免费）；下一步是把国产模型官方价页也纳入 `pricing_catalog.json`；
- 成本可见性维度因此只拿到 60 分：只有发生模型调用的 span 带 token，检索/规划等中间 span 尚未统一打点。