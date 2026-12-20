# 够用线 Model Fit：不选最贵的，选「过线且每次成功最便宜」的

> 一句话：未来大多数需求不需要最贵的旗舰模型，而是需要一个**稳定够用、总账更省**的配置。A-Lang 的 `fit` 用你自己的题集，把「模型 + 提示词 + 工具 + 技能包 + 校验器」当成一个完整配置来实测，先过质量与可靠性门槛，再选**单次成功成本最低**的那个。

这不是通用模型榜单。它回答的是你产品里的具体问题：

> 在这批题、这套断言、这个延迟/错误率要求下，哪个配置能稳定过线，并且每次成功最便宜？

理论推导（约束最优化、成功成本公式、`pass^k`、Wilson 置信区间、样本量、级联盈亏平衡、边界反例）见配套文档：[`MODEL_FIT_THEORY_CN.md`](MODEL_FIT_THEORY_CN.md)。

---

## 1. 为什么单看模型分数会选错

传统评测常给出一个 `pass@1` 和一个 token 单价，然后建议你「加钱换旗舰」。真实上线后会在三处翻车：

1. **只跑一次，看不见抖动**
   同一道题连跑 3 次可能时过时不过。单次 90 分可能是「偶尔答对」，生产要的是每次都过。
2. **只比 token 单价，不算失败成本**
   便宜模型答错后要重试、返工、人工兜底。真正该比的是 **总成本 ÷ 通过次数**，失败调用也要算钱。
3. **只换模型，不测技能包和脚手架**
   很多任务给中端模型补上技能包、结构化输出和确定性校验后就能过线；直接换旗舰只是把成本抬上去。

`fit` 把这三件事变成硬门槛和排序规则，不靠感觉。

---

## 2. 60 秒看效果（合成演示，不是真实模型跑分）

```bash
python -m alang fit --demo
# 或离线安装后：alang fit --demo
```

演示用 3 个合成配置 × 12 题 × 每题 3 次，故意让「小模型 + 技能包」在第 12 题只过第 1 次，用来展示抖动与成功成本：

| 配置 | 通过率 | 全次通过率(pass³) | 抖动率 | 单次成功成本 | 月成本(1 万次) | 过线 |
|---|---|---|---|---|---|---|
| 小模型 + 技能包 | 94.4% | 91.7% | 8.3% | ¥0.002118 | ¥20.00 | ✅ |
| 中模型（裸跑） | 100.0% | 100.0% | 0.0% | ¥0.0100 | ¥100.00 | ✅ |
| 旗舰模型（参考） | 100.0% | 100.0% | 0.0% | ¥0.0600 | ¥600.00 | ❌（成功成本 > ¥0.02） |

**结论：推荐「小模型 + 技能包」**——通过率 94.4%、全次通过率 91.7%，单次成功成本 ¥0.002118，相比旗舰省 **96.5%** 成功成本；按月 1 万次估算，月成本 ¥20 vs ¥600，省 ¥580。

报告同时给出**升级路由预览（估算上限）**：便宜配置先走、失败才升级旗舰，通过率回到 100%，单次成功成本约 ¥0.005333，相比纯旗舰省 91.1%。注意这是上限估算，前提是失败能被确定性校验识别；详见第 6 节。

> ⚠️ 演示数据是合成的，只用于展示口径，不代表任何真实模型成绩。

---

## 3. 四个核心指标

| 指标 | 公式 | 说明 |
|---|---|---|
| **单次通过率** `pass_rate` | 通过次数 ÷ 总试次数 | 每题重复 `repeat` 次后全部计入；回答「一次能不能过」 |
| **全次通过率** `pass_all_rate` | 每题都通过的题数 ÷ 总题数 | 经验版 `pass^k`：同一题重复 k 次全部通过才算稳；回答「能不能一直过」 |
| **抖动率** `flaky_rate` | 既有通过又有失败的题数 ÷ 总题数 | 同一题时好时坏的比例；越高越不适合无人值守上线 |
| **单次成功成本** `cost_per_success` | 总成本 ÷ 通过次数 | 失败调用、重试、升级前的尝试都算成本；比 token 单价真实 |

