# AER 评测单协议（A-Lang Evaluation Record）`aer/1`

> 一句话：**评测跑完之后，落盘一份文件。任何人、任何智能体读这一份文件，就能看懂指标、复跑评测、并按改进意见做真实优化。**

## 为什么需要它

A-Lang 已有 **ALP**（`alp/1`）解决「智能体怎么接入评测」：把智能体包成标准 HTTP 服务，A-Lang 就能测它。

AER 解决的是另一半问题：**评测结果怎么交接**。现状是评测完只出榜单，下游智能体（Claude Code / Cursor / Cline / WorkBuddy 等）拿到榜单也得猜：这个分是不是质量？哪条意见可信？怎么复跑验证？

AER 把答案写进同一份自描述文件：

- **机读**：`xxx.aer.json`，任何语言 `json.load()` 即可，不装 A-Lang 也能解析。
- **人读**：同目录 `xxx.aer.md`，人打开就能看。
- **自描述**：文件内 `schema` 字段解释每个指标的语义，读文件本身即懂协议。
- **可动作**：`improvements[]` 每条带 `priority / evidence / action / expected`，可直接变成代码改动与验收条件。

## 字段一览（顶层）

| 字段 | 含义 |
|---|---|
| `protocol` | 固定 `aer/1`，读到它即按本规范解释其余字段 |
| `generated_at` | UTC 生成时间 |
| `aer_version` | 协议版本 |
| `source` | 数据来源：题集、题数、工具版本。证明数字来自真实运行 |
| `evaluation` | 断言档位、封顶、公式、`quality_claimed`（能否宣称质量） |
| `metrics[]` | 逐智能体指标：score / pass_rate / p95_ms / error_rate / consistency / ece |
| `findings[]` | 自动发现的跨智能体结论 |
| `improvements[]` | 改进意见，按优先级排序 |
| `reproduction` | 复跑命令与必须复用的配置 |
| `schema` | 字段语义自描述（内嵌字典，不依赖本文件） |

## 给编码智能体的消费流程（推荐）

1. 读 `.json`，先校验 `protocol == "aer/1"`。
2. 读 `evaluation.assertion_tier`：**只有 strong 档的 `quality_claimed=true` 才能把分数当质量结论**；medium/weak/none 档的分数只是参考。
3. 读 `improvements[]`，按 `priority`（P0→P1→P2）逐条处理：
   - `evidence` 是触发条件（真实数值），先确认它仍成立；
   - `action` 是可执行动作，直接改代码；
   - `expected` 是验收目标，改完必须复跑验证。
4. 用 `reproduction.command` 复跑，把新结果与原 `metrics` 对比；**没复跑不算改进完成**。
5. 若要把改进交给别的智能体，重新生成一份 AER 评测单，附上新旧 `metrics` 对比。

```python
import json
d = json.load(open("evalcard.aer.json", encoding="utf-8"))
assert d["protocol"] == "aer/1"
assert d["evaluation"]["quality_claimed"], "弱断言不可当质量结论"
for item in d["improvements"]:
    if item["priority"] != "P0":
        continue
    print(item["agent"], item["action"], "证据:", item["evidence"])
```

## 生成方式

- 命令行（从已跑完的榜单 JSON）：
  ```bash
  python -m alang evalcard make --input reports/zoo/qa_citation.json \
      --out reports/evalcard-qa-citation.aer.json
  ```
- 读回摘要：
  ```bash
  python -m alang evalcard read --input reports/evalcard-qa-citation.aer.json
  ```
- Python API（从一次真实 `Leaderboard.run()`）：
  ```python
  from alang import eval_record
  rec = eval_record.from_board(board, suite="qa_citation")
  rec.save("reports/evalcard.aer.json")
  ```
- 打印本规范：`python -m alang evalcard spec`

## 改进意见规则（由真实数值触发，不写死）

| 触发条件 | 优先级 | 动作方向 |
|---|---|---|
| `pass_rate < 50%` | P0 | 定位失败用例，补答案依据/引用来源 |
| `50% ≤ pass_rate < 90%` | P1 | 逐题看失败断言，修最高频失败类型 |
| `error_rate > 1%` | P0/P1 | 抓错误栈修超时/异常（平方级惩罚） |
| `consistency < 0.95` | P1 | 定位抖动源（温度/随机种子/外部依赖） |
| `ece > 0.1` | P2 | 对齐置信度语义，用 abstain 题集重测 |
| `p95_ms > 200` | P2 | 定位 P95 瓶颈阶段，加缓存或并发 |

## 与 ALP 的关系（两个协议，两个阶段）

```
开发期：把智能体包成 ALP 服务 → A-Lang 直接测（不需要 import A-Lang）
评测后：A-Lang 产出 AER 评测单 → 任意智能体读它做优化（不需要装 A-Lang）
```

- ALP 规范见 `docs/ALP_SPEC.md`；`python -m alang alp spec` 可打印。
- 二者共同目标：**换智能体不换判据，换消费者不改评测。**

## 边界与诚实声明

- 动物园里的智能体是确定性替身，AER 里的数字证明「口径能否分辨行为」，**不是真实厂商能力横评**。
- `improvements` 是规则触发的工程建议，不保证一条意见就修复问题；**必须复跑验证**。
- 无断言（tier=none）时 `pass_rate=null`，此时分数只是性能分，AER 会明确标 `quality_claimed=false`。
