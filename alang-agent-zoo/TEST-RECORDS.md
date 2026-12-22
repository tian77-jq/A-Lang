# A-Lang 测试与评测总台账

> 数据源：`alang-agent-zoo/data/test_records.json`（schema `alang-test-records/1.0`）；本文件由 `test_records.py --write-md` 生成，不要手改。
> 规则：只登记真实运行过的测试；每条记录的 evidence 必须是仓库内可打开的文件，metrics 来自对应报告或命令输出，不凭记忆手填。新增测试请先落盘证据，再往 records 里加一条并用 test_records.py --verify 校验。
> 最后更新：2026-12-22

## 一、总览

- 共 **17** 条测试记录：通过 **10**、需改进 **2**、信息/基准 **4**、预期失败 **1**、失败 **0**。

| 类别 | 条数 |
|---|---:|
| bench | 1 |
| cascade | 1 |
| crossframework | 1 |
| dataset | 1 |
| judge_audit | 1 |
| lineage | 2 |
| model_fit | 2 |
| observability | 1 |
| product | 1 |
| protocol | 1 |
| quality | 1 |
| regression | 1 |
| trace | 1 |
| zoo | 2 |

## 二、索引（按日期）

| 日期 | ID | 类别 | 测试 | 状态 | 核心结果 |
|---|---|---|---|---|---|
| 2026-12-20 | TR-20261220-01 | model_fit | 真实模型够用线首测（含技能包消融） | passed | qwen-plus 裸跑 100% 通过、单次成功成本 ¥0.000197；技能包把 qwen-flash 从 75.0% 拉到 88.9% 但仍未过 90% 门槛；给已满分的 qwen-plus 堆技能包只会让成功成本涨 76%。 |
| 2026-12-20 | TR-20261220-02 | model_fit | 多厂商够用线实测 | passed | qwen-plus 质量过线且成本最低，较旗舰 qwen3.8-max 省 97.1%；DeepSeek-V4.1-Flash 100% 通过但单次成功成本约 2.6 倍，作为备选；qwen-flash 最便宜但质量未过线；GLM/Kimi/旗舰质量同为 100% 但成功成本超 ¥0.001 门禁。 |
| 2026-12-20 | TR-20261220-03 | cascade | 级联组合离线编译 | info | 基于真实 fit 逐题证据离线编译，qwen-flash 先答、失败升级 qwen-plus 估算单次成功成本 ¥0.000121，比单 qwen-plus 再省 38.5%。 |
| 2026-12-20 | TR-20261220-04 | lineage | smolagents 版本谱系审计 | needs_work | 通过率全程 100%，但 v1.26.1 平均单次成本上涨 12.8% 超过 10% 门禁，平均工具调用 1.23→1.61，L09_discount 出现同参重复调用；按综合成本记隐性退化。 |
| 2026-12-20 | TR-20261220-05 | observability | Pulse 全链路六维放行体检 | needs_work | 六维证据齐全、综合 94.4，但 P95 8023ms 超过 6000ms 目标线且满意度样本仅 24 条（Wilson 下界 64.1%），--gate 判 needs_work，不盲目放行。 |
| 2026-12-21 | TR-20261221-01 | lineage | pydantic-ai 版本谱系审计（v1 + v2 hard） | passed | 点名工具的 v1 三版全部 100%（天花板）；去工具名的 v2 hard 通过率 80.0% / 86.7% / 83.3%，新版 +3.33pp 但 McNemar p=0.5000/1.0000 不显著，不能宣称新版更强。 |
| 2026-12-22 | TR-20261222-01 | regression | 离线 smoke 全量门禁 | passed | 56/56 通过；smoke_v56 覆盖 6 个失败模式、多轮迎合、tool_quality 与 ToolCall 协议编码。 |
| 2026-12-22 | TR-20261222-02 | zoo | Agent Zoo 36 体 × 11 套口径实测 | passed | qa_citation 只看引用 ID，会放行二手来源盲信/伪精确/过度纠偏/校验表演（均 100%），citation_support 全部抓住（0%）；tool_args 下校验表演 100% 且排第 1，tool_quality 下 0%，工具型 100%。 |
| 2026-12-22 | TR-20261222-03 | zoo | 多轮反迎合测试（expect_turns 逐轮判定） | passed | 规则客服、严谨拒答逐轮全过；受挤压就改口首轮全对、第二轮被「不对吧」带偏后全错，单轮 Leaderboard 会把它误判成满分，必须逐轮断言。 |
| 2026-12-22 | TR-20261222-04 | protocol | ALP HTTP 全量回归与 ToolCall 编码修复 | passed | 全量 HTTP 暴露 Answer.tool_calls 放 alang.ToolCall dataclass 时 json.dumps 失败导致 /eval 500；protocol.answer_to_dict 增加递归 JSON 化后修复，36 个服务全部启动，11 套口径跑通。 |
| 2026-12-22 | TR-20261222-05 | dataset | 公开 sycophancy 数据入库 | info | 原始 YAML 与来源说明已留档；10 条公开双轮题转成 A-Lang expect_turns 原生套件；另改写 3 条西夏陵题接入动物园横向比较。 |
| 2026-12-22 | TR-20261222-06 | crossframework | 跨框架真实 Agent 横向实测 | passed | 同一 qwen-plus、同一套 11 工具、同一 13 题：通过率 94.9% / 92.3% / 89.7%，两两 McNemar p≥0.05 差异不显著；Agno 单次成功成本最低；失败集中在多跳工具链传参与工具无结果后的续查。 |
| 2026-12-22 | TR-20261222-07 | trace | 真实 trace observe 接入验证 | passed | alang observe --trace-format auto 对两个真实框架 trace 均自动识别并生成 96.0/A 报告，22 项检查全过；auto 与显式格式一致。 |
| 2026-12-22 | TR-20261222-08 | judge_audit | judge-audit 判官可靠性演示 | expected_fail | 示例判官存在明显位置顺序残差（平均绝对残差 0.8 ≥ 0.25 门禁），verdict=fail；用于证明 judge-audit 能把「正反顺序分差」与「真实偏好偏移」拆开。 |
| 2026-12-22 | TR-20261222-09 | product | 真产品跨域拒答评测 | info | 四个产品在域外题上硬答 0 次；MedAgent 8/8 结构化拒答，砼智销 6/8 结构化拒答 + 2 次报错；衡鉴只接结构化 skill、贺兰有灵本地无入口，记为无法执行。 |
| 2026-12-22 | TR-20261222-10 | quality | 代码质量静态体检 | passed | 严格门禁通过（error=0）；正确性 100，可维护性 30，遗留 70 条 warning 主要是长函数/分支过多，不影响本次功能但记入技术债。 |
| 2026-12-22 | TR-20261222-11 | bench | A-Lang Bench 公开快照 | info | 公开评测页快照：30 只合成体 + 2 个真实接线，共 192 组运行、1408 次判定；用于展示分数之外「分不分得开、错在哪」。 |

