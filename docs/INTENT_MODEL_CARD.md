# Model Card: alang-intent-0.6b-v2

> A语言专用意图识别小模型：把「智能体评测」的自然语言指令识别为 7 类动作。
> 本卡由 `scripts/emit_intent_modelcard.py` 从真实训练/评测产物生成，数字均可复现。

| 项 | 内容 |
|---|---|
| 模型名 | alang-intent-0.6b-v2 |
| 基座模型 | Qwen3-0.6B（本地 `D:/llm-finetune/models/Qwen3-0.6B`） |
| 参数量 / 适配器 | 0.60B 基座 + LoRA r=16 alpha=32（可训练约 10.1M，1.66%） |
| 任务 | 7 类动作识别：compare / press / chunk / kb_eval / eval / diagnose / list |
| 微调方法 | LoRA（target: q/k/v/o + gate/up/down proj），bf16 |
| 训练设备 | xpu（峰值显存 5756 MB） |
| 训练耗时 | 30.6 分钟 |
| 最优 epoch | 1（dev acc 97.3%） |
| 许可证 | 基座 Apache-2.0（Qwen）；微调数据与脚本随 A-Lang MIT 开源 |

## 训练数据
- 规模：train 1245 条 / dev 149 条 / test 159 条（holdout，模板级隔离）
- 来源：A-Lang 评测指令模板合成（7 类动作 × 多场景 × 中英表述），生成器 `scripts/build_intent_dataset.py`
- 通用意图识别参考语料（CLINC150 / MASSIVE / BANKING77 / SNIPS，均开源许可）用于设计标签体系，
  但**未直接用于训练**——它们没有「评测指令」意图，只作方法论参照。
- 隔离纪律：train/test 的 (scenario, template) 不相交；test 全部标记 holdout；先写基线门槛后评估。

## 评测结果（独立 test 集，非 dev）

| 指标 | 值 |
|---|---|
| test acc | 98.7% |
| 7 类随机基线 | 14.3% |
| 多数类基线 | 18.2%（compare） |

**结论**：✅ 优于多数类基线，且高于 7 类随机基线——模型确实学会了任务

各类召回：

| 动作 | 召回率 |
|---|---|
| compare | 100.0% |
| press | 91.3% |
| chunk | 100.0% |
| kb_eval | 100.0% |
| eval | 100.0% |
| diagnose | 100.0% |
| list | 100.0% |

混淆矩阵（gold->pred，仅列非零且错分）：

| 转化 | 次数 |
|---|---|
| press->eval | 2 |

## 用法

```python
from alang import parse_intent
it = parse_intent('帮我比较 langgraph 和 llamaindex',
                  local_model='D:/llm-finetune/models/Qwen3-0.6B',
                  local_adapter='D:/llm-finetune/out/alang-intent-0.6b-v2')
print(it.action)   # compare
```

parse_intent 采用三级后端：云端点（如有）→ 本地微调小模型（配 local_model）→ 启发式规则。
本地小模型只判动作，targets/params 仍由 `nl._extract_targets` 规则抽取。