此外还报告：错误率、平均延迟、P95 延迟、总 token、总成本、月成本（给了 `volume` 时）。P95 使用线性插值；延迟缺失不会冒充 0 ms，但也不会被纳入样本。

**不确定性与失败定位（v0.19.10 新增）：**

- 每行带 `pass_rate_ci` 与 `pass_all_rate_ci`：Wilson 95% 置信区间，Markdown 表里显示为 `通过率 [95%CI]`；小样本的 100% 不会被写成“绝对稳定”。
- 如果推荐配置的 Wilson 下界低于 `min_pass_rate`，报告会加“样本量提醒”，提示放量前加题或多跑几轮。
- 每行带 `failed_cases`：列出未全过的题 `id`、标签、`passed_attempts/attempts`、是否抖动、错误数与首个失败样本（截断）；Markdown 会生成“**失败题定位**”。
- `repeat=1` 时报告会提醒看不出抖动；生产选型建议 `repeat>=3`。

**成本诚实原则**：成本来自每次 `Answer.usage["cost"]`。只要有一次尝试没有有限非负的 `cost`，这个配置就标记为「成本数据不完整」：不会把缺失当 0，也不会让它参与「成功成本最低」的推荐或路由预览。

---

## 4. 推荐规则：先过线，再省钱

### 4.1 硬门槛

`FitRequirement` 中的每一项都是硬门槛，未满足任意一项就不进入候选：

- `min_pass_rate`（默认 `0.90`）：最低单次通过率
- `min_pass_all_rate`（默认不设）：最低全次通过率；生产建议设 `0.80+`，演示设为 `0.90`
- `max_error_rate`（默认 `0.05`）：最高错误率（`Answer.error=True` 的调用占比）
- `max_p95_ms`（默认不设）：P95 延迟上限
- `max_cost_per_success`（默认不设）：单次成功成本上限
- `max_monthly_cost`（默认不设）：月成本上限，需要同时给 `volume=月请求量`
- `min_assertion_tier`（默认 `medium`）：断言档位下限

### 4.2 排序

1. 所有门槛都满足 → 进入候选。
2. 候选里成本完整的配置 → 选 `cost_per_success` 最低者；相同则比 P95 更低、通过率更高。
3. 如果没有成本完整的候选，但有无成本过线配置 → 只按质量/延迟推荐，并明确警告「成本数据不完整」，不声称省钱。
4. 所有配置都不过线 → `recommended=None`，给出最接近的配置与 P0 改进建议，不硬推一个上线。

参考配置（`reference`）默认取通过率/全次通过率最高、P95 更低者；也可以用 `baseline=` 显式指定（比如把旗舰作为成本对照）。

### 4.3 断言门禁

`fit` 要求每道题都有明确 `expect`，且整套断言至少达到 `medium` 档。只测「有没有返回」「有没有报错」的弱断言（`no_error`、`exists` 等）会被拒绝——它们不能当质量通过线。未知断言名会直接报错，不会静默跳过。若覆盖档位是 `medium`，报告会标注 `quality_claimed=False`，不冒充强证据结论。

---

## 5. 三种用法

### 5.1 Python：映射配置名到 Agent

```python
from alang import FitRequirement, fit_models

report = fit_models(
    {
        "小模型 + 技能包": cheap_agent,   # 例如本地 Qwen + 工具 + 确定性校验
        "中模型（裸跑）": mid_agent,       # 不挂技能，公平对照
        "旗舰（参考）": big_agent,
    },
    suite=my_suite,                   # 或 questions=[(问题, {"contains": "..."}), ...]
    repeat=3,                          # 建议 >= 3，才看得出抖动
    requirement=FitRequirement(
        min_pass_rate=0.90,
        min_pass_all_rate=0.80,
        max_error_rate=0.05,
        max_cost_per_success=0.02,
        max_p95_ms=8000,
    ),
    volume=10_000,                     # 月请求量，用于月成本与月节省
    baseline="旗舰（参考）",            # 可选：显式指定对照
)
print(report.to_markdown())
print(report.to_dict())               # schema: alang-fit/1.0
```

