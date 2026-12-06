# 执行完整性契约（v0.19.1）

> 一句话：**判了才说通过。** 引擎不认识的断言、没写判分的用例、后端自报的性能，
> 都不允许被折算成一条 PASS。

这份文档规定 A-Lang 套件引擎（`alang.suite` / `alang.eval` / `alang.suitedsl`）
在「评测结果可信性」上的硬约束。它不描述指标怎么算，只描述**什么情况下不许出结论**。

---

## 1. 为什么要有这份契约

v0.19.0 的一次自检暴露了七类「静默放过」（详见 `reports/v0.19.1/REPORT.md`）：

| 现象 | 后果 |
|---|---|
| 引擎不认识的断言被跳过 | 声明 40 条、实判 32 条，报告仍显示 100% |
| 一条断言都没判的用例 | `all([])` 为 True → 直接 PASS |
| 用例 id 重复 | 报告合并/错位，看不出是同一题跑了两遍 |
| 断言值类型错（`"三条"` 当阈值） | 不报错，判定结果无意义 |
| `citation_contains` / `tool_*` 无映射 | 照 `assertions.py` 的建议写上去，反而不判 |
| 延迟采信后端自报 | 真实 400ms、自报 8ms，框架记录 8ms |
| 多轮只判末轮 | 第 2 轮答错被末轮正确盖住，判 PASS |

这些问题的共同点是：**框架给出的数字比事实更乐观**。契约的目的就是让这种情况
在结构上无法发生，而不是靠人记得检查。

---

## 2. 六条硬约束

### 2.1 断言名必须被认识

`expect` 的键要么是 `Answer.verify_answer` 支持的断言名（见 `alang.agent.ASSERT_NAMES`），
要么写进套件的 `expect_data` 声明为「纯数据」。两者都不是 → 加载期抛 `SuiteConfigError`，
并给出拼写候选（`citation_contain` → 是不是 `citation_contains`？）。

```json
{
  "id": "q1",
  "expect": {"contains": "账期 30 天", "budget_tier": 3},
  "expect_data": ["budget_tier"]
}
```

> `expect_data` 是套件级字段。被声明的字段不参与判分，但会出现在
> `metrics.expect_data` 里——跳过也要留痕。

### 2.2 判分规则只有一份

通用类型（`equals` / `contains` / `len_gte` …）走 `_COMPARATORS`；
其余断言（`tool_*` / `citation_*` / `length_lte` / `json_field` / `status` / `ok` / `error`）
走 `answer_assert`，**直接调用 `Answer.verify_answer`**。
因此「单条 `ans.verify()` 判得对」和「套件 DSL 判得对」是同一段代码，
不会出现 `assertions.py` 说 strong、引擎却丢掉它的自相矛盾。

### 2.3 空判分不允许通过

一条判分规则都没有的用例记为 `<no_checks>` 并判失败，`metrics.cases_without_checks`
计数，报告「执行完整性告警」段落写明原因。

### 2.4 值类型在加载期校验

数值断言（`citations_gte` / `length_gte` / `latency_lt` / `tool_count` …）必须是数值；
`citation_contains` 必须是字符串；`tool_arg` 必须是 `{tool,key,value}`；
`citation_exists` 必须是非空白名单。错在加载期报，不留到运行期。

### 2.5 性能只认实测

- 指标里的 `latency` 来自框架实测墙钟（`latency_source: "wall_clock"`）；
- 后端自报值另存 `latency_reported_ms` 与 `metrics.latency_reported`；
- 自报显著低于实测（< 50%）记 `latency_underreported`，报告注明「不予采信」；
- `latency_lt` 断言判的是实测值，不是自报值。

### 2.6 多轮必须说清楚判了第几轮

- 写了 `expect_turns`（与 `turns` 等长）→ 逐轮提问、逐轮判分，任一轮失败即整条失败，
  失败断言以 `T2.xxx` 前缀定位；
- 没写 → 只判末轮，但 `metrics.multi_turn.cases_last_turn_only` 会计数，
  报告的「执行完整性告警」与每条用例的备注都会写明。

```json
{
  "id": "M1",
  "input": "核验工商银行营业收入",
  "turns": ["核验工商银行营业收入", "换成净利润"],
  "expect": {"contains": "工商银行"},
  "expect_turns": [{"contains": "工商银行"}, {"contains": "工商银行"}]
}
```

---

## 3. Answer 契约

`decision` 只能是 `ANSWER / CLARIFY / ABSTAIN / REFUSE / ERROR`。
后端返回枚举外的值（例如 `BANANA`）属于契约违规：

- 该用例判失败（合成断言 `<decision_enum>`）；
- `metrics.contract_violations` 计数；
- 即使 `expect.decision` 写的也是 `BANANA`，也不会通过——**非法标签不参与判分**。

期望值写错（`decision: "ANWSER"`）不阻断执行，但在 `validate_suite()` 里给出告警。

---

## 4. 自检入口

| 入口 | 用途 |
|---|---|
| `validate_suite(suite)` | 加载/运行前静态自检，硬错误抛异常，软问题返回告警列表 |
| `alang assertions --suite <suite.json>` | 从套件自动生成元评测断言（不用手抄 expect），按最弱用例给整体档位 |
| `tools/suite_gate.py --result ... --suite ...` | 独立门禁：只读落盘结果，复核「声明 vs 实判」，可接 CI |

`--suite` 的意义：元评测（断言强度分级）与实跑必须评同一套断言。
手抄 expect 必然漂移，所以这条改成从套件读数。

**整体档位按「最弱用例」算（木桶原则）**，但负向回合除外：

- 用例 `tags` 含 `negative` / `abstain` / `refuse`，或该回合期望的
  `decision` 是 `REFUSE` / `ABSTAIN` / `CLARIFY` → 判「动作对不对」就是正确口径，
  不因为「没有引用核验」把整套拖成弱档；
- 这些用例仍逐条列出并标注「负向，不参与整体」。

例：`hengjian_v23_recheck` 12 条用例，10 条 strong；`R03`（契约行重复问）
只有 `decision + no_error` → 整体判 weak、拒绝质量结论。这不是工具太严，
而是这题的断言确实只测了动作、没测内容——补一条 `citation_exists` 即可。

---

## 5. 边界

- 契约保证「没有静默丢弃、没有空判通过、没有伪造延迟」，**不保证断言本身够强**。
  断言写得太弱（只有 `decision` + `no_error`）依然是性能榜——这是
  `alang.assertions` 的档位问题，不是执行问题。
- `answer_assert` 依赖 `Answer` 的字段（`citations` / `tool_calls` / `raw`）。
  后端若不给结构化数据，`tool_*` 断言会判失败而不是判通过——这是有意的：
  没有证据 ≠ 有证据。
- 外置 `core` 引擎无法表达原生专有断言（`tool_*` / `citation_*` / `length_lte` …）。
  这种情况下 `to_suite()` 会显式报错，要求改用原生引擎，而不是悄悄丢掉。