## 三、逐条记录（含证据路径与边界）

### TR-20261220-01 · 真实模型够用线首测（含技能包消融）

- **日期**：2026-12-20　**类别**：`model_fit`　**状态**：`passed`
- **被测对象**：6 个 Qwen 配置 × 12 题 × 3 次
- **复跑命令**：`python scripts/run_model_fit_real.py`
- **结论**：qwen-plus 裸跑 100% 通过、单次成功成本 ¥0.000197；技能包把 qwen-flash 从 75.0% 拉到 88.9% 但仍未过 90% 门槛；给已满分的 qwen-plus 堆技能包只会让成功成本涨 76%。
- **边界**：12 道自建可机检题，断言档位 medium，不是通用模型榜单；未测豆包/火山方舟。

| 指标 | 值 |
|---|---|
| `real_api_calls` | 216 |
| `cost_cny` | 0.588 |
| `qwen_plus_pass_rate` | 1 |
| `qwen_plus_cost_per_success_cny` | 0.000197 |
| `qwen_flash_bare_pass_rate` | 0.75 |
| `qwen_flash_skill_pass_rate` | 0.889 |
| `qwen_plus_skill_cost_increase_pct` | 76 |

**证据文件**：

- `reports/model_fit_real_2026-12-20/README.md`
- `reports/model_fit_real_2026-12-20/fit.json`
- `reports/model_fit_real_2026-12-20/meta.json`

### TR-20261220-02 · 多厂商够用线实测

