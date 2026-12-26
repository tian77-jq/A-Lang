# 用 A-Lang 学 Agent 评测，并做成能写进简历的作品

> 这篇不是“又一篇框架文档”，而是一条给学生的实践路线：**30 分钟跑通 → 1 天做一次真实实验 → 4 周做成自己的作品集。**
> 不承诺“包就业”，但会告诉你面试里可以拿出什么证据、怎么把“我会调 API”讲成“我做过可复现的评测”。

---

## 0. 先确认：学完能带走什么

很多人学 Agent，停在“看教程、调通 API、做一个问答 demo”。简历写“熟悉 LangChain、了解 RAG”，面试官问一句“你怎么证明它不是碰巧跑通”，就答不上来了。

A-Lang 适合拿来补上这一段：把 Agent 当成工程对象，跑题、打分、对比、诊断、算成本，最后生成一份别人能复核的报告。

学完你可以带走三样东西：

1. **一张评测表**：不是“感觉变好了”，而是通过率、延迟、成本、错误率。
2. **一个真实实验**：同一套题、不同模型/配置，能解释为什么选它。
3. **一段面试能讲的证据链**：题目怎么设计、断言怎么定、成本怎么算、边界在哪里。

---

## 1. 30 分钟：先跑通，不配 API Key

安装：

```bash
pip install alang-dsl
```

> PyPI 分发名是 `alang-dsl`，导入名是 `alang`。如果想用最新的 GitHub Release wheel，见 README 顶部安装说明。

验证：

```bash
python -c "import alang; print(alang.__version__)"
```

最小示例，内置 `mock` agent，离线可跑：

```python
from alang import *

agent = load("mock")
qs = ["宁夏三日游怎么安排？", "把这段话按句子切片", "银川有哪些景点"]

rep = press(agent, qs, qps=100, duration=1)
print(rep.to_markdown())
```

再跑一次对比和诊断：

```python
from alang import compare, mock_agent, diagnose

rep = compare(load("mock"), mock_agent(name="B"), questions=qs, labels=["A", "B"])
print(rep.to_markdown())

d = diagnose([
    {"span_id": "s1", "name": "tool.call",
     "status": {"code": "ERROR", "message": "timeout"}}
])
print(d.category, d.source, d.root_cause, "→", d.fix)
```

命令行也可以：

```bash
python -m alang run "压测一下 mock"
alang fit --demo
```

到这一步，你已经有第一张表了。

更多命令见 [`QUICKSTART_CN.md`](QUICKSTART_CN.md)。

---

## 2. 1 天：做一次“不是 demo”的实验

推荐从“模型选型”开始，因为它最容易讲清楚，也最容易被面试官追问。

思路：**不要只比单价，要算“单次成功成本”。**

```text
单次成功成本 = 总成本 ÷ 通过次数
```

自己准备 10–20 道代表题，每题跑 3 次，先设质量门禁，再比较成本：

```bash
alang fit \
  --config examples/model_fit_multivendor.json \
  --suite data/model_fit_real_suite.json --repeat 3 \
  --min-pass-rate 0.90 --min-pass-all-rate 0.80 --max-error-rate 0.05 \
  --max-cost-per-success 0.001 --gate
```

> 上面的配置和题集是仓库里已有的真实实验配置，需要对应 API Key 才能复跑；你也可以换成自己的 10–20 道题。

仓库里已经有一份可对照的真实报告：[`reports/model_fit_multivendor_2026-12-20/`](../reports/model_fit_multivendor_2026-12-20/)。

这份报告里最值得学的不是“谁排第一”，而是三个读数：

- 单价最低的模型，可能因为通过率没过门禁而不能推荐；
- 平均通过率看着还行，但 `pass^k` 会暴露“同一道题有时过、有时不过”；
- 旗舰模型质量 100%，但单次成功成本可能比中端模型贵几十倍。

