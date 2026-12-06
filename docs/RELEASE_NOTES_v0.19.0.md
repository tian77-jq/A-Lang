# v0.19.0 · 评测指标集大成

> 主题：把前人成熟评测经验落到可执行断言，并补齐「评测的评测」。
> 所有数字来自 `tests/smoke_v26.py`（40 项检查）、24 体动物园全量重跑、
> 500 QPS 压测与真实 DeepSeek 意图识别验收。

## 一、新增指标

### 1. 校准（calibration）——借鉴 ECE / confidence calibration
- `Answer` 新增可选 `confidence` 字段；`press` 逐题采集置信度与断言结果。
- `LeaderRow.trust` 复用 `bench.trust_report()` 的 ECE，衡量「自报置信度 vs 实际通过率」。
- 仅在智能体每题都自报置信度时才输出，旧榜 JSON 键集合不变（向后兼容）。
- 动物园新增 3 个校准体，真实 abstain 题集跑分结果：

| 智能体 | ECE | confidence_gap | 结论 |
|---|---|---|---|
| 校准良好 | 0.10 | -0.10 | 置信度与正确率基本一致 |
| 欠自信 | 0.75 | -0.75 | 答对却只报 0.25，系统性低估 |
| 过度自信 | 0.95 | +0.95 | 无证据硬编还报 0.95，ECE 最大 |

### 2. 一致性（consistency）——借鉴 flaky / pass@k
- `Leaderboard(..., repeat=N)` 重复采样，按 suite 的 flaky 口径算 `consistency = 1 - 抖动题占比`。
- `repeat=1` 时不输出该字段，旧行为完全不变。
- 实测：稳定体 1.0，交替抖动体 0.0。

### 3. 忠实度（faithfulness）——借鉴 RAGAS faithfulness 轻量版
- 新增 `citation_exists` 断言：引用 id 必须落在 `valid_ids` 白名单内，抓 `doc#ghost-1998` 这类凭空捏造的出处。
- `classify()` 自动识别为 strong / 100，可宣称质量。
- 实测：`citations_gte` 对 4 个智能体全放行；`citation_exists` 准确挡住幽灵引用与假引用（各 1 个）。

### 4. 修复真实缺口
- `assertions.py` 分类里声明、但 `agent.py` 无实现的 9 个断言名（equals / regex / json_field / length_gte / length_lte / latency_ms / error / status / ok）现在全部可执行。
- `_apply` 由 20 分支的 if 链重构为 `_OPS` 操作注册表 + 小函数，保持质量 95.40(A+)、0 warning。
- `qa_citation` 题集补上 `citation_exists`，防止「真引用里混入假引用」骗过 `citation_contains`。

## 二、动物园扩充：20 → 24 体

新增 `calibration` 家族（端口 8821–8824）：过度自信、欠自信、校准良好、幽灵引用。
`smoke_v25` 的花名册断言改为按实际数量与端口连续校验，不再硬编码 20。

## 三、全流程验证

| 项目 | 结果 | 证据 |
|---|---|---|
| 6 组 smoke 全量回归 | 全绿 | `tests/smoke*.py` |
| 新指标专项 | 40 项检查通过 | `tests/smoke_v26.py` |
| 24 体 8 套口径重跑 | 全部生成 md/json/html | `alang-agent-zoo/reports/zoo/` |
| 代码质量 | 95.40(A+)，error=0 warning=0 | `reports/v0.18.4/quality-final.json` |
| 意图识别（离线） | smoke_v16/v18 通过 | 控制台输出 |
| 意图识别（真实本地模型） | 6/6 正确，XPU 推理，source=local_model | `reports/v0.18.4/intent-local.json` |
| 意图识别（真实云端） | 3/3 通过，source=api | `reports/v0.18.4/intent-live.json` |
| AER 评测单协议 | 19 项检查通过 | `tests/smoke_v27.py` |

## 四、诚实边界

- 24 个体都是确定性替身，证明「口径能否分辨行为」，不代表真实厂商能力。
- `confidence` 的语义是「对本次决策正确的把握」；若后端把置信度用作别的含义，ECE 会失真。
- 本地意图模型已用 `D:/llm-finetune/.venv-xpu`（torch 2.9.1+xpu / transformers 5.24 / peft 0.22）真实跑通 6/6；默认 WorkBuddy Python 3.13 无 torch，跑本地模型需切到该 XPU 环境。
- `deepseek-v4-pro` 在 `max_tokens` 很小时输出会被 reasoning tokens 吃光而返回空文本；项目正常调用路径不受影响，但自定义小 max_tokens 调用需注意。

