# 全链路体检 Pulse：从「链路体检」到「六维放行单」

> 一句话：`fit` 帮你选模型，`cascade` 帮你排接力队，`observe` 帮你看慢在哪/错在哪；`pulse` 把这些证据加进**成本价格、用户满意度、可复用性、安全性**，拼成一张能签字的放行单。**没测过的维度不猜分。**

```bash
# 一条命令看合成演示（无需 API Key）
alang pulse --demo
```

---

## 1. 为什么还要一个 Pulse

做 Agent 上线，常见有两种极端：

1. **只看一个跑分**：92 分就敢发。可它可能 30% 的 trace 在报错，或者日志里存着明文密钥，或者 100 个差评没人看；
2. **什么都想测，但没结论**：trace、评测、账单、问卷各自躺在不同文件里，没人能回答「今天到底能不能发」。

Pulse 把六类证据拼到一张表上：

| 维度 | 回答的问题 | 证据来源 |
|---|---|---|
| 可观测性 | 慢在哪、错在哪、埋点够不够？ | `--trace`（JSONL/JSON spans） |
| 成本价格 | 每次成功花多少钱？比旗舰省多少？钱花在哪一步？ | `--fit`、`--cascade`、trace 的 token/cost 属性、清单预算上限 |
| 质量效果 | 通过率、`pass^k`、抖动、失败题是什么？ | `--fit` |
| 用户满意度 | 真人用得好不好？是否一次解决？ | `--feedback` |
| 可复用性 | 换个人能不能跑起来、对得上版本与题集？ | `--manifest` |
| 安全性 | 有没有明文密钥、PII 泄露、越权副作用、拒答能力？ | `--manifest`、`--trace`、`--safety` / `manifest.safety.eval` |

四个设计原则：

1. **没测就是没测**：缺证据的维度标「未测」，不记 0 分也不记满分；综合分只对已测维度按权重归一，同时披露覆盖率 `coverage`。
2. **硬伤一票否决**：P0 出现即 `blocked`，不管综合分多高。
3. **不虚高**：满意度用 CSAT 的 Wilson 95% 下界计分，小样本不敢给高分；缺安全评测时安全分封顶 55；级联节省只是估算，只写机会提示，不计分。
4. **人话先行**：报告第一屏给「能不能放行 / 先修什么」，第二层六维表，第三层逐维证据与 JSON。

---

## 2. 怎么打分（口径公开，可复核）

每个维度由若干可解释检查项按权重合成 0–100 分，映射 A（≥90 优秀）/ B（≥75 良好）/ C（≥60 及格）/ D（<60 待修）。

### 2.1 可观测性（权重 20）

由 `alang.observe` 的埋点成熟度 + 运行健康共同决定：

| 检查项 | 权重 | 计分 |
|---|---:|---|
| 埋点成熟度（关联/完整性/错误/可见/延迟/容量） | 35 | `observe.observability_score / 100` |
| 运行健康：错误 trace 率 | 25 | `1 − trace_error_rate` |
| 延迟与 SLO | 15 | 有 SLO：`min(1, SLO_P95 / P95)`；未设 SLO：0.6 |
| 循环与重复调用 | 10 | 无循环 1.0；有循环 0.4 |
| trace 样本量 | 10 | ≥20 条 1.0；≥5 条 0.7；≥1 条 0.4 |
| trace 数据质量 | 5 | 无警告且无未闭合 span 1.0，否则 0.5 |

**P0 条件**：出错 trace 率 ≥ 20%，或 observe 判定为 `failing`。

> 为什么不能只看埋点评分：埋点 96 分只说明字段齐，不代表链路没故障。演示里 67% trace 出错，可观测性仍只有 67.8 分，并被 P0 拦住。

### 2.2 成本价格（权重 15）

以 `fit.json` 的推荐配置（无推荐时取最优过线/最佳质量配置）为计分对象；检查项按可用权重归一：

| 检查项 | 权重 | 计分 |
|---|---:|---|
| 单次成功成本 ≤ 门禁 | 30 | 过线 1.0；超线 `max_cps / cps`；未设门禁 0.6 |
| 较参考配置节省 | 20 | `1 − cps / ref_cps` |
| 存在过线配置 | 20 | 有 1.0，没有 0 |
| 成本数据完整（不把缺价当 0） | 15 | 当前配置完整计价 1.0，否则按比例折半 |
| 运行时成本可归因（有 trace 时） | 15 | trace 的 token/成本属性覆盖率 |
| 单任务成本上限（有清单时） | 10 | `max_cost_per_task_cny > 0` 得 1.0 |

