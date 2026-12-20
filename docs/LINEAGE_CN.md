# 版本谱系审计（Lineage）：用同一把尺子量智能体的「历代版本」

> 一句话：**新版本不一定更好。** `alang lineage` 拿一套固定的题、同一把断言尺子、同一个模型，去量一个智能体的多个历史版本，回答三个问题：
> 1. 新版到底修好了什么、改坏了什么？（不是只看平均分）
> 2. 进步/退步是真实的，还是随机抖动？（配对检验 + 置信区间）
> 3. 通过率看不出来的浪费（token 变多、反复调同一个工具、单次成功成本上涨）有没有发生？

## 为什么需要它

现在大家给智能体升级的方式，通常是「改提示词/改框架 → 跑一遍自己的感觉 → 觉得更好了就发版」。这里至少有三个坑：

- **平均分会骗人**：修好 2 题、改坏 1 题，总分可能还涨了；但用户恰好踩到改坏的那题就是事故。
- **天花板效应**：如果第一版就能全过，后面所有版本都是 100%，这套题完全无法证明「新版更强」；诚实的结论是「换更难的题」。
- **隐性退化**：通过率没掉，但新版每题多调 3 次工具、多烧一倍 token。在线账单会告诉你，跑分不会。

这和强化学习里的 reward 是同一个问题：**奖励信号如果只看最终对错，策略就会学会「绕路拿分」**。Lineage 想做的是一条更诚实的 reward：质量、稳定性、成本、工具纪律一起看，并且把「这套题已经区分不出差异」明说出来，而不是硬编一个「+2.3 分进步」。

## 它怎么判分

- **同一套题**：manifest 里只写一份 `suite_file`，所有版本共用；每个版本的 attempts 只提供回答、工具调用、token、延迟、成本，不提供或提供 `passed` 都**不算数**。
- **重新判分**：Lineage 用 A-Lang 的 `verify_answer` 按套件里的 `expect` 对每次回答重新判分，避免「旧版本用了旧判据」。
- **每次尝试（attempt）是基本单位**：同一题重复跑 k 次，每次独立计分。
- **版本曲线**：attempt 通过率 + Wilson 95% 区间、题级全次通过率、抖动题（有时对有时错）、全错题。
- **相邻版本配对 McNemar**：同一道题、同一次重复配对；只看「从对变错」和「从错变对」的不一致对，小样本用精确二项检验，p < 0.05 才算方向可信。
- **题级回退门禁**：只要有题从「稳定通过」变成「不再稳定通过」，门禁直接红，并点名题目。
- **成本与效率**：平均单次成本、单次成功成本、平均 token、平均延迟、平均工具调用数；支持 `--max-cost-increase-pct 10` 把「新版单次成本涨幅 ≤ 10%」设成门禁。
- **工具打转检测**：同一次尝试里，同一个工具 + 同一组参数被调用 ≥ 3 次，记为一次「工具打转」，并列出题目和多花的调用次数——这是通过率看不见的退化。
- **天花板标注**：最早版本通过率已经 ≥ 95% 时，报告直接写「天花板效应」，不给「新版更强」的假结论。

## 用法

```bash
# 1) 写好 manifest（所有版本共用一份 suite）
alang lineage reports/lineage_smolagents_2026-12-20/lineage_manifest.json \
  --max-cost-increase-pct 10 --gate \
  --md reports/lineage_smolagents_2026-12-20/lineage.md \
  --json reports/lineage_smolagents_2026-12-20/lineage.json
```

参数：

| 参数 | 含义 |
|---|---|
| `--min-delta-pp 0` | 允许最新版相对最早版的通过率回退多少个百分点（默认 0 = 不许回退） |
| `--max-cost-increase-pct 10` | 允许最新版平均单次成本涨幅（%）；不给就只报告不卡成本 |
| `--gate` | 门禁模式：任何回退/超成本阈值 → 退出码 1，方便接 CI |
| `--md PATH` / `--json PATH` | 写 Markdown 报告 / 机器可读 JSON |

`manifest` 结构（最小示例）：

```json
{
  "schema": "alang-lineage/1.0",
  "agent": "my-agent",
  "model": "qwen-plus",
  "currency": "CNY",
  "suite_file": "../../data/my_suite.json",
  "versions": [
    {"label": "v1.0", "date": "2025-03-05", "commit": "ebfaba9c03ee", "attempts_file": "attempts_v1.0.json"},
    {"label": "v2.0", "date": "2026-12-16", "commit": "xxxx", "attempts_file": "attempts_v2.0.json"}
  ]
}
```