配套文章：[`docs/platform_drafts/fit_cascade_2026-12-22.md`](../docs/platform_drafts/fit_cascade_2026-12-22.md)。

---

## 3. 选做：216 次调用的“技能包消融”

如果你想把作品再往前推一步，可以做一个反常识的小实验：

> 同一个模型，加一段流程/输出规范的“技能包”，到底有没有用？在哪些模型上有用？代价是什么？

仓库里的真实记录：3 个模型 × 裸跑/加技能包共 6 个配置 × 12 道可机检题 × 每题 3 次 = **216 次真实调用**，总花费约 0.59 元。

结论不是“技能包永远有用”，而是：

- 对没过线的便宜模型，技能包可能把分数拉上来，但不一定过门禁；
- 对已经 100% 的模型，加技能包分数不变，成本却更高；
- 所以技能包应该做消融，不应该默认全量上。

实验写稿：[`docs/platform_drafts/skill_pack_ablation_2026-12-24.md`](../docs/platform_drafts/skill_pack_ablation_2026-12-24.md)。

---

## 4. 2–4 周：把它变成你自己的作品

不要只背命令，建议按下面四周做：

### 第 1 周：跑通 + 改写题集

- 跑通 `press` / `compare` / `diagnose`；
- 把示例题换成你自己熟悉的 10–20 道题；
- 每道题写清楚“怎样算过”，不要用“看起来不错”。

### 第 2 周：做一次模型/配置对比

- 选 3–6 个配置，跑 `fit`；
- 记录：通过率、`pass^k`、单次成功成本、延迟、错误率；
- 写一页实验记录：问题、假设、配置、结果、边界。

### 第 3 周：做一个反常识实验

- 技能包消融、提示词对比、工具调用失败分析，任选一个；
- 把“失败样例”留下来，不要只展示成功截图；
- 算一次钱：总共跑了多少次、花了多少、每次成功多少钱。

### 第 4 周：整理成简历和面试材料

- 一页项目说明；
- 一张结果表；
- 一段 3 分钟讲述；
- 一个可复现命令；
- 一段“我知道它不能证明什么”。

**加一项不花 API 费的证据：接入一个真实开源 Agent 的 trace。** 例如用 smolagents 的
`agent.memory.get_full_steps()` 导出一行 JSON，直接跑 `alang observe --trace ... --trace-format auto`，
不需要重跑模型就能看到步骤耗时、错误、token 与可观测性成熟度。任务里可如实写：
“为 smolagents 记忆快照实现离线 trace 适配，覆盖 Task/Action/Planning/FinalAnswer、工具调用与解析错误，
41 项回归通过；对未单独记录的逐工具耗时保持缺失，不伪造延迟。”
这比“熟悉 Agent 框架”更能让面试官追问你的边界意识。

**再加一项“真实上游贡献”证据：用 A-Lang 给开源项目的评分器/门禁做一次可复核的验证。**