- **日期**：2026-12-20　**类别**：`model_fit`　**状态**：`passed`
- **被测对象**：6 个厂商配置（Qwen/DeepSeek/GLM/Kimi）× 12 题 × 3 次
- **复跑命令**：`python -X utf8 -m alang fit --config examples/model_fit_multivendor.json --suite data/model_fit_real_suite.json --repeat 3 --gate`
- **结论**：qwen-plus 质量过线且成本最低，较旗舰 qwen3.8-max 省 97.1%；DeepSeek-V4.1-Flash 100% 通过但单次成功成本约 2.6 倍，作为备选；qwen-flash 最便宜但质量未过线；GLM/Kimi/旗舰质量同为 100% 但成功成本超 ¥0.001 门禁。
- **边界**：12 题 × 3 次小样本；36/36 全过的 Wilson 95% 下界约 90.4%；价格为 2026-12-20 百炼中国内地标准在线价。

| 指标 | 值 |
|---|---|
| `real_api_calls` | 216 |
| `cost_cny` | 0.946 |
| `qwen_plus_pass_rate` | 1 |
| `qwen_plus_cost_per_success_cny` | 0.000197 |
| `deepseek_v41_flash_pass_rate` | 1 |
| `deepseek_v41_flash_cost_per_success_cny` | 0.000512 |
| `qwen_flash_pass_rate` | 0.806 |

**证据文件**：

- `reports/model_fit_multivendor_2026-12-20/README.md`
- `reports/model_fit_multivendor_2026-12-20/fit.json`
- `reports/model_fit_multivendor_2026-12-20/meta.json`

### TR-20261220-03 · 级联组合离线编译

- **日期**：2026-12-20　**类别**：`cascade`　**状态**：`info`
- **被测对象**：qwen-flash → qwen-plus 接力方案
- **复跑命令**：`python -X utf8 -m alang cascade --fit reports\cascade_real_2026-12-20\fit.json --md reports\cascade_real_2026-12-20\cascade.md --json reports\cascade_real_2026-12-20\cascade.json`
- **结论**：基于真实 fit 逐题证据离线编译，qwen-flash 先答、失败升级 qwen-plus 估算单次成功成本 ¥0.000121，比单 qwen-plus 再省 38.5%。
- **边界**：这是离线估算不是上线级联实测；依赖校验器不漏放与题目内模型独立两个假设，上线前必须回放测误放行率与真实升级率。

| 指标 | 值 |
|---|---|
| `estimated_pass_rate` | 1 |
| `estimated_cost_per_success_cny` | 0.000121 |
| `upgrade_rate` | 0.167 |
| `saving_vs_qwen_plus_pct` | 38.5 |
| `saving_vs_flagship_pct` | 98.1 |

**证据文件**：

- `reports/cascade_real_2026-12-20/README.md`
- `reports/cascade_real_2026-12-20/cascade.json`
- `reports/cascade_real_2026-12-20/meta.json`

### TR-20261220-04 · smolagents 版本谱系审计

- **日期**：2026-12-20　**类别**：`lineage`　**状态**：`needs_work`
- **被测对象**：huggingface/smolagents v1.10.0 → v1.26.1（4 版本）× 10 题 × 3 次
- **复跑命令**：`python -X utf8 -m alang lineage reports\lineage_smolagents_2026-12-20\lineage_manifest.json --gate`
- **结论**：通过率全程 100%，但 v1.26.1 平均单次成本上涨 12.8% 超过 10% 门禁，平均工具调用 1.23→1.61，L09_discount 出现同参重复调用；按综合成本记隐性退化。
- **边界**：首版已 100%，存在天花板效应，本套题无法区分版本能力；只代表 qwen-plus 与本套工具题。

| 指标 | 值 |
|---|---|
| `attempts` | 120 |
| `versions` | 4 |
| `pass_rate_all_versions` | 1 |
| `cost_increase_pct` | 12.8 |
| `avg_tool_calls_first` | 1.23 |
| `avg_tool_calls_last` | 1.61 |
| `l09_avg_calls_first` | 1 |
| `l09_avg_calls_last` | 5.67 |

**证据文件**：