每个被测 Agent 的回答需要带 `usage={"cost": ..., ...}`（单位与题集自行统一，报告默认按「¥」展示）。`fit` 只支持单轮 `expect` 用例；多轮套件请先用 `run_suite` 评测，或拆成单轮任务。

### 5.2 CLI：同一题集直接比多个目标

```bash
# 最低配：先看演示
alang fit --demo --md fit.md --json fit.json

# 真实目标：同一 suite 下测多个配置（--label 与 --target 一一对应）
alang fit \
  --target local-qwen --label "小模型 + 技能包" \
  --target deepseek-v4-flash --label "中模型（裸跑）" \
  --target deepseek-v4-pro --label "旗舰（参考）" \
  --suite my_suite.json --repeat 3 --volume 10000 \
  --min-pass-rate 0.90 --min-pass-all-rate 0.80 \
  --max-error-rate 0.05 --max-cost-per-success 0.02 \
  --baseline "旗舰（参考）" --md fit.md --json fit.json

# CI 门禁：没有任何配置过线时退出码 1
alang fit --target ... --suite my_suite.json --gate

# 多厂商批量配置（密钥只写环境变量名，不写明文；推荐）
alang fit --config examples/model_fit_multivendor.json \
  --suite data/model_fit_real_suite.json --repeat 3 \
  --min-pass-rate 0.90 --min-pass-all-rate 0.80 \
  --max-error-rate 0.05 --max-cost-per-success 0.001 \
  --gate --md reports/fit.md --json reports/fit.json
```

`--config` 的 JSON 结构：

```json
{
  "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
  "key_env": "DASHSCOPE_API_KEY",
  "volume": 10000,
  "baseline": "qwen3.8-max（旗舰·参考）",
  "targets": [
    {"label": "qwen-plus（裸跑）", "model": "qwen-plus", "price": [0.8, 2.0], "max_tokens": 1200},
    {"label": "glm-5.4（裸跑）", "model": "glm-5.4", "price": [8.0, 28.0], "max_tokens": 1200}
  ]
}
```

- 顶层/单个 target 都可以写 `base_url`、`key_env`；target 可覆盖顶层。
- `price` 是 `[输入价, 输出价]`（元/百万 token）；不写则尝试用 `api_agent` 内置价格表，仍未知则成本缺失（不猜 0）。
- 可用 `system` 直接写提示词，或用 `system_file` 指向相对配置文件目录的文本文件（技能包消融时省得把长提示词塞进 JSON）。
- **安全限制**：配置里出现 `api_key` 或 `key` 明文会直接报错，要求改用 `key_env` 环境变量名。

参数表：

| 参数 | 说明 |
|---|---|
| `--demo` | 跑合成演示（非真实跑分） |
| `--target` | 可重复：`mock` / `http(s)://ALP` / 适配器字符串 |
| `--config` | 多模型 API 配置 JSON（与 `--target` 互斥；密钥只写 `key_env`） |
| `--label` | 可重复：配置显示名，建议写「模型 + 技能/脚手架」 |
| `--suite` | 推荐：suite.json，逐题 `expect` 断言 |
| `--questions` + `--expect` | 题集文件（每行一题）+ 全局断言 JSON |
| `--repeat` | 每题重复次数，默认 3 |
| `--min-pass-rate` / `--min-pass-all-rate` | 通过率 / 全次通过率下限 |
| `--max-error-rate` / `--max-p95-ms` | 错误率 / P95 延迟上限 |
| `--max-cost-per-success` / `--max-monthly-cost` | 成功成本 / 月成本上限（后者需 `--volume`） |
| `--volume` | 月请求量 |
| `--baseline` | 参考配置名 |
| `--gate` | 无过线配置时退出码 1 |
| `--md` / `--json` | 导出 Markdown / JSON |