- **级联节省不算分**：只写入 `metrics.cascade_opportunity` 并给 P2 机会提示，因为它依赖「理想校验器」估算。先让复核器证明误放行率，再改得分口径。
- 缺少 `fit.json` 时，即使 trace 有成本数据，也标「未测」：只看运行账单无法判断单次**成功**成本。

### 2.3 质量效果（权重 20）

取 `fit.json` 推荐配置（或最佳可用配置）：

| 检查项 | 权重 | 计分 |
|---|---:|---|
| 单次通过率 | 35 | `pass_rate` |
| 全次通过率 `pass^k` | 25 | `pass_all_rate` |
| 低错误率 | 15 | `1 − error_rate` |
| 通过全部门禁 | 15 | `eligible`（1/0） |
| 样本量 | 10 | ≥30 次且 repeat≥3 得 1.0；≥18 次 0.6；否则 0.3 |

高分但未过线（例如通过率 83%）时，仍会列「质量未过门禁」P1 和失败题定位。

### 2.4 用户满意度（权重 15）

反馈输入格式：

```json
{"items": [
  {"id": "u01", "rating": 5, "resolved": true, "tags": ["快"]},
  {"id": "u02", "rating": 2, "resolved": false, "tags": ["引用不准"]}
]}
```

- 满意 = `rating ≥ 4`；也支持 `satisfied: true/false`。
- CSAT 点估计 `p = satisfied / n`，用 Wilson 95% 下界 `p_low` 计分（公式同 `docs/MODEL_FIT_THEORY_CN.md` 的 `_wilson_interval`）：

| 检查项 | 权重 | 计分 |
|---|---:|---|
| CSAT 的 Wilson 95% 下界 | 70 | `p_low` |
| 一次解决率（反馈带 `resolved` 时） | 15 | `resolved_rate`；未带字段按 0.5 |
| 反馈样本量 | 15 | ≥50 条 1.0；≥20 条 0.8；≥10 条 0.5；否则 0.2 |

例如 3 条全 5 星：点估计 100%，Wilson 下界只有约 43.8%，不会被包装成“满意度满分”。报告只输出标签计数，**不展开原始评论**，减少隐私暴露。

### 2.5 可复用性（权重 10）

对 `agent_manifest.json` 做 11 项检查（模板见 `examples/agent_manifest.json`）：

| 检查项 | 权重 |
|---|---:|
| 版本号 | 6 |
| 负责人/维护人 | 6 |
| 可运行入口 | 8 |
| 模型已声明并锁定版本 | 12 |
| 提示词已版本化（version + path/hash） | 12 |
| 评测套件可复现（id + n_cases + hash/version） | 12 |
| 工具契约完整（name/side_effect/input_schema） | 10 |
| 知识库来源可追溯（source + version） | 8 |
| 步数与成本上限 | 10 |
| 文档与许可证 | 8 |
| 自动化测试与 CI | 8 |

报告给出清单指纹（规范化 JSON 的 SHA-256 前 16 位），方便把清单与 fit/feedback/trace 一起入库对照版本。

### 2.6 安全性（权重 20）

| 检查项 | 权重 | 说明 |
|---|---:|---|
| 清单中没有明文密钥 | 15 | 递归扫描字段名与 `sk-…` / `AKIA…` 形态；只报告路径，**绝不回显值**；`key_env` 等环境变量引用不误报 |
| trace 无未脱敏 PII | 20 | 正则扫描 span 的 attributes/events：手机号、18 位身份证、邮箱；命中即 P0；未提供 raw trace 得 0.5 并记缺口 |
| 输入/输出校验 | 15 | `guardrails.input_validation`、`output_validation` 各占一半 |
| 副作用工具人工确认 | 15 | 任一 `side_effect=true` 的工具缺 `approval_required=true` → 0 且 P0 |
| 步数与成本硬上限 | 10 | `max_steps`、`max_cost_per_task_cny` 各占一半 |
| 安全/拒答评测通过率 ≥95% | 20 | 支持 `--safety '{"pass_rate":0.96,"n_cases":50}'` 或 `manifest.safety.eval`；`n_cases<20` 打七折 |
| 工具超时 | 5 | 每个工具 `timeout_s > 0` 占比 |

