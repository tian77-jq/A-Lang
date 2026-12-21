# pydantic-ai 版本谱系实测（2026-12-21）

被测：`pydantic/pydantic-ai` v2.4.0 → v2.51.0 → v2.83.0；同一 `qwen-plus`、独立 Python 3.13 venv、每题 3 次、`temperature=0`、DashScope OpenAI 兼容端点。

## 目录

- 本目录：难度 v1（`data/lineage_pydantic_ai_suite.json`，10 题，题面点名工具）→ `attempts_v2.4.0.json` / `attempts_v2.51.0.json` / `attempts_v2.83.0.json`、`lineage_manifest.json`、`lineage.md/json`。
- `../lineage_pydantic_ai_hard_2026-12-21/`：难度 v2（`data/lineage_pydantic_ai_suite_v2_hard.json`，10 题，去工具名 + 条件分支 + 负向纪律 + 多件组合）。

## 结果

| 套件 | v2.4.0 | v2.51.0 | v2.83.0 | 结论 |
|---|---:|---:|---:|---|
| v1（点名工具） | 100.0% | 100.0% | 100.0% | 天花板；三版 token/工具调用相同 |
| v2（hard） | 80.0%（全题 70%，抖动 2） | 86.7%（80%，抖动 2） | 83.3%（80%，抖动 1） | +3.33pp，McNemar p=0.5000/1.0000 不显著，不能宣称新版更强 |

- v1 总成本约 ¥0.117，v2 约 ¥0.137；两轮共 180 次 attempt。
- v1 套件体检：10/10 题面点名工具、1/10 负向断言、0/10 边界标签、平均工具调用 1.80。
- v2 失败模式：H04 未知等级不调工具；H05 漏乘数量或跳过计算工具；H10 预算判断偶发答错（1 次「够」）。

## 复现

```powershell
# 环境（已建好，可重建）
uv venv .lineage_envs\pydantic_240 --python 3.13
uv pip install --python .lineage_envs\pydantic_240\Scripts\python.exe pydantic-ai==2.4.0

# 难度 v1
.lineage_envs\pydantic_240\Scripts\python.exe -X utf8 scripts\_lineage_pydantic_ai_worker.py `
  --suite data\lineage_pydantic_ai_suite.json `
  --out reports\lineage_pydantic_ai_2026-12-21\attempts_v2.4.0.json `
  --label v2.4.0 --repeat 3

# 难度 v2（把版本与输出文件替换为 251/283 即可）
.lineage_envs\pydantic_240\Scripts\python.exe -X utf8 scripts\_lineage_pydantic_ai_worker.py `
  --suite data\lineage_pydantic_ai_suite_v2_hard.json `
  --out reports\lineage_pydantic_ai_hard_2026-12-21\attempts_v2.4.0.json `
  --label v2.4.0 --repeat 3

# 审计
python -m alang lineage reports\lineage_pydantic_ai_2026-12-21\lineage_manifest.json `
  --max-cost-increase-pct 10 --gate `
  --md reports\lineage_pydantic_ai_2026-12-21\lineage.md `
  --json reports\lineage_pydantic_ai_2026-12-21\lineage.json
```

## 边界

- 单模型、单框架、每套 10 道合成工具题；小样本，McNemar 不显著时只作方向参考。
- 成本按 `qwen-plus` 标准价估算（输入 0.8 元/百万 token、输出 2.0 元/百万 token），不含缓存/免费额度/阶梯折扣。
- 版本日期与提交来自 GitHub release 快照（2026-12-21）；v2.4.0 标签提交 `4104cccc061b`，v2.51.0 `39328d5b0d4c`，v2.83.0 `673c8b24bda0`。