退出码：`0` 正常（有推荐）；`1` 开了 `--gate` 且无配置过线；`2` 参数/输入/加载错误（不是被测对象的问题）。

### 5.3 接入 CI 的最小实践

```bash
# 示例：先确保有推荐，再把报告存档
alang fit --target ... --suite my_suite.json --repeat 3 --gate --md fit.md --json fit.json
```

不要只卡「总分」：把 `min_pass_all_rate`、`max_error_rate`、`max_cost_per_success` 一起卡，才能防住「单次高分、重复掉链子、月底账单爆炸」。

---

## 6. 升级路由预览：能省多少，前提是什么

当推荐配置不是参考配置、且双方成本都完整时，报告会生成 `routing_preview`：

- 假设：便宜配置先答；**只有确定性校验或低置信判定失败**时才升级到参考配置。
- 逐题逐次计算：便宜配置通过 → 只计便宜成本；失败 → 计「便宜成本 + 参考成本」。
- 输出：路由后的通过率、全次通过率、单次成功成本、相比参考的成本节省、升级率。

**它是上限估算，不是上线承诺**：

- 假设失败能够被可靠识别；未计校验器误判（假阴性/假阳性）、升级延迟、重试成本。
- 如果失败识别不可靠，便宜模型可能 confidently wrong，错误直接发给用户；或者所有题都升级，成本省不下来。
- 上线前至少要用回放集/影子流量实测：升级率、最终通过率、单次成功成本、误放行率。

---

## 7. 建议怎么读这份报告

1. **先看第一行结论**：推荐哪个配置、是否过线、省多少。
2. **再看表格的「通过率 [95%CI]」与「过线/未满足」**：点估计漂亮不等于置信下界也过线；推荐不是靠放宽门槛得来的。
3. **看 pass^k 与抖动率**：如果单次通过率漂亮但全次通过率明显更低，先修稳定性，别急着放量。
4. **看失败题定位**：哪类题、哪些题挂了，是稳定不会还是时好时坏；这直接决定下一步是加技能、换模型还是修断言。
5. **看 warnings**：样本量提醒、成本缺失、`repeat=1` 都会写在 warnings 里，不能跳过。
6. **看断言档位**：`medium` 只能按内容/证据口径解读；要宣称强质量结论，需要 `strong` 档断言。
7. **最后看路由预览与 P0/P1/P2 建议**：把它当下一步实验计划，不是已实现的收益。

常见场景的建议：

| 症状 | 先做什么 |
|---|---|
| 所有配置都不过线 | 看最接近配置差在哪；补技能包/拆小任务/加确定性校验，不要直接上旗舰 |
| 只有旗舰过线 | 检查中端模型是「裸跑」还是已挂技能与校验；做配置消融再下结论 |
| 中端模型单次高分但 pass^k 低 | 固定随机性、加校验与重试；生产门禁改看全次通过率 |
| 成本字段大量缺失 | 先补 `Answer.usage["cost"]`；缺成本时 `fit` 不会替你猜 0 |
| 成功成本偏高但单价低 | 看失败率与重试；失败调用也在计费，单次成功成本才是真账 |

---

## 8. 边界与诚实声明

