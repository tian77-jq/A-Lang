# 全流程评测报告 · demo_tool_agent

**总分 99.2 / 100　结论：可上线（各项均衡，建议灰度）**

开始 2026-12-03T08:48:31，总耗时 6.9s。

| 环节 | 结果 | 得分 | 关键指标 |
|---|---|---|---|
| 大脑 · 意图识别 | 通过 | 100 | 意图准确率 100%（8 条） |
| 手脚 · 工具调用 | 通过 | 100 | 通过 100% / 参数 100% / 回退 100% |
| 知识 · 切片检索 | 通过 | 95 | 最优 semantic k=3 召回 100% |
| 压力 · 负载测试 | 通过 | 100 | QPS 14.8 / P95 0.4ms / 错误 0.0% |
| 自愈 · 故障与恢复 | 通过 | 100 | 恢复率 100% / 根因 定位到 span(b92d82d285ca4ed3) agent.ask：injected: tool call tim |
| 自我优化 · RSI 闭环 | 通过 | 100 | 提升 +0%（6 轮） |

## 大脑 · 意图识别（100 分）

- **n**：8
- **accuracy**：1.0
- **source**：heuristic

## 手脚 · 工具调用（100 分）

- **pass_rate**：1.0
- **arg_accuracy**：1.0
- **recovery**：1.0
- **call_success**：1.0
- **n**：3

- 调用链：银川今天天气怎么样→weather | 算一下 12 乘以 →calc | 帮我查一下水泥价格→search

**建议**：
- 工具链稳定，可增加多工具串行/并行组合用例

## 知识 · 切片检索（95 分）

- **best**：chunker=semantic, k=3, recall=1.0, utility=0.9467
- **baseline**：chunker=fixed, k=2, recall=1.0, utility=0.8683
- **gain**：0.0784
- **rounds**：15
- **arms_tried**：15

- 学习曲线：0.90 → 0.90 → 0.90 → 0.90 → 0.90 → 0.93 → 0.93 → 0.93 → 0.93 → 0.93 → 0.93 → 0.95 → 0.95 → 0.95 → 0.95

**建议**：
- 把切片配置改为 semantic + top_k=3（效用 +7.8%）
- 把最优切片配置写回业务默认值，并纳入回归套件

## 压力 · 负载测试（100 分）

- **actual_qps**：14.81
- **p50_ms**：0.4
- **p95_ms**：0.4
- **max_ms**：0.4
- **error_rate**：0.0
- **n**：6
- **target_qps**：10.0

- 限速为令牌桶精确定速，初始突发=2；真实吞吐见 actual_qps

## 自愈 · 故障与恢复（100 分）

- **injected_error_rate**：0.6
- **recovered_error_rate**：0.0
- **recovery_rate**：1.0
- **root_cause**：定位到 span(b92d82d285ca4ed3) agent.ask：injected: tool call tim
- **category**：TOOL
- **source**：heuristic

- 诊断置信度 0.70
- 注入故障 6 次 / 请求 10 次

**建议**：
- 把「TOOL」类根因（定位到 span(b92d82d285ca4ed3) agent.ask：inj）加入排错知识库，做成自动巡检项

## 自我优化 · RSI 闭环（100 分）

- **baseline**：1.0
- **best**：1.0
- **gain**：0.0
- **rounds**：6
- **params**：concurrency=1, retry=1

- 学习曲线：1.00 → 1.00 → 1.00 → 1.00 → 1.00 → 1.00

**建议**：
- 把最优参数固化进部署配置，并纳入下一轮回归
