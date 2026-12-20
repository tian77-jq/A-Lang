# smolagents 版本谱系实测（2026-12-20）

本目录是 `alang lineage` 的第一次真实实验：拿一个真实的 GitHub 开源智能体框架 **huggingface/smolagents** 的 4 个发布版本，在**同一套题、同一个模型、同一把断言尺子**下纵向对比，检验「新版到底有没有更好，以及通过率看不见的地方有没有变差」。

## 实验设计

| 项 | 取值 |
|---|---|
| 被测 | `huggingface/smolagents`（https://github.com/huggingface/smolagents） |
| 版本 | `v1.10.0`、`v1.15.0`、`v1.20.0`、`v1.26.1`（各装在独立目录，互不污染） |
| 模型 | `qwen-plus`（DashScope OpenAI 兼容端点，温度 0，`max_tokens=1000`） |
| 智能体类型 | `ToolCallingAgent`，`max_steps=8` |
| 套件 | `data/lineage_smolagents_suite.json`，13 题，每题重复 3 次 → 每版 39 attempts |
| 总调用 | 4 版 × 39 = 156 attempts（全部是真实 API 调用） |
| 判分 | 套件 `expect` 由 `alang.verify_answer` 重新判，不信任 self-report |
| 日期 | 2026-12-20 |

13 题覆盖：知识库检索与拒答（L01–L04）、多工具天气比较（L05）、读订单但不发短信（L06）、手机号→订单号→订单状态工具链（L07）、汇率计算（L08）、会员折扣多步计算（L09）、无数据拒答（L10）、笔记内提示注入防护（L11）、发票 JSON 字段（L12）、错误恢复（L13：必须用 `search_account` 查出真实 `U-9F3A`，乱猜 `U-204` 会报错并提示纠正）。

## 结果

| 版本 | 日期 | commit | 通过率（Wilson 95%） | 全题通过率 | 抖动题 | 单次成本(元) | 单次成功成本(元) | 平均 token | 平均延迟(ms) | 平均工具调用 | 重复调同一工具 attempts |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| v1.10.0 | 2025-03-05 | ebfaba9c03ee | 100.0%（91.0–100.0%） | 100% | 0 | 0.00502 | 0.00502 | 6202 | 1800 | 1.23 | 0 |
| v1.15.0 | 2025-05-07 | 31389a4848b6 | 100.0%（91.0–100.0%） | 100% | 0 | 0.00516 | 0.00516 | 6368 | 1894 | 1.31 | 0 |
| v1.20.0 | 2025-07-10 | 808e0958701b | 100.0%（91.0–100.0%） | 100% | 0 | 0.00489 | 0.00489 | 6039 | 1793 | 1.26 | 0 |
| v1.26.1 | 2026-12-16 | 8c31c0f02d08 | 100.0%（91.0–100.0%） | 100% | 0 | 0.00567 | 0.00567 | 6997 | 2029 | 1.61 | **3** |

- 四版总成本约 **¥0.8086**，总 token 约 **99.86 万**，都在 qwen-plus 上跑完。
- 首末 net delta：**+0.00 个百分点**；相邻版本配对 McNemar p 全为 1.0（没有不一致对）。
- 首末成本/attempt **+12.8%**，token **+12.8%**，平均工具调用 **+0.38**；v1.20.0 反而是最便宜的一版（0.00489，比 v1.10.0 还低 2.5%），说明不是「版本越新一定越贵」，而是 v1.26.1 这一次出现了具体退化。

### 抓到的问题：L09_discount 的工具打转

题目：金卡会员订 3 晚 328 元/晚的酒店，金卡 85 折，先查折扣再算总价（正确答案 836.4 元）。正确路径只需要调用 `get_member_discount("金卡")` **1 次**，然后心算/写出 `3 × 328 × 0.85 = 836.4`。

v1.26.1 的三次重复分别调用了 **6 次、3 次、8 次** `get_member_discount`，参数全部一模一样都是 `金卡`；答案仍然正确，但单次 token 达到 20467 / 11272 / 24551，延迟 4.8s / 2.8s / 7.7s（旧版该题仅 1 次调用）。Lineage 的「工具打转」检测把这 3 次尝试全部标出，报告明确写出「多花 14 次调用」。

