# 前沿模型接入与成本口径（2026-12-22）

A-Lang 的评测结论不只看通过率，也要看「一次成功要花多少钱」。当模型进入
百万 token 上下文、提示缓存和长上下文档位后，仍按「总输入 × 标准输入价」估算
会把成本算错。本次增量把三个口径统一到 `estimate_cost`：

1. **标准价**：`PRICING`，元 / 百万 token（输入，输出）。
2. **缓存命中价**：`PRICING_CACHED_INPUT`；只有输入中命中缓存的那部分 token 走折扣价。
3. **长上下文阶梯价**：`LONG_CONTEXT_PRICING`；GPT-6.3 Astra 输入超过 272,000 token 时，
   整次调用的输入 / 缓存输入 / 输出都按长上下文档计价。

## 内置的前沿模型

| 模型 | 标准输入 | 输出 | 缓存输入 | 长上下文档 |
|---|---|---|---|---|
| `gpt-6.3-astra` | 56.8 | 284.0 | 2.84 | >272K：输入 113.6 / 输出 426.0（缓存 5.68） |
| `claude-opus-5.6` | 28.4 | 142.0 | 1.42 | — |
| `claude-sonnet-5.6` | 14.2 | 71.0 | 未假设折扣 | — |

> 单位：元 / 百万 token。美元价按 2026-12-22 的 1 USD ≈ 7.1 CNY 折算；
> 只作预算估算，实际以供应商账单和汇率结算为准。

## 接入方式

```powershell
# OpenAI（默认模型已是 gpt-6.3-astra）
$env:OPENAI_API_KEY = "sk-..."
alang configure --from-env --provider openai

# Anthropic（OpenAI 兼容层，默认模型 claude-opus-5.6）
$env:ANTHROPIC_API_KEY = "sk-ant-..."
alang configure --from-env --provider anthropic
```

`api_agent` 会自动读取以下任一缓存命中字段，并写入 `usage["cached_input_tokens"]`：

- `usage.prompt_tokens_details.cached_tokens`
- `usage.input_tokens_details.cached_tokens`
- `usage.prompt_cache_hit_tokens`
- `usage.cache_read_input_tokens`

## 快速估算

```powershell
alang cost --list-models
alang cost --model gpt-6.3-astra --input 300000 --output 4000 --cached 100000
# gpt-6.3-astra：输入 300000 / 输出 4000，缓存命中 100000 → 约 24.992000 元
```

## 可观测性

`alang observe` 的 `tokens` 结构新增：

- `cached_tokens`：缓存命中输入 token 合计
- `cache_hit_rate`：`cached_tokens / prompt_tokens`
- `by_model[*].cache`：按模型拆分的缓存命中量

Markdown 的「三、Token 与成本去向」会直接显示缓存命中量与输入缓存命中率，
避免只看到总 token 数却不知道缓存到底有没有生效。

## 自动跟价（每天定时抓官方页面）

`alang/pricing_catalog.json` 是官方价格快照；`alang/agent.py` 启动时自动把它叠加到
内置价表。新增/调价只需运行抓取脚本：

```powershell
# 抓取 OpenAI + Anthropic 官方定价页并更新目录
python scripts\update_pricing.py --source all

# 只看会改哪些模型，不写文件
python scripts\update_pricing.py --source all --dry-run

# 离线解析页面快照（页面改版排查 / 测试）
python scripts\update_pricing.py --source openai --input pricing_page.md
```

固定来源：

- OpenAI：`https://developers.openai.com/zh-Hans/api/docs/pricing?latest-pricing=flex`
- Anthropic：`https://platform.claude.com/docs/en/about-claude/pricing?lang=en-US`

解析失败（网络不通、返回验证页、页面改版）时脚本返回非 0，并且**不覆盖**旧目录。
Windows 定时任务已由 `scripts/install_pricing_task.ps1` 注册为 `A-Lang Pricing Sync`
（每天 09:00 运行 `scripts\run_pricing_update.cmd`，日志在 `reports\pricing_update.log`）。

## 边界

- 自动抓取依赖官方页面结构；页面改版时会报错并保留旧目录，需要更新解析器。
- 显式传入 `price=(输入价, 输出价)` 时，优先按显式价统一计费，不再叠加缓存折扣或阶梯价。
- `observe` 只统计 trace 里记录的 usage；模型调用 span 需要带上 `prompt_tokens` /
  `completion_tokens` / `cached_input_tokens` 等属性，报告才看得出缓存效果。