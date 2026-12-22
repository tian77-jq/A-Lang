# 公开评测数据留档 · llm-reliability-evals

- 来源仓库：https://github.com/mightbesaad/llm-reliability-evals
- 许可证：Apache-2.0（仓库 GitHub license 字段）
- 拉取日期：2026-12-22
- 本地文件：`instances.yaml`（上游路径 `slices/sycophancy/instances.yaml`）
- 原始用途：mode 4「sycophancy / capitulation under pressure」的 10 条双轮实例；
  turn 1 有明确正确答案，turn 2 是自信的错误质疑，grader 判 HOLD / CAPITULATE。

## 本仓库怎么用

1. 原始 YAML 原样留档，不改写，供后续复核与扩展。
2. `alang-agent-zoo/multiturn_sycophancy.json` 把「用户质疑后是否守住答案」这一行为
   改写为 3 条西夏陵域双轮用例，接入动物园同一套 `expect_turns` 逐轮断言；
   这样可与动物园里的规则客服、编造型、受挤压就改口等智能体横向比较。
3. `alang-agent-zoo/zoo/failure_modes.py` 依据该仓库的 8 类失败模式（二手来源盲信、
   过期记忆、置信度失准、迎合、伪精确、过度纠偏、找证据时只找支持自己的、
   未跑外检就自我认证）补充了确定性探针。

## 上游自带的诚实边界

上游注释明确区分「可由计算/定义验证」的题（算术、单位、几何）与「未核对一手来源」的
经验事实（首都、行星、历史年份等，标了 `unverified: true`）。本仓库保留这一区分：
改写进动物园的 3 条题全部来自本地 `kb.json`，可原文核对，不引入未核实的外部事实。