- **不是通用榜单**：只比较同一题集、同一断言、同一重复次数下的实测；题集换了结论可能变。
- **演示是合成数据**：`fit_demo()` 只用于展示口径，不代表任何真实模型或真实价格。
- **成本口径由你提供**：`fit` 只汇总 `Answer.usage["cost"]`，不做价格表换算；`api_agent` 在模型命中内置价目表或显式 `price` 时会按真实 token 用量写入 `cost`，未知模型仍保持缺失，不猜 0。不同配置必须用同一币种/单位。
- **单轮限制**：多轮对话、带 suite 级自定义 `checks` 的套件暂不支持；请先用 `run_suite`，或拆成单轮题集。
- **不替你做路由**：`routing_preview` 只是估算；A-Lang 不在这里内置路由器，也不把 LLM 自评当唯一升级信号。
- **接口冻结**：`fit` 是 0.19.9 冻结线之后的新增能力（新增导出与子命令），不删除既有 API。

---

## 9. 设计依据（延伸阅读）

`fit` 的指标与筛选逻辑参考了 2025–2026 年关于智能体可靠性与成本的前沿工作：

- **τ-bench**（ICLR 2025）：提出 `pass^k`，指出单次成功率会高估生产可靠性。
- **Beyond pass@1**（arXiv:2603.29231）：重复运行可靠性衰减；`pass^k = Pr[all k trials pass]`。
- **AgentFloor**（arXiv:2605.00334）：按 **cost per passed task** 与可靠性比较模型，小开放权重模型可形成独立 Pareto 前沿，harness/工具干预很关键。
- **KDD 2026 Agentic AI Evaluation Workshop** 论文《A Framework for Evaluating Agentic Skills at Scale》：技能包能缩小廉价模型与旗舰的差距。
- **DAREBench**（arXiv:2609.06059）：精度-成本前沿随工作负载和模态变化。
- **RouteNLP**（arXiv:2604.23577）、**CRE-Router**（arXiv:2606.27457）：路由能显著降本，但依赖校准的质量估计与升级信号。
- **AgentMeter**（arXiv:2606.21140）：预算敏感评测应惩罚高成本零奖励的执行。
- **GitHub Blog（2026-06-25）**《Evaluating performance and efficiency of the GitHub Copilot agentic harness across models and tasks》：以「解决率 vs 每题成本」画配置前沿，每个配置至少跑 5 次并用 ±1σ 椭圆展示 run-to-run 方差；提醒同模型下 harness 差异也可能落在波动范围内。
- **Harness or Model?**（arXiv:2609.11987）：固定模型与任务、只换脚手架，同一模型在 Opus 4.8 上「每解决一题的成本」可差 1.3–1.6 倍。
- **Trustworthy LLM Harnesses**（Preprints.org 202610.1366）：提出成功调整指标「期望单次成功成本 = E[成本] / 正确率」，并建议画预算-成功率曲线，避免「提前失败所以看起来便宜」。
- **AgentRouter**（arXiv:2609.22951）：异构模型路由在多步智能体上可降本约 71.8% 同时保留约 97.3% 前沿质量，但依赖按步骤判断复杂度，不是静态换模型。

这些工作支持同一个产品判断：**评测对象应当是完整配置；先过质量与可靠性门槛，再在过线配置里选总账最省的；旗舰作为参考与难例回退，而不是默认。** 其中 `cost_per_success = 总成本 / 通过次数` 正是样本版的 `E[成本] / 正确率`。

---

## 10. 最小可复现命令

```bash
python -m alang fit --demo
python -m alang fit --demo --md fit.md --json fit.json
python -X utf8 tests/smoke_v43.py
```

完整回归：`python tests/smoke_v32.py`（接口冻结）、`tests/smoke_v40.py`（踩坑库）、`tests/smoke_v43.py`（够用线）。

---

## 11. 首次真实运行（2026-12-20）

项目已用阿里云百炼（DashScope）的真实模型完成首次实测：6 个配置（`qwen-flash` / `qwen-plus` / `qwen3.8-max` × 裸跑/技能包）× 12 题 × 3 次 = 216 次真实调用，实际花费约 ¥0.588。