## 六、AER 评测单协议 `aer/1`（本轮新增）

- **定位**：ALP 解决「智能体怎么接入评测」，AER 解决「评测结果怎么交接」。
- **一份文件、双视图**：`.aer.json`（机读，自带 `schema` 字段解释每个字段）+ 同名 `.md`（人读）。
- **改进意见由真实数值触发**：`pass_rate / error_rate / consistency / ece / p95` 命中阈值才生成，每条带 `priority / evidence / action / expected`；实测 qa_citation 榜产出 15 条（P0=13）。
- **导入即用**：评测单内嵌 `contract.questions` + `contract.expect`，第三方一行 `check_contract(rec, agent)` 即可用同一套题与断言做开发期自检；真实评测单 8 题 + 5 断言验证通过。
- **命令**：`python -m alang evalcard make --input <榜单.json> --out <评测单.aer.json>` / `read` / `spec`。
- **自动落盘**：`run_eval.py --all` 跑完 8 套口径自动生成 8 份评测单到 `alang-agent-zoo/reports/zoo/evalcards/`（共 77 条改进意见）；`--no-evalcard` 可关闭。
- **看板**：`tools/zoo_dashboard.py` 新增「改进意见优先级分布」图，数据来自真实评测单。
- **给其他智能体**：规范见 `docs/AER_SPEC.md`，读 `.json` 即懂协议，不装 A-Lang 也能消费。
- **随包分发**：`AER_SPEC.md` / `ALP_SPEC.md` 已作为包数据打进 wheel 与 sdist（`alang/specs/`），装包后 `evalcard spec` / `alp spec` 直接打印完整规范（原始副本仍在 `docs/`）。
- **构建验证**：`python -m build` + `twine check` 双包 PASSED；干净 venv 安装 wheel 后 `alang 0.19.0 / aer/1`、两份 spec 可读、AER 生成与 `check_contract` 导入自检均通过。
- **顺手修测试脆弱点**：`smoke_v25.py` 不再断言"假引用名次=1"（名次受延迟归一化漂移 1–5，跨次偶发失败），改锁稳定事实：通过率 100%、得分触顶 88、榜面标"性能榜首"。

## 五、真产品接入 PoC：衡鉴（2026-12-05）

- 目的：验证「真产品 → ALP 适配器 → 领域题集 → AER 评测单」链路。动物园题集绑定西夏陵/A-Lang 知识库，直接套到垂直产品会得到无意义的 0 分；因此另建领域题集，保留的是评测方法论而非题目。
- 被测对象：衡鉴 MCP 三个真实只读工具（`verify_filing` / `trace_fact` / `preview_report`），读 `workbench.db` 真实数据；进程内适配器 `integrations/hengjian/adapter.py`。
- 边界：评的是只读核验工具层，不是端到端生成链（衡鉴 README 明确记「无一条真实成功草稿」）。
- 结果：三套口径全通过——`finrisk_boundary` medium/88 4/4、`finrisk_trace` strong/100 4/4、`finrisk_strict` strong/100 4/4；AER 改进意见 0 条（全通过，规则不生成套话）。
- 口径分辨力对照：伪造 ID 替身 4/4 骗过 `citation_contains`、4/4 被 `citation_exists` 拦住（`reports/hengjian/control-check.json`）。
- 产物：`reports/hengjian/`（三份榜单 + 三份 AER + summary + control-check）；三份评测单 `check_contract` 导入自检均 4/4 通过。
- 复跑：`cd D:/A-Lang && python integrations/hengjian/run_eval.py`。说明见 `integrations/hengjian/README.md`。
- 顺手修：`tests/smoke_v22.py` 补 `sys.path` 引导（其余 smoke 已有，v22 缺，导致独立运行报 `No module named 'alang'`）。7 组 smoke 全绿，质量保持 95.40(A+)/0 warning。

## 六、复现命令

```bash
cd D:/A-Lang
python tests/smoke_v26.py
python tests/acceptance_intent_live.py --live
cd alang-agent-zoo && python run_eval.py --all --mode inline --findings
cd .. && python tools/zoo_charts.py
python -m alang quality --path alang --json reports/v0.18.4/quality-final.json
```
