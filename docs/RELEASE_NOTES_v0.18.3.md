# A-Lang v0.18.3 发布说明

**主题：计数型证据不再能换来质量结论——假引用与错参数不再被算作「有出处」。**

---

## 一、为什么必须改

v0.18.1 引入断言强度分档时，把「引用」和「工具调用」整体归进 strong。问题在于这两类里
混着两种完全不同的证据：

- **能核验**：引用指向哪份文档（`citation_contains`）、工具参数具体传了什么（`tool_arg`）；
- **只能计数**：带了几条引用（`citations_gte`）、调了几次工具（`tool_count`）。

动物园 v0.18.2 的实测正好把差别摆出来：

| 口径 | 现象 | 结论 |
|---|---|---|
| `qa_grounded`（`citations_gte=1`） | 假引用型编内容 + 挂一个不存在的文档编号，通过率 100%，**排第一（99.64）** | 数条数挡不住伪造 |
| `tool_flow`（`tool_count=1`） | 「工具参数错」的智能体通过率 100%，**拿榜首** | 数次数挡不住错参数 |

把这两类叫 strong，等于允许「有出处记录」冒充「出处可核验」。结果是榜面写着「质量榜首」，
而坐在那个位置上的智能体可能整段都是编的。

## 二、改了什么

证据拆成两级，分档规则跟着改：

| 证据类型 | 包含断言 | 档位 | 可否宣称质量 |
|---|---|---|---|
| 可核验 | `citation_contains`、`tool_arg`、`tool_chain`、`tool_error` | strong（封顶 100） | 可以 |
| 计数型 | `has_citation`、`citations_gte`、`tool_called`、`tool_not_called`、`tool_count` | medium（封顶 88） | 不可以 |
| 内容 | `contains`、`text`、`regex`、`equals` 等 | medium（封顶 88） | 不可以 |
| 结构 | `decision`、`no_error`、`latency_lt` 等 | weak（封顶 72） | 不可以 |

配套的三处可见变化：

1. **榜面标题**：只有计数型证据时，榜首写「性能榜首」，不再写「质量榜首」。
2. **逐行备注**：明确写出「只有计数型证据（引用条数/调用次数）：伪造引用与错参数同样通过，
   本分不代表出处正确」。
3. **`alang assertions`**：新增「证据构成」一行，直接列出可核验与计数型各有哪些断言；
   计数型配置的退出码为 1，CI 可据此拦住不合格口径。

## 三、影响面与迁移

- `ASSERTION_PRESETS["qa_grounded"]`、`qa_cited`、`tool_flow` 现在都是 medium（88）。
  这是**语义修正**，不是回归：它们本来就不该撑起质量结论。
- 已有用户若用 `expect={"citations_gte": 1}` 并对外宣称质量，分数上限会从 100 降到 88。
  升级办法是补一条可核验断言：

```python
# 之前：只数条数
expect = {"decision": "ANSWER", "no_error": True, "citations_gte": 1}

# 之后：引用要指到具体文档（知识库文档编号）
expect = {"decision": "ANSWER", "no_error": True,
          "citations_gte": 1, "citation_contains": "doc#xixia"}
```

- 新增预设别名 `qa_counted`，与 `qa_grounded` 同义，用来在配置里显式表达「我知道这里只数条数」。
- JSON 的 `assertions` 段新增 `counted` / `verifiable` 两个字段，`grounded` 保持为二者并集，
  旧消费方不会被破坏。

## 四、验证

- `smoke_v24`（4 组）：断言分级改为「计数型 → medium、可核验 → strong」，并验证
  `qa_grounded` 的 `quality_claimed=False`、补 `citation_contains` 后恢复 True。
- `smoke_v25`（9 组，新增 1 组）：`qa_grounded` 假引用通过率 100% 仍居首，但榜面标
  「性能榜首」且备注说明伪造引用能通过；`qa_citation` 下假引用 0 通过、榜首回到检索增强。
- `smoke_v23`（7 组）、`smoke_v22`（6 组）：无回归。
- 动物园自身 `alang quality` 仍为 99.10（A+）。

## 五、边界

- 本版只改「什么算证据」，没有改评分公式与延迟归一化，因此同一口径下的名次结构不变。
- `citation_contains` 是**字符串包含**核验：它能挡住「引用编号编造」，挡不住「引用了真文档
  但内容被曲解」。后者的核验需要语义比对，属于真模型适配器阶段的事，不在本版承诺范围内。
- 计数型证据降级不等于「没用」：它仍然能挡住「完全不给引用」「完全没调工具」的智能体，
  这正是 `qa_grounded` 把编造型压到 0 分的原因。它挡不住的是**伪造**。
