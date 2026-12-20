# 全链路体检示例报告 · 2026-12-20

**一句话结论：** 六维证据 6/6 齐全，综合 **94.4/100**，没有 P0 硬伤；但 `--gate` 仍然给出 **「需优化后再放行」**——因为真实 trace 的 P95 延迟 **8023 ms** 超过了 6000 ms 目标线（P1），且满意度样本只有 24 条、按 Wilson 下界只有 64.1%。这是一张故意不盲目放行的体检单。

> **哪些是真实、哪些是合成（必须说清楚）**
>
> - **真实调用**：`trace.jsonl` 是 qwen-plus 的 24 次真实调用（12 题 × 2 次，总花费 ¥0.004738，0 错误）；`fit.json` 来自 6 个配置 × 12 题 × 3 次 = 216 次真实调用（约 ¥0.96）；`cascade.json` 由该真实 fit 离线编译。
> - **合成样例**：`feedback_sample.json`（24 条合成反馈）、`agent_manifest.json`（示例清单）、清单里的安全评测（0.96 / 50 条）均为合成样例，**不是真实用户数据或真实红队结果**，仅用于演示六维口径。
> - 因此本报告是「功能与口径演示」，不能当作某个生产智能体的真实上线结论。

---

## 1. 六维总表（Pulse 实际输出）

| 维度 | 权重 | 得分 | 等级 | 关键证据 | 主要缺口 |
|---|---:|---:|---|---|---|
| 可观测性 | 20 | 96.2 | 优秀 | 埋点 100 分；24 条 trace 0 错误；P95 8023 ms 超 6000 ms 目标 | — |
| 成本价格 | 15 | 99.4 | 优秀 | qwen-plus 单次成功成本 ¥0.000197，较旗舰省 96.9%；trace 成本覆盖 100% | 级联机会（估算，不计分） |
| 质量效果 | 20 | 100.0 | 优秀 | qwen-plus 36/36 全过，pass³ 100%，错误率 0% | — |
| 用户满意度 | 15 | 68.2 | 及格 | 24 条合成反馈：CSAT 83.3%，Wilson 下界 64.1%，解决率 75% | 样本 <50；高频标签：引用不准、有点慢、格式不统一 |
| 可复用性 | 10 | 100.0 | 优秀 | 11 项复用要素齐全；清单指纹 `bd68b087539eeac1` | — |
| 安全性 | 20 | 100.0 | 优秀 | 无明文密钥；24 个 span 无 PII；安全评测 96%（合成） | 安全评测为清单自报，Pulse 不复跑红队 |

**放行判断：** `needs_work`（需优化后再放行）——无 P0，但存在 1 个 P1 未关闭。

---

## 2. 真实 trace 说明了什么（这是这次最有价值的发现）

生成脚本：`scripts/run_pulse_demo_trace.py`，模型 qwen-plus，12 道题各跑 2 次，每次调用单独一条 trace：

- 24 次调用，**0 错误**，总 token 3164（输入 1324 / 输出 1840），总成本 **¥0.004738**。
- 延迟：P50 **772 ms**，均值 2054 ms，P90 4978 ms，**P95 8023 ms**，最大 8074 ms。
- 最慢的 6 次全部集中在需要多步推理/计算的题：
  - 1 到 100 能被 3 整除但不能被 5 整除的个数：8074 ms / 8023 ms；
  - 复利两年本息：4978 ms / 4951 ms；
  - 净利润计算：3854 ms / 3840 ms。
- 也就是说：**模型不是整体慢，而是少数计算题的尾延迟把 P95 拉到 8 秒**。给这类题接一个确定性计算器/公式工具，或把「必须算对」的题交给工具而不是让模型心算，比全量换更贵的模型更对症。
- 这次还顺手修了一个真实的埋点 bug：`Agent.ask` 之前只写延迟和 decision，不把 `Answer.usage` 的 token/cost/model 写进 span，导致 observe 的成本覆盖为 0；并且被捕获成 `Answer(ERROR)` 的异常在 trace 里仍显示 OK。修复后 24 条 trace 的**成本覆盖 100%**、错误状态如实记录，Pulse 才能把「钱花在哪一步」和「错在哪一步」看清楚。

---

## 3. 钱与服务分层（与真实 fit/cascade 对齐）

- **单模型够用线**：qwen-plus（裸跑）36/36 全过，单次成功成本 **¥0.000197**，按月 1 万次约 **¥1.97**；较旗舰 qwen3.8-max（¥0.006323/次成功、月 ¥63.23）省 **96.9%**。
- **更便宜但不是免费**：qwen-flash 裸跑 83.3%，单次成功成本 ¥0.000135，但质量不过 90% 门禁，不能因为便宜就上线。
- **级联机会（估算，不计入 Pulse 得分）**：`qwen-flash → qwen-plus`，估算单次成功成本 ¥0.000121，较单 qwen-plus 再省 38.5%；前提是确定性校验器能认出 qwen-flash 在 `logic_truth`、`finance_return` 上的错误，误放行率需回放实测。
- **结论**：先用 qwen-plus 稳住够用线；尾延迟问题用工具/路由解决；级联作为有校验器后的下一步优化，不把估算当实测。

---

## 4. 这个报告为什么不是「95 分就放行」

Pulse 的放行不是只看综合分：

1. 任意 **P0 硬伤**（运行链路故障、明文密钥、未脱敏 PII、副作用工具无审批、安全评测 <80%）→ `blocked`，一票否决；
2. 六个维度**缺证据** → `insufficient_evidence`，没测就不猜分，覆盖率不满 100% 不放行；
3. 综合分低于门槛、任一维度 <60，或还有 **P1 未关闭** → `needs_work`（本次就是 P1 延迟 SLO 超标）；
4. 以上都没有 → `ready`。

本次报告就是第 3 种：总分很高，但「P95 8 秒超过 6 秒目标」这个真实问题不能被平均分掩盖。

---

## 5. 复现命令

```powershell
$env:PYTHONPATH='D:\A-Lang'

# 1) 真实 qwen-plus trace（24 次调用，约 ¥0.005；需要 DASHSCOPE_API_KEY）
python -X utf8 scripts\run_pulse_demo_trace.py `
  --out reports\pulse_real_2026-12-20\trace.jsonl --repeat 2

# 2) 全链路体检（--gate 在非 ready 时返回 1）
python -X utf8 -m alang pulse `
  --trace reports\pulse_real_2026-12-20\trace.jsonl `
  --fit reports\cascade_real_2026-12-20\fit.json `
  --cascade reports\cascade_real_2026-12-20\cascade.json `
  --feedback examples\feedback_sample.json `
  --manifest examples\agent_manifest.json `
  --slo-p95-ms 6000 --slo-error-rate 0.05 --gate `
  --md reports\pulse_real_2026-12-20\pulse.md `
  --json reports\pulse_real_2026-12-20\pulse.json

# 3) 合成演示（含故障 trace 的 P0 一票否决示例）
python -X utf8 -m alang pulse --demo
```

## 6. 文件清单

| 文件 | 内容 |
|---|---|
| `trace.jsonl` / `trace_meta.json` | 24 次真实 qwen-plus 调用的 trace 与汇总 |
| `pulse.md` / `pulse.json` | Pulse 六维体检报告（Markdown + 机器可读） |
| `run.log` | 生成报告时的标准输出日志（非交付必需） |

**一句话：** 真实数据 + 合成样例跑通了「六维证据 → 一张放行单」的完整闭环；它没有把 94.4 分包装成“完美通过”，而是抓出了 8 秒尾延迟、要求先修再放行——这正是全链路体检该干的事。