- Inspect AI（UK AISI 的评测框架）`math()` 百分比误判：用 A-Lang 建离线回归套件，首版 9 例修复前后 5/9（55.6%）→9/9（100%）；后根据原报告人反馈扩到 14 例，新增精确有理数口径一致性与病态表达式鲁棒性，抓出首版补丁 4 个边界问题（1 例误判、3 例异常），本地加固后 14/14。另跑 999 个一位小数百分比扫描，正确数从 639/999 提升到 999/999。上游修复 PR：[UKGovernmentBEIS/inspect_ai#7614](https://github.com/UKGovernmentBEIS/inspect_ai/pull/7614) 已主动让给原报告人并关闭。
- agno AgentOS A2A 默认无认证：用 A-Lang 建 8 条离线安全套件，默认无凭据 0/3、显式认证 5/5，整套 5/8 未过门禁；复现和方案见 [agno-agi/agno#10052](https://github.com/agno-agi/agno/issues/10052#issuecomment-8067258328)。
- Microsoft Agent Framework 的 Foundry MCP `tools/list` 字段兼容：定位到 `mcp-types` 的 `2026-07-28` 严格模型要求 `cacheScope` / `resultType` / `ttlMs`，而 Foundry 响应只含 `tools`；用 8 条离线用例验证“只补缺失键、保留显式值、拒绝非法值”，修复前 4/8→8/8，见 [microsoft/agent-framework#10886](https://github.com/microsoft/agent-framework/issues/10886#issuecomment-8085841037)。
- Google ADK 中止后迟到的登录响应仍会执行已取消工具：定位到 `_AuthLlmRequestProcessor` 未过滤被 `INVOCATION_ABORTED` 封存的 `adk_request_credential` id；7 条离线套件修复前 3/7→7/7，并覆盖插入其他用户 turn、重复登录、中止后全新 run 等边界，见 [google/adk-python#8970](https://github.com/google/adk-python/issues/8970#issuecomment-8088350900)。

面试时可以说：“我用 A-Lang 给 Inspect AI 的百分比评分器做了离线回归套件，先定位百分比误判，又根据上游原报告人的反馈把套件扩到 14 条，抓出自己首版补丁的精确有理数不一致和两处异常崩溃，加固后 14/14；最后主动让出上游 PR。整个过程不调用模型 API。”
——前提是你自己复跑过，并能解释每一条断言为什么应该通过、为什么不能过度断言。

---

## 5. 简历怎么写（只写你真跑过的）

可以用下面的句式，但数字要换成你自己的：

- 用 A-Lang 搭建 Agent 离线评测流程，基于 12 道可机检题 × 3 次重复，对比 6 个模型配置的通过率、`pass^k`、延迟与单次成功成本。
- 设计质量/全次通过率/错误率门禁，发现“单价最低但未过线”的配置，最终按单次成功成本完成选型。
- 完成 216 次真实调用的技能包消融实验，验证技能包在未过线模型与满分配置上的收益/成本差异，并保留逐题证据与边界说明。

不要写：

- “精通大模型评测”
- “提升 300%”
- “包就业/大厂直通”

---

## 6. 面试可以怎么讲（5 问）

1. **你的题集怎么来的？**
   说清楚题目来源、覆盖的题型、为什么是这些题，以及它不是通用榜单。

2. **为什么不用平均分？**
   讲 `pass^k`：同一道题 3 次是否全过；平均分高但抖动大，上线后就是偶发失败。

3. **为什么不是选最便宜的模型？**
   讲“单次成功成本 = 总成本 ÷ 通过次数”，以及没过质量门禁的单价没有意义。

4. **怎么防止判官自己骗人？**
   讲 `judge-audit`：同题正反顺序、多判官、重复运行，检查位置偏见与翻转率。

5. **这个项目的边界是什么？**
   主动说：小样本题集、断言档位有限、价格随时间变化，不能证明真实通过率一定 100%；放量前要加题、加重复。

---

## 7. 边界声明

- 这是学习与作品集路线，不是就业承诺。
- 仓库里的数字来自自建小规模题集，不是通用模型榜单。
- 价格和结论会随题集、模型版本、计费方式变化，复跑时请重新记录。
- 面试时最有说服力的不是“我的分数很高”，而是“我知道这个分数是怎么来的、能证明什么、不能证明什么”。

---

## 下一步

- 5 分钟上手：[`QUICKSTART_CN.md`](QUICKSTART_CN.md)
- 模型选型：[`MODEL_FIT_CN.md`](MODEL_FIT_CN.md)
- 级联组合：[`CASCADE_CN.md`](CASCADE_CN.md)
- 真实选型报告：[`reports/model_fit_multivendor_2026-12-20/`](../reports/model_fit_multivendor_2026-12-20/)
- GitHub：<https://github.com/tian77-jq/A-Lang>
- PyPI：<https://pypi.org/project/alang-dsl/>