每个 attempts 文件可以是 `{"attempts": [...]}` 或数组，每条至少有 `case_id`、`text`；建议同时带 `tool_calls`、`cost_cny`、`input_tokens`、`output_tokens`、`latency_ms`、`api_calls`、`repeat`。也可以把 attempts 直接内联到 version 的 `attempts` 字段里。

## 真实实验：huggingface/smolagents 四个发布版本

仓库里附了一次真实实测（2026-12-20）：**huggingface/smolagents**（GitHub 约 3 万星的开源智能体框架）的 4 个 PyPI 发布版本，各装在独立目录里，用**相同的 `qwen-plus` 中端模型**、**同一套 13 道必须调工具才能答对的题**、每题重复 3 次，共 156 次真实调用。

| 版本 | 发布日期 | 通过率 | 全题通过率 | 抖动题 | 单次成本(元) | 平均 token | 平均延迟(ms) | 平均工具调用 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| v1.10.0 | 2025-03-05 | 100% | 100% | 0 | 0.00502 | 6202 | 1800 | 1.23 |
| v1.15.0 | 2025-05-07 | 100% | 100% | 0 | 0.00516 | 6368 | 1894 | 1.31 |
| v1.20.0 | 2025-07-10 | 100% | 100% | 0 | 0.00489 | 6039 | 1793 | 1.26 |
| v1.26.1 | 2026-12-16 | 100% | 100% | 0 | 0.00567 | 6997 | 2029 | 1.61 |

**诚实结论（也是这套工具想教给使用者的读法）**：

1. **质量维度没有区分度**：13 题对 `qwen-plus` 太简单，最早版本就全过 → 报告标红「天花板效应」。**不能说 v1.26.1 比 v1.10.0 更强**，只能说这套题测不出差别。
2. **但全链路指标抓到了隐性代价**：v1.26.1 平均单次成本比 v1.10.0 **+12.8%**，token +12.8%，平均工具调用 1.23 → 1.61；`L09_discount` 题旧版平均调 1 次 `get_member_discount`，v1.26.1 三次重复分别调了 **6 / 3 / 8 次一模一样的调用**（参数都是 `金卡`），3 次尝试全被「工具打转」检测命中，多花 14 次调用。答案还是对的，但钱和时间真的多花了。
3. **上游的真实改进可能不在射程内**：smolagents 一年间的演进（流式、远程执行、回调、模型适配等）大多不是这 13 道工具题能覆盖的。Lineage 不假装覆盖了，边界写进报告的 `honest_limits`。
4. **因此门禁建议**：`--max-cost-increase-pct 10 --gate` 会把 v1.26.1 判红（`flat_ceiling_cost_regression`），强制团队在「升级框架」时解释成本上涨，而不是因为「还是满分」直接放行。

实验细节、复现命令与逐版本日志见 [`reports/lineage_smolagents_2026-12-20/`](../reports/lineage_smolagents_2026-12-20/README.md)。

## 边界（必须一起读）

- 13 道自建工具题是合成场景，不代表 smolagents 的全部用户任务；换更难的题集可能看到不同的质量曲线。
- 只测了一个模型家族（`qwen-plus`）和一个开源智能体框架；换模型、换框架结论可能变化。
- 成本按 `qwen-plus` 标准单价（输入 0.8 元/百万 token、输出 2.0 元/百万 token）估算，不含缓存、免费额度和阶梯折扣。
- 小样本配对检验只作方向参考；p 值不显著时不要宣称「改进」或「退步」。
- 工具调用数、token 等来自各版本框架自己的记录字段（旧版读 `last_input_token_count/last_output_token_count`，新版读返回消息 `token_usage`），跨大版本比较存在统计口径差异的可能。

## 相关文件

- 实现：`alang/lineage.py`；CLI：`alang/__main__.py`（子命令 `lineage`）；导出：`alang.lineage_audit`、`alang.lineage_markdown`
- 实验套件：`data/lineage_smolagents_suite.json`；真实 worker：`scripts/_lineage_smolagents_worker.py`；复现编排：`scripts/run_lineage_smolagents.py`
- 测试：`tests/smoke_v46.py`