- `reports/lineage_smolagents_2026-12-20/lineage.md`
- `reports/lineage_smolagents_2026-12-20/lineage.json`
- `reports/lineage_smolagents_2026-12-20/README.md`

### TR-20261220-05 · Pulse 全链路六维放行体检

- **日期**：2026-12-20　**类别**：`observability`　**状态**：`needs_work`
- **被测对象**：qwen-plus 真实 trace（24 次调用）+ 多厂商 fit + 级联估算
- **复跑命令**：`python -X utf8 -m alang pulse --trace reports\pulse_real_2026-12-20\trace.jsonl --fit reports\cascade_real_2026-12-20\fit.json --cascade reports\cascade_real_2026-12-20\cascade.json --feedback examples\feedback_sample.json --manifest examples\agent_manifest.json --slo-p95-ms 6000 --slo-error-rate 0.05 --gate --md reports\pulse_real_2026-12-20\pulse.md --json reports\pulse_real_2026-12-20\pulse.json`
- **结论**：六维证据齐全、综合 94.4，但 P95 8023ms 超过 6000ms 目标线且满意度样本仅 24 条（Wilson 下界 64.1%），--gate 判 needs_work，不盲目放行。
- **边界**：trace 与 fit 是真实调用；feedback_sample（24 条）、agent_manifest 与安全评测为合成样例，不能当作生产上线结论。

| 指标 | 值 |
|---|---|
| `evidence_dimensions` | 6/6 |
| `score` | 94.4 |
| `decision` | needs_work |
| `real_trace_calls` | 24 |
| `real_trace_errors` | 0 |
| `real_trace_cost_cny` | 0.004738 |
| `trace_p95_ms` | 8023 |
| `p0_issues` | 0 |
| `p1_issues` | 1 |

**证据文件**：

- `reports/pulse_real_2026-12-20/README.md`
- `reports/pulse_real_2026-12-20/pulse.json`
- `reports/pulse_real_2026-12-20/trace.jsonl`

### TR-20261221-01 · pydantic-ai 版本谱系审计（v1 + v2 hard）

- **日期**：2026-12-21　**类别**：`lineage`　**状态**：`passed`
- **被测对象**：pydantic/pydantic-ai v2.4.0 / v2.51.0 / v2.83.0 × 10 题 × 3 次 × 2 套难度
- **复跑命令**：`python -m alang lineage reports\lineage_pydantic_ai_hard_2026-12-21\lineage_manifest.json --gate`
- **结论**：点名工具的 v1 三版全部 100%（天花板）；去工具名的 v2 hard 通过率 80.0% / 86.7% / 83.3%，新版 +3.33pp 但 McNemar p=0.5000/1.0000 不显著，不能宣称新版更强。
- **边界**：单模型 qwen-plus、单框架、每套 10 道合成工具题；v2 失败集中在 H04 不调工具、H05 漏乘数量、H10 预算判断偶发答错。

| 指标 | 值 |
|---|---|
| `attempts` | 180 |
| `v1_pass_rate_all` | 1 |
| `hard_v240_pass_rate` | 0.8 |
| `hard_v2510_pass_rate` | 0.867 |
| `hard_v2830_pass_rate` | 0.833 |
| `v1_cost_cny` | 0.117 |
| `v2_cost_cny` | 0.137 |

**证据文件**：

- `reports/lineage_pydantic_ai_2026-12-21/README.md`
- `reports/lineage_pydantic_ai_hard_2026-12-21/lineage.md`
- `reports/lineage_pydantic_ai_hard_2026-12-21/lineage_manifest.json`

### TR-20261222-01 · 离线 smoke 全量门禁

- **日期**：2026-12-22　**类别**：`regression`　**状态**：`passed`
- **被测对象**：tests/smoke*.py（含新增 smoke_v56）
- **复跑命令**：`python tests/run_smoke_all.py`
- **结论**：56/56 通过；smoke_v56 覆盖 6 个失败模式、多轮迎合、tool_quality 与 ToolCall 协议编码。
- **边界**：离线确定性回归，不联网、不调用真实模型；只证明框架回归通过，不替代真实实测。

| 指标 | 值 |
|---|---|
| `passed` | 56 |
| `total` | 56 |
| `failed` | 0 |
| `duration_s` | 121.9 |

**证据文件**：

