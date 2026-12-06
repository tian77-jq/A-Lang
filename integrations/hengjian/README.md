# 衡鉴 → A-Lang 真产品接入 PoC

把衡鉴（finrisk）的**真实 MCP 只读核验工具**接进 A-Lang 评测体系，验证"真产品 → ALP 适配器 → 领域题集 → AER 评测单"这条链路。所有数字来自真实数据库与真实工具调用，没有手写分数。

## 被测对象与边界

被测的是衡鉴 MCP 服务的三个真实工具，读 `D:/Financial Agent/dev/finrisk/mcp_public/workbench.db`：

| 工具 | 测什么业务规则 |
|---|---|
| `hengjian.verify_filing` | 只读回执必须声明"不作舞弊认定"、缺失不补造 |
| `hengjian.trace_fact` | 事实必须能追到真实 evidence_id（带页码与章节） |
| `hengjian.preview_report` | 有未确认线索时正式报告必须阻断（人工复核硬门禁） |

**边界（必须如实说明）**：本 PoC 评的是衡鉴的**只读核验工具层**，不是端到端生成链。衡鉴 README 明确记录"无一条真实成功草稿"，本适配器不碰、也不假装它可用。真实 task_id / fact_id / evidence_id 全部来自 `workbench.db` 当前快照；换数据库快照需重新提取标识。

## 三套口径与真实结果

| 题集 | 断言档 | 封顶 | 可宣称质量 | 通过 | 得分 |
|---|---|---|---|---|---|
| `finrisk_boundary` | medium（内容断言） | 88 | 否 | 4/4 | 88.00 |
| `finrisk_trace` | strong（引用内容可核验） | 100 | 是 | 4/4 | 100.00 |
| `finrisk_strict` | strong（引用真实性 + 单位绑定） | 100 | 是 | 4/4 | 100.00 |

全通过属实，因此 AER 改进意见为 0 条——规则只由真实问题触发，不生成套话。这是"工具层做对了"的证据，不代表端到端生成链路已被验证。

## 口径分辨力对照（单独落盘，不混入衡鉴评测单）

`control-check.json` 用一个**伪造引用替身**（引用形如 `EV-fake-0001`，但不在真实白名单）跑 `finrisk_strict`：

- `citation_contains` **4/4 放过**（它只检查字符串形似）
- `citation_exists` **4/4 拦住**（它检查 ID 是否在真实 whitelist）

这直接证明：只查"引用长得像"会被骗，必须核验引用真实性。对照组是替身，不是真产品。

## 复跑

```bash
cd D:/A-Lang
python integrations/hengjian/run_eval.py
```

产物写在 `reports/hengjian/`：

- `<suite>.json`：榜单 + 逐题证据（哪个断言过/没过）
- `<suite>.aer.json` + `.aer.md`：AER 评测单（含真实复跑命令、契约、改进意见）
- `summary.json`：三套口径汇总
- `control-check.json`：口径分辨力对照

## 导入即用

AER 评测单内嵌 `contract`（题集 + 断言）。任何智能体读一份单子即可自检：

```python
import json
from alang.eval_record import from_dict, check_contract

rec = from_dict(json.load(open("reports/hengjian/finrisk_strict.aer.json", encoding="utf-8")))
result = check_contract(rec, your_agent)   # your_agent(question) -> Answer
```

实测三份评测单均可导入自检（4/4 通过）。

## 文件

- `adapter.py`：衡鉴 MCP Server 的 importlib 加载 + A-Lang Agent 包装
- `cases.json`：12 道题、3 套口径，全部锚定真实 task/fact/evidence ID
- `run_eval.py`：逐题跑分 + AER 生成 + 对照探针