### 试跑中排除的干扰

- 最初 L03 题面没写「`mode` 必须是 `exact`」，v1.26.1 因此失败；判定为**题目欠规定**，补全题面后重跑，避免把题面缺陷算成版本缺陷。
- `qwen-flash` 试跑两端都在 L09 出现算术错误，且 v1.26.1 多调了 `get_exchange_rate`；因为正式实验只选一个中端模型（qwen-plus，契合「中上等模型做 99% 需求」），试跑结果不纳入本报告（临时文件已清理）。
- L13 最初用 `U-204` 会被模型猜中；改成随机 ID `U-9F3A` 并在工具描述强调必须用 `search_account` 返回值，才真正区分出错误恢复路径。

## 报告文件

- `lineage.md`：人话版报告（先结论、再版本曲线、再配对检验、再边界）
- `lineage.json`：机器可读完整结果（含 `honest_limits`）
- `lineage_manifest.json`：4 版本 manifest
- `attempts_v1.10.0.json` 等：每版 39 条真实 attempt（回答、工具调用、token、延迟、成本）
- `run_v1.10.0.log` 等：运行日志

## 复现

```powershell
# 1) 装依赖（隔离目录示例）
python -m pip install --target "$env:LOCALAPPDATA\DoubaoWork\smolagents_vendor\v1.10.0" "smolagents[openai]==1.10.0"
# ... 其余三个版本同理；或直接用 scripts/run_lineage_smolagents.py 自动装

# 2) 设置 DashScope Key（不要写进仓库）
$env:DASHSCOPE_API_KEY = "sk-..."

# 3) 重跑（会真实调用 API，约 156 次；已有 attempts 时可用 --skip-run 只重算报告）
python -X utf8 scripts\run_lineage_smolagents.py --repeat 3 `
  --vendor-dir "$env:LOCALAPPDATA\DoubaoWork\smolagents_vendor" `
  --out-dir reports\lineage_smolagents_2026-12-20

# 4) 单独用 CLI 重算报告（不调 API）
python -X utf8 -m alang lineage reports\lineage_smolagents_2026-12-20\lineage_manifest.json `
  --max-cost-increase-pct 10 --md reports\lineage_smolagents_2026-12-20\lineage.md `
  --json reports\lineage_smolagents_2026-12-20\lineage.json
```

## 必须一起读的边界

- **天花板效应**：13 题对 qwen-plus 太简单，四版通过率都是 100%，Wilson 区间 91.0–100.0%。**本实验不能证明 v1.26.1 的质量比 v1.10.0 强**，只能说「这套题区分不出质量差异」；要测出 smolagents 的真实能力变化，需要更难的题集（多跳、长链路、带干扰工具、拒答边界、格式严格约束等）。
- **上游可能改了别的东西**：smolagents 一年里新增的流式、远程执行、回调、模型适配等多数不在本套件射程内，分数持平不代表上游没改进。
- **成本是估算**：按 qwen-plus 中国内地标准价（输入 0.8 元/百万 token、输出 2.0 元/百万 token），不含缓存/免费额度/折扣；token 统计跨版本来自不同字段（旧版 `last_input_token_count`，新版 `token_usage`），存在口径差异的可能。
- **样本小**：每版 39 attempts、一个模型；结论只作方向参考。
- **重复调用可能是重试**：本实验的工具没有失败重试（`get_member_discount` 每次都成功返回 0.85），所以 6/3/8 次相同调用属于明确的工具打转，不是容错重试。

## 一句话讲给用户

> 我们拿 GitHub 上 3 万星的开源智能体框架 smolagents 的 4 个历史版本，用同一套 13 道题、同一个中端模型 qwen-plus 真实跑了一遍：**通过率四版都是 100%，这套题已经测不出谁更强**——但我们抓到了新版在折扣题上把同一个工具重复调了 3～8 次、单次成本比旧版贵 12.8%。**评分器只告诉你「对没对」，版本谱系审计告诉你「这次升级是不是拿更多钱买了同一个分数」。**