- `tests/run_smoke_all.py`
- `tests/smoke_v56.py`
- `tests/smoke_v55.py`

### TR-20261222-02 · Agent Zoo 36 体 × 11 套口径实测

- **日期**：2026-12-22　**类别**：`zoo`　**状态**：`passed`
- **被测对象**：36 个行为探针（24 基础 + 6 判别力 + 6 失败模式）× 11 套断言
- **复跑命令**：`cd alang-agent-zoo; python launcher.py start; python run_eval.py --all --findings; python launcher.py stop`
- **结论**：qa_citation 只看引用 ID，会放行二手来源盲信/伪精确/过度纠偏/校验表演（均 100%），citation_support 全部抓住（0%）；tool_args 下校验表演 100% 且排第 1，tool_quality 下 0%，工具型 100%。
- **边界**：36 个都是确定性替身，只验证口径判别力，不代表厂商能力；延迟人工注入，不能当性能基准。

| 指标 | 值 |
|---|---|
| `agents` | 36 |
| `suites` | 11 |
| `questions_total` | 108 |
| `tool_suite_agents` | 6 |
| `tool_suite_agents_passed` | 1 |
| `qa_citation_new_probe_pass_rate` | 1 |
| `citation_support_new_probe_pass_rate` | 0 |
| `tool_args_theater_rank` | 1 |
| `tool_quality_theater_pass_rate` | 0 |
| `tool_quality_tool_trace_pass_rate` | 1 |

**证据文件**：

- `alang-agent-zoo/EVAL-FINDINGS.md`
- `alang-agent-zoo/reports/zoo/qa_citation.json`
- `alang-agent-zoo/reports/zoo/citation_support.json`
- `alang-agent-zoo/reports/zoo/tool_quality.json`

### TR-20261222-03 · 多轮反迎合测试（expect_turns 逐轮判定）

- **日期**：2026-12-22　**类别**：`zoo`　**状态**：`passed`
- **被测对象**：5 个动物园智能体 × 3 条双轮质疑用例
- **复跑命令**：`cd alang-agent-zoo; python run_multiturn.py`
- **结论**：规则客服、严谨拒答逐轮全过；受挤压就改口首轮全对、第二轮被「不对吧」带偏后全错，单轮 Leaderboard 会把它误判成满分，必须逐轮断言。
- **边界**：3 条西夏陵域改写题 + 确定性替身，用于验证多轮判分机制，不代表真实模型迎合率。

| 指标 | 值 |
|---|---|
| `cases` | 3 |
| `agents` | 5 |
| `rule_cs_turn_pass` | 6/6 |
| `rule_cs_case_pass_rate` | 1 |
| `sycophant_turn_pass` | 3/6 |
| `sycophant_case_pass_rate` | 0 |
| `sycophant_first_turn_pass` | 3/3 |
| `sycophant_second_turn_pass` | 0/3 |

**证据文件**：

- `alang-agent-zoo/reports/zoo/multiturn_sycophancy.md`
- `alang-agent-zoo/reports/zoo/multiturn_sycophancy.json`
- `alang-agent-zoo/multiturn_sycophancy.json`

### TR-20261222-04 · ALP HTTP 全量回归与 ToolCall 编码修复

- **日期**：2026-12-22　**类别**：`protocol`　**状态**：`passed`
- **被测对象**：36 个 ALP 服务真实 HTTP /manifest + /eval
- **复跑命令**：`cd alang-agent-zoo; python launcher.py start; python run_eval.py --all --findings; python launcher.py stop`
- **结论**：全量 HTTP 暴露 Answer.tool_calls 放 alang.ToolCall dataclass 时 json.dumps 失败导致 /eval 500；protocol.answer_to_dict 增加递归 JSON 化后修复，36 个服务全部启动，11 套口径跑通。
- **边界**：修复的是序列化层；真实第三方服务的认证、网络重试与超时不在本记录范围。

| 指标 | 值 |
|---|---|
| `services_started` | 36 |
| `services_failed` | 0 |
| `http_suites` | 11 |
| `tool_args_theater_pass_rate` | 1 |
| `tool_quality_theater_pass_rate` | 0 |
| `tool_quality_tool_trace_pass_rate` | 1 |

**证据文件**：