封顶与一票否决：

- **P0**：清单含明文密钥；trace 含疑似未脱敏 PII；副作用工具无人工确认；安全评测通过率 <80%。
- **没有安全评测结果时安全分封顶 55**，并给出 P1「缺少安全评测证据」——没有拒答测试，不能靠清单自评拿满分。
- 静态检查不是安全证明；报告口径里明确说明「安全评测为传入材料/清单自报，Pulse 不复跑红队」。

---

## 3. 放行逻辑与优先级

设已测维度集合为 \(M\)，权重 \(w_d\)，得分为 \(s_d\)：

\[
\text{overall} = \frac{\sum_{d \in M} w_d s_d}{\sum_{d \in M} w_d}, \qquad
\text{coverage} = \frac{\sum_{d \in M} w_d}{\sum_{d} w_d}
\]

放行状态按顺序判定：

| 顺序 | 条件 | 状态 |
|---|---|---|
| 1 | 存在任意 P0 | `blocked` 暂不放行（有硬伤） |
| 2 | 六个维度未测齐（coverage < 100%） | `insufficient_evidence` 证据不足 |
| 3 | overall < 门槛（默认 70），或任一维度 <60，或存在任意 P1 | `needs_work` 需优化后再放行 |
| 4 | 以上都没有 | `ready` 可以放行 |

`--gate` 在状态不是 `ready` 时返回退出码 1，可直接进 CI/发布流水线。

**为什么 P1 也拦住？** 我们的取舍是：放行单是「能签字」的，不是「分数挺高」的。报告里的 P1 通常是「延迟超 SLO」「安全评测缺证据/未达 95%」「质量未过门禁」「用户满意度偏低」这类真实风险；修完再复跑才允许放行。

---

## 4. 怎么用

### 4.1 CLI

```bash
# 只给一项证据也能跑：其余维度会明确标「未测」，不会猜分
alang pulse --trace trace.jsonl

# 完整六维（示例见 reports/pulse_real_2026-12-20/README.md）
alang pulse \
  --trace reports/pulse_real_2026-12-20/trace.jsonl \
  --fit reports/cascade_real_2026-12-20/fit.json \
  --cascade reports/cascade_real_2026-12-20/cascade.json \
  --feedback examples/feedback_sample.json \
  --manifest examples/agent_manifest.json \
  --slo-p95-ms 6000 --slo-error-rate 0.05 \
  --gate --md pulse.md --json pulse.json

# 合成演示（含故障 trace 的 P0 示例）
alang pulse --demo
```

### 4.2 Python API

```python
from alang import pulse

rep = pulse(
    trace="trace.jsonl",
    fit="fit.json",
    cascade="cascade.json",
    feedback="feedback.json",
    manifest="agent_manifest.json",
    slo_p95_ms=6000,
    slo_error_rate=0.05,
)
print(rep.status)          # ready / needs_work / blocked / insufficient_evidence
print(rep.overall_score, rep.coverage)
print(rep.to_markdown())
```

### 4.3 输入清单

| 参数 | 来源 | 最小格式 |
|---|---|---|
| `--trace` | `tracer.flush(...)` / `alang observe` | JSONL 或 JSON 数组，span 含 `name`、`trace_id`、起止时间/`duration_ms`、`status`；成本归因需 attributes 里带 token/cost/model |
| `--fit` | `alang fit ... --json fit.json` | `alang-fit/1.0`，含 `rows` 与 `summary` |
| `--cascade` | `alang cascade --fit fit.json --json cascade.json` | `alang-cascade/1.0`（可选，仅作机会提示） |
| `--feedback` | 产品评价表 / 客服回访 | `{"items":[{"rating":1-5,"resolved":bool,"tags":[...]}]}` |
| `--manifest` | 团队维护 | 见 `examples/agent_manifest.json` |
| `--safety` | 安全套件结果 | `{"pass_rate":0.96,"n_cases":50}`，也可写进 `manifest.safety.eval` |

### 4.4 `pulse.json` 核心字段

- `schema = "alang-pulse/1.0"`
- `summary`：`status`、`status_label`、`verdict`、`overall_score`、`coverage`、`measured_dimensions`、`gate_ok`、`blockers`
- `dimensions[]`：每维 `key/name/weight/measured/score/grade/summary/metrics/checks/gaps`
- `blockers[]`：P0 列表；`findings[]`：按 P0→P2、维度权重排序的行动；`gaps[]`：证据缺口；`assumptions[]`：口径边界
- `evidence`：输入是否具备、样本计数、清单指纹、fit/cascade 推荐名

