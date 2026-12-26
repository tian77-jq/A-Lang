# 长程 Agent 评估与框架 Trace 适配（2026-12-22）

## 1. 长程可靠性：`alang horizon`

`fit` 解决的是「同一题重复跑，谁更稳更省」；`horizon` 补的是长程 Agent 的另一半：
任务被打断后能不能从检查点恢复、跨轮状态有没有丢、恢复要试几次、有没有卡在步数预算里。

输入是一份运行结果 JSON（字段都可缺省，缺证据不猜分）：

```json
{
  "cases": [
    {
      "id": "L1",
      "passed": true,
      "interrupted": true,
      "recovered": true,
      "recovery_attempts": 2,
      "steps": 14,
      "step_budget_exceeded": false,
      "state_checks": [
        {"name": "用户预算", "passed": true},
        {"name": "已选商品", "passed": true}
      ]
    }
  ]
}
```

运行：

```powershell
alang horizon --input horizon.json --md horizon.md --json horizon.json --gate
alang horizon --demo
```

指标：

- 任务完成率（pass rate）
- 中断后恢复率（interrupted / recovered）
- 跨轮状态保持率（state_checks passed / total）
- 平均恢复尝试次数 / 最大恢复尝试次数
- 卡死率（step_budget_exceeded / stalled）

综合分 = 完成率 40% + 中断恢复 30% + 状态保持 20% + 非卡死 10%；缺失维度的权重会剔除，
不会把「没记录」当成满分。`--gate` 未过门禁返回退出码 1，可直接接入 CI。

## 2. 统一 Trace 导入：`alang observe --trace-format auto`

`observe` 现在可直接读五类主流导出，不用手工改写成 A-Lang JSONL：

| 格式 | 识别特征 | 适配内容 |
|---|---|---|
| `otlp` | `resourceSpans` / `scopeSpans` / `gen_ai.*` | OTLP AnyValue、父子 span、状态码、token、缓存命中、模型 |
| `openai-agents` | `object: trace` / `trace.span` / `span_data` | trace/span 层级、`started_at`/`ended_at`、usage、error |
| `langgraph` | `run_type` / `parent_run_id` / `start_time` | LangSmith runs（chain/llm/tool）、模型、token、error |
| `smolagents` | `step_number` + `timing`，或 `plan` + `model_output_message` | `AgentMemory.get_full_steps()` 的 Task / Action / Planning / FinalAnswer 步骤；Action 的模型调用记为 LLM span，`tool_calls` 记为子 TOOL span，保留耗时、token、模型与错误 |
| `google-adk` | `events[].content.parts` / `author` / `function_call` | Google ADK Event / Session：遍历全部 `parts`，每个 `function_call` 建独立 TOOL 子 span；thought 与可见 text 分开计量，纯 thought 不作最终答案 |

示例：

```powershell
alang observe --trace otel_export.json --trace-format auto
alang observe --trace openai_agents_export.json
alang observe --trace langsmith_runs.json
alang observe --trace smolagents_steps.jsonl --trace-format auto
alang observe --trace google_adk_events.json --trace-format google-adk
```

来源可审计：`ObserveReport.provenance` 会记录实际采用的 `trace_format`、`source_kind`（file/list/dict）、`layout`（json/jsonl）与 `adapted` 标志；Markdown 报告首屏直接显示「数据来源」，方便区分实机原生 trace 与导入的上游快照，避免把适配后的 fixture 当成现场数据。

smolagents 导出示例（每次运行把 `agent.memory.get_full_steps()` 存为一行 JSON 数组）：

```python
import json
steps = agent.memory.get_full_steps()
with open("smolagents_steps.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(steps, ensure_ascii=False) + "\n")
```

适配边界：smolagents 只记录 Action/Planning 步骤的整体耗时，不单独记录每个工具调用的起止时间，
因此适配出的 TOOL 子 span 不带伪造延迟；Task/FinalAnswer 是内容标记，也不计入耗时或错误数。
工具型多步任务中，ActionStep 的 token 是模型调用口径，不会把工具观测文本重复计费。

Google ADK 适配口径（吸收 `google/adk-python#8923` / `#8924` 的教训）：`generate_responses_from_session`
只读事件 `parts[0]` 会丢掉并行工具调用，并把 thought 文本当最终 response；A-Lang 的 `google-adk`
适配器遍历全部 `parts`，为每个 `function_call` 建独立 TOOL 子 span，把 `function_response` 回填到
对应调用，并分别记录 `adk.thought_chars` / `adk.visible_text_chars`。只有「可见 text + 无工具调用/返回」
的事件才会成为 `FINAL_ANSWER`，纯 thought 事件不会覆盖它；同时写入 `adk.pre_tool_thought`、
`adk.thought_before_text`、`adk.parallel_tool_calls`、`adk.unparsed_parts` 审计字段。
ADK 事件只带 timestamp、不带起止耗时，因此不伪造 `duration_ms`；测试夹具是按 Event JSON 形状构造的
单元夹具（`tests/fixtures/trace_adapters/google_adk_events.json`），不是实机抓取的运行记录。

适配后统一进入原有体检：慢在哪、错在哪、根因候选、重复调用、Token/成本去向、
缓存命中率与可观测性成熟度评分。

## 3. 边界

- `horizon` 评估的是运行器采集好的长程结果，不会代替真实 Agent 执行中断/恢复；
  真实接入时由运行器把检查点、恢复结果和状态校验写成上述 schema。
- `trace_adapters` 是纯标准库适配层，不依赖 OpenTelemetry SDK；字段缺失时不会伪造数据。