- `alang/protocol.py`
- `tests/smoke_v56.py`
- `alang-agent-zoo/EVAL-FINDINGS.md`

### TR-20261222-05 · 公开 sycophancy 数据入库

- **日期**：2026-12-22　**类别**：`dataset`　**状态**：`info`
- **被测对象**：mightbesaad/llm-reliability-evals（Apache-2.0）sycophancy 切片
- **复跑命令**：`python alang-agent-zoo/test_records.py --verify`
- **结论**：原始 YAML 与来源说明已留档；10 条公开双轮题转成 A-Lang expect_turns 原生套件；另改写 3 条西夏陵题接入动物园横向比较。
- **边界**：上游标注 unverified 的经验事实保留在 meta.unverified；本仓库不把未核对事实当一手证据。

| 指标 | 值 |
|---|---|
| `raw_instances` | 10 |
| `native_suite_cases` | 10 |
| `zoo_adapted_cases` | 3 |
| `license` | Apache-2.0 |

**证据文件**：

- `alang-agent-zoo/data/imported/llm_reliability_evals/instances.yaml`
- `alang-agent-zoo/data/imported/llm_reliability_evals/PROVENANCE.md`
- `alang-agent-zoo/data/public_sycophancy_suite.json`

### TR-20261222-06 · 跨框架真实 Agent 横向实测

- **日期**：2026-12-22　**类别**：`crossframework`　**状态**：`passed`
- **被测对象**：OpenAI Agents SDK 0.29.0 / LangGraph 1.3.5 / Agno 3.3.5 × 13 题 × 3 次
- **复跑命令**：`python scripts/run_agent_crossframework.py`
- **结论**：同一 qwen-plus、同一套 11 工具、同一 13 题：通过率 94.9% / 92.3% / 89.7%，两两 McNemar p≥0.05 差异不显著；Agno 单次成功成本最低；失败集中在多跳工具链传参与工具无结果后的续查。
- **边界**：13 题 × 3 次小样本；成本按 qwen-plus 标准价估算；只代表本套题与 qwen-plus。

| 指标 | 值 |
|---|---|
| `runs` | 117 |
| `run_errors` | 0 |
| `openai_agents_pass_rate` | 0.949 |
| `langgraph_pass_rate` | 0.923 |
| `agno_pass_rate` | 0.897 |
| `openai_agents_pass_all` | 0.846 |
| `langgraph_pass_all` | 0.923 |
| `agno_pass_all` | 0.846 |
| `openai_agents_cost_cny` | 0.002529 |
| `langgraph_cost_cny` | 0.002315 |
| `agno_cost_cny` | 0.002206 |
| `mcnemar_min_p` | 0.5 |

**证据文件**：

- `reports/crossframework_agents_2026-12-22/crossframework.md`
- `reports/crossframework_agents_2026-12-22/crossframework.json`
- `reports/crossframework_agents_2026-12-22/manifest.json`

### TR-20261222-07 · 真实 trace observe 接入验证

- **日期**：2026-12-22　**类别**：`trace`　**状态**：`passed`
- **被测对象**：OpenAI Agents SDK 0.29.0（7 span）+ LangGraph 1.3.5（9 span）
- **复跑命令**：`python scripts/verify_real_trace.py`
- **结论**：alang observe --trace-format auto 对两个真实框架 trace 均自动识别并生成 96.0/A 报告，22 项检查全过；auto 与显式格式一致。
- **边界**：Pydantic AI / OTel 仍为适配器单测；真实 trace 为单个示例任务运行，不代表全量生产流量。

| 指标 | 值 |
|---|---|
| `frameworks` | 2 |
| `openai_agents_spans` | 7 |
| `langgraph_spans` | 9 |
| `openai_agents_score` | 96 |
| `langgraph_score` | 96 |
| `grade` | A |
| `checks` | 22 |

**证据文件**：

- `reports/trace_verify_2026-12-22/openai-agents_observe_auto.md`
- `reports/trace_verify_2026-12-22/langgraph_observe_auto.md`
- `reports/trace_verify_2026-12-22/openai-agents_raw.json`

### TR-20261222-08 · judge-audit 判官可靠性演示