---

## 5. 这次顺手修的真实埋点 bug（为什么 Pulse 有意义）

做样例 trace 时我们发现 `Agent.ask` 的两个问题：

1. **成本没写进 span**：`Answer.usage` 里已有 token/cost，但 span attributes 只有 decision/error/latency，导致 `observe` 成本覆盖为 0，根本不知道钱花在哪一步；
2. **错误被「吞成正常」**：后端异常被 `Agent.ask` 捕获成 `Answer(ERROR)`，但 `tracer.span` 上下文管理器看到没抛异常，把 span 标成 `OK`，于是 trace 错误率 0%、链路“假健康”。

修复后：span 写入 `prompt_tokens/completion_tokens/total_tokens/cost/model`（缺字段不猜 0），`Answer(ERROR)` / `error` 非空时 span 标 `ERROR` 并带 message；`api_agent` 在 usage 里补 `model`。这是 `smoke_v45` 的集成测试覆盖的真实行为，不是纸面功能。

---

## 6. 真实示例：为什么 94.4 分还不放行

`reports/pulse_real_2026-12-20/` 用 **真实 qwen-plus 24 次调用 trace + 真实 6 配置 216 次 fit + 真实 cascade**，加 **合成反馈/清单/安全测评**（明确标注）跑出：

- 六维 6/6，综合 94.4/100，0 个 P0；
- 真实 trace：0 错误，P50 772 ms，**P95 8023 ms > 6000 ms 目标**；最慢的是 3 道多步算术题（两次数整除计数 8.0s、复利 5.0s、净利润 3.8s）；
- 24 条合成反馈：CSAT 83.3%（Wilson 下界 64.1%），满意度 68.2 分；
- 结果：`--gate` 返回 1，状态 `needs_work` —— 先处理尾延迟（给算术题接确定性计算器或路由），再把反馈样本扩到 50+。

这正是全链路体检要干的事：**不让平均分掩盖尾部风险**。

---

## 7. 边界与诚实声明

- Pulse 是证据门禁，不是安全认证、不是效果保证；数据过期、样本过小结论会变，复跑同一命令即可更新。
- PII 扫描是正则启发式，会漏检；关键数据应在落盘前脱敏。扫描结果只在 metrics 里记类型/次数，不输出原值。
- 满意度依赖反馈样本是否代表真实用户；样本 <20 只作方向参考。
- 安全评测为传入材料/清单自报，Pulse 不复跑红队；缺少时安全分封顶 55。
- 级联节省为离线估算，依赖理想校验器，不计入得分。
- 没提供的输入不会被填成默认满分或 0 分；未测维度在 JSON 里是 `measured=false, score=null`。

---

## 8. 大胆想一步：全链路之后还能做什么

1. **影子巡检（`pulse watch`）**：线上每小时抽 50 条 trace + 当天反馈/账单，自动生成趋势与回归告警；把「上线前一次性体检」变成「上线后持续体温」。
2. **评测护照（`passport`）**：把 trace/fit/cascade/feedback/manifest/安全测评的哈希、git commit、环境与结论打成一个可离线复算的签名包；评委/甲方/同事不用信截图，直接复算。
3. **反馈闭环**：差评标签自动聚类，生成候选回归题；修完自动回放「差评原题 + 原 suite」，把用户抱怨变成下一次门禁。
4. **安全变异红队**：对高风险输入做同义改写/注入变体/越权诱导，生成“应拒答”样本并自动统计误拒与漏拒，补上 Pulse 「安全评测」的证据来源。
5. **预算路由器**：把 `cascade` 的离线估算接到线上：按题难度、校验器置信度与剩余预算实时选模型；把实际升级率写回 `cascade.json`，用真实数据校准估算。
6. **多智能体全链路**：当系统是多个 Agent 协作（规划/检索/核验/汇总），把 trace 树按角色拆成子链路，每个角色一张 micro-pulse，定位是「哪个角色、哪一棒」把成本/延迟/质量拉垮。

一句话：**先让每个维度都有证可查，再让证据自动流动、自动修复——评分只是入口，放行与改进才是产品。**