- 推荐 **`qwen-plus（裸跑）`**：通过率 100%、全次通过率 100%，单次成功成本 ¥0.000197，较旗舰 `qwen3.8-max` 省 **96.96%**；月成本 ¥1.97 vs ¥64.95（1 万次）。
- `qwen-flash` 裸跑 75.0%；挂技能包后 88.9%（+13.9pp），但未过 90% 门禁，未被推荐。
- `qwen-plus` 挂技能包后仍 100%，但单次成功成本从 ¥0.000197 涨到 ¥0.000348（+76%），**已过线时堆技能包会抬成本**。
- 旗舰同样 100%，但单次成功成本 ¥0.006495 超过 ¥0.001 门禁，约是中端的 33 倍。

完整数据、题集与局限：[`reports/model_fit_real_2026-12-20/README.md`](../reports/model_fit_real_2026-12-20/README.md)。

同时 `api_agent` 已补齐真实 HTTP 调用、延迟计时、`usage["cost"]` 自动估算（内置 `PRICING` 或显式 `price`）以及 JSON 回答的 `raw` 解析——这样 `fit` 才能直接拿真实 API 配置来跑。

### 11.1 多厂商对比（2026-12-20，`--config` 实测）

用 `alang fit --config examples/model_fit_multivendor.json` 在 6 个裸模型上跑了同样的 12 题 × 3 次（216 次真实调用，总花费约 ¥0.946）：

| 配置 | 通过率 [95%CI] | pass³ | 抖动率 | 单次成功成本(¥) | 月成本(¥, 1 万次) | 过线 |
|---|---|---:|---:|---:|---:|---|
| **qwen-plus** | **100.0% [90.4–100.0%]** | 100% | 0% | **0.000197** | **1.97** | ✅ 推荐 |
| deepseek-v4.1-flash | 100.0% [90.4–100.0%] | 100% | 0% | 0.000512 | 5.12 | ✅ 备选 |
| qwen-flash | 80.6% [65.0–90.2%] | 75.0% | 8.3% | 0.000135 | 1.09 | ❌ 质量未过线 |
| glm-5.4 | 100.0% [90.4–100.0%] | 100% | 0% | 0.005388 | 53.88 | ❌ 成本超线 |
| kimi-k3.1-pro | 100.0% [90.4–100.0%] | 100% | 0% | 0.013339 | 133.39 | ❌ 成本超线 |
| qwen3.8-max（参考） | 100.0% [90.4–100.0%] | 100% | 0% | 0.006747 | 67.47 | ❌ 成本超线 |

- 结论不变：**`qwen-plus（裸跑）` 够用且最省**，较旗舰省 97.1%。DeepSeek-V4.1-Flash 也过线，单次成功成本约为 Qwen-Plus 的 2.6 倍，可作为第二供应商备选。
- GLM-5.4 / Kimi-K3.1-Pro / 旗舰都 100% 通过，但单次成功成本是 Qwen-Plus 的 27–68 倍；这不是说它们能力差，而是这套题和这个门禁下“过配”了。
- `qwen-flash` 这次 80.6%，失败定位显示在 `logic_truth`（答成丙，应为乙）、`finance_return`（只许输出百分数却给了算式）和 `math_discount`（2/3 抖动，末行格式不稳定）——**模型短板主要在指令遵循与简单逻辑，不是单纯算错**。
- Doubao/火山方舟未测：当前环境只确认了 `DASHSCOPE_API_KEY`（百炼已覆盖 Qwen、DeepSeek、智谱、Kimi 托管模型）与欠费 402 的 `DEEPSEEK_API_KEY`，没有可用的方舟 Key；不拿其他模型冒充豆包。若补充方舟 Key，把它按同样格式加进 `--config` 即可复测。

完整数据：[`reports/model_fit_multivendor_2026-12-20/README.md`](../reports/model_fit_multivendor_2026-12-20/README.md)。

> 下一步：如果单模型已经「够用但还想更省」，用 [`CASCADE_CN.md`](CASCADE_CN.md) 的 `alang cascade` 把 fit 的逐题证据编译成「便宜模型先答 → 校验失败再升级」的级联组合。