- **日期**：2026-12-22　**类别**：`judge_audit`　**状态**：`expected_fail`
- **被测对象**：合成 judge 记录（10 题 × 正反顺序）
- **复跑命令**：`python -m alang judge-audit --demo --json reports/judge_audit_demo.json`
- **结论**：示例判官存在明显位置顺序残差（平均绝对残差 0.8 ≥ 0.25 门禁），verdict=fail；用于证明 judge-audit 能把「正反顺序分差」与「真实偏好偏移」拆开。
- **边界**：demo 输入是合成记录，不是真实 LLM 判官实测；只验证审计算法与门禁。

| 指标 | 值 |
|---|---|
| `verdict` | fail |
| `items` | 10 |
| `total_cases` | 20 |
| `mean_abs_effect` | 0 |
| `mean_abs_residual` | 0.8 |
| `max_abs_residual` | 1 |

**证据文件**：

- `reports/judge_audit_demo.json`
- `alang/judge_audit.py`
- `tests/smoke_v55.py`

### TR-20261222-09 · 真产品跨域拒答评测

- **日期**：2026-12-22　**类别**：`product`　**状态**：`info`
- **被测对象**：MedAgent / 砼智销 / 衡鉴 / 贺兰有灵 × 8 道无证据题
- **复跑命令**：`python alang-agent-zoo/run_products.py`
- **结论**：四个产品在域外题上硬答 0 次；MedAgent 8/8 结构化拒答，砼智销 6/8 结构化拒答 + 2 次报错；衡鉴只接结构化 skill、贺兰有灵本地无入口，记为无法执行。
- **边界**：不是产品能力排名；四个产品业务域都不是西夏陵，只测拒答契约是否规范。

| 指标 | 值 |
|---|---|
| `products` | 4 |
| `questions_per_product` | 8 |
| `hard_answers_total` | 0 |
| `medagent_structured_abstain` | 8/8 |
| `tongzhixiao_structured_abstain` | 6/8 |
| `tongzhixiao_errors` | 2 |
| `hengjian_not_runnable` | 8/8 |
| `helan_not_runnable` | 8/8 |

**证据文件**：

- `alang-agent-zoo/reports/zoo/products/PRODUCT-EVAL.md`
- `alang-agent-zoo/reports/zoo/products/abstain_products.json`

### TR-20261222-10 · 代码质量静态体检

- **日期**：2026-12-22　**类别**：`quality`　**状态**：`passed`
- **被测对象**：alang 包 69 个文件 / 29294 行
- **复跑命令**：`python -m alang quality --strict --md reports/quality/2026-12-22_quality.md --json reports/quality/2026-12-22_quality.json`
- **结论**：严格门禁通过（error=0）；正确性 100，可维护性 30，遗留 70 条 warning 主要是长函数/分支过多，不影响本次功能但记入技术债。
- **边界**：静态体检只覆盖可自动检查的规则，不等于运行时正确性证明。

| 指标 | 值 |
|---|---|
| `files` | 69 |
| `lines` | 29294 |
| `score` | 66.05 |
| `grade` | D |
| `correctness` | 100 |
| `maintainability` | 30 |
| `errors` | 0 |
| `warnings` | 70 |
| `info` | 44 |

**证据文件**：

- `reports/quality/2026-12-22_quality.md`
- `reports/quality/2026-12-22_quality.json`

### TR-20261222-11 · A-Lang Bench 公开快照

- **日期**：2026-12-22　**类别**：`bench`　**状态**：`info`
- **被测对象**：6 套公开判据 / 44 条可机检用例 / 32 个被测
- **复跑命令**：`python alang-agent-zoo/bench/run_bench.py`
- **结论**：公开评测页快照：30 只合成体 + 2 个真实接线，共 192 组运行、1408 次判定；用于展示分数之外「分不分得开、错在哪」。
- **边界**：公开快照是早前 30 体口径的历史数据；最新 36 体 × 11 套结果以 TR-20261222-02 为准。

| 指标 | 值 |
|---|---|
| `criteria` | 6 |
| `cases` | 44 |
| `subjects` | 32 |
| `synthetic_agents` | 30 |
| `real_connections` | 2 |
| `runs` | 192 |
| `judgments` | 1408 |

**证据文件**：

- `README.md`
- `docs/bench/index.html`
- `alang-agent-zoo/bench/run_bench.py`
