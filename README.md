# A-Lang — 别再给智能体只打一个分数

**从「打分器」到「修改器」**：把评测、压测、诊断、架构评审与知识库调参接成一条链，让评测交付物从一个分数变成一份可执行的修改方案。

<p align="center">
  <a href="https://tian77-jq.github.io/A-Lang/">产品官网</a> ·
  <a href="https://www.bilibili.com/video/BV1QPULzvEVW">3 分钟视频</a> ·
  <a href="https://tian77-jq.github.io/A-Lang/paper/">预印本 / 技术报告</a> ·
  <a href="https://tian77-jq.github.io/A-Lang/bench/">Bench 评测页</a> ·
  <a href="https://github.com/tian77-jq/A-Lang/blob/main/docs/QUICKSTART_CN.md">5 分钟上手</a> ·
  <a href="https://github.com/tian77-jq/A-Lang/blob/main/docs/OPEN_DATA_CN.md">开放数据与 Agent Zoo</a> ·
  <a href="https://github.com/tian77-jq/A-Lang/blob/main/docs/LEARN_AGENT_WITH_ALANG_CN.md">学习与就业教程</a> ·
  <a href="https://github.com/tian77-jq/A-Lang/issues">问题反馈</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-0.20.0-blue" alt="version">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="license">
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="python">
  <img src="https://img.shields.io/badge/dependencies-zero_(stdlib)-brightgreen" alt="dependencies">
  <a href="https://github.com/tian77-jq/A-Lang/releases/latest"><img src="https://img.shields.io/badge/release-v0.20.0-success" alt="release"></a>
  <a href="https://pypi.org/project/alang-dsl/"><img src="https://img.shields.io/badge/pypi-alang--dsl-blue?logo=pypi" alt="pypi"></a>
  <a href="https://tian77-jq.github.io/A-Lang/paper/"><img src="https://img.shields.io/badge/preprint-A--Lang--TR--2026--01-blueviolet" alt="preprint"></a>
  <a href="https://doi.org/10.5281/zenodo.25436066"><img src="https://zenodo.org/badge/DOI/10.5281/zenodo.25436066.svg" alt="DOI"></a>
</p>

> **技术报告 / 预印本（未经同行评审）**：Desheng Tian（[ORCID 0009-0000-0142-8672](https://orcid.org/0009-0000-0142-8672)）. *智能体评测的下一层：从一个「打分器」到一套「修改器」*. A-Lang-TR-2026-01（Rev. 2 · 增补组织级智能评测）, v0.19.10, 2026. DOI: [10.5281/zenodo.25436066](https://doi.org/10.5281/zenodo.25436066)  
> [PDF](https://tian77-jq.github.io/A-Lang/paper/paper.pdf) · [HTML](https://tian77-jq.github.io/A-Lang/paper/) · [Zenodo](https://zenodo.org/records/25436066) · [BibTeX](https://github.com/tian77-jq/A-Lang/blob/main/docs/paper/citation.bib) · [CITATION.cff](https://github.com/tian77-jq/A-Lang/blob/main/CITATION.cff)

**一句话**：把任意智能体接进来，一条命令完成「评测 + 压测 + 诊断 + 架构评审 +
知识库调参 + 可观测性体检 + 够用线选型 + 版本谱系审计」——不止告诉你多少分，更告诉你**下一步改什么、预期省多少 token / 延迟 / 钱**。

**English**: A zero-dependency Python-embedded DSL for LLM/agent evaluation, chaos & stress testing,
observability checkup, architecture review and retrieval tuning — scores plus prioritized, actionable fixes.

### 🎓 想学 Agent、做课程项目、写进简历？先看这一条

> **不要只写“看过教程、调通 API、做过 RAG demo”。** 面试官更想看的是可复核的工程证据：你设了什么评测门禁、为什么选这个模型配置、怎么算单次成功成本、这个实验**不能**证明什么。
>
> A-Lang 提供一条可复现的就业/作品集路线：**30 分钟**离线跑出第一张评测表 → **1 天**完成一次多模型选型 → **4 周**把示例题换成自己的 10–20 道题，留下逐题证据、失败样例和边界说明，做成能在面试里讲 10 分钟的作品。
>
> **真实上游案例**：用 A-Lang 给 [Inspect AI 的 `math()` 百分比评分器](https://github.com/UKGovernmentBEIS/inspect_ai/pull/7614) 建立离线回归套件；首版 9 例修复前后 5/9→9/9，随后根据原报告人反馈扩展到 14 例，覆盖精确有理数口径一致性与病态表达式鲁棒性，并主动将上游 PR 让给原报告人（已关闭）。给 [agno AgentOS A2A 安全门禁](https://github.com/agno-agi/agno/issues/10052#issuecomment-8067258328) 建立 8 条离线套件并给出复现；又为 [Mastra 默认引擎并行 `setState` 回滚](https://github.com/mastra-ai/mastra/issues/34561)（12 例，社区分支复核 12/12）、[结束 run 仍持有线程租约](https://github.com/mastra-ai/mastra/issues/34575)（1/3→3/3）、[`closeOnSuspend` 悬挂流输出保留](https://github.com/mastra-ai/mastra/issues/34209)（1/4→4/4）和 [Google ADK Eval 会话重播](https://github.com/google/adk-python/issues/8923)（3/8→8/8）建立离线套件并发布复现；又为 [microsoft/agent-framework Foundry `tools/list` 字段兼容](https://github.com/microsoft/agent-framework/issues/10886#issuecomment-8085841037)（4/8→8/8）与 [Google ADK 中止后迟到登录仍执行工具](https://github.com/google/adk-python/issues/8970#issuecomment-8088350900)（3/7→7/7）建立离线套件并发布复现；ADK 的修复经验已回流为 `alang observe --trace-format google-adk` 原生适配器。又为 [Mastra 拒绝审批与等待中客户端工具同步骤](https://github.com/mastra-ai/mastra/issues/34614#issuecomment-8118790308)（3/6→6/6，含两种工具顺序、自定义拒绝理由与 3 个控制组）建立离线套件并发布复现；相关写法已补进[学习与就业教程](docs/LEARN_AGENT_WITH_ALANG_CN.md)。
>
> 👉 [4 周学习与就业教程（含简历句式、面试 5 问）](docs/LEARN_AGENT_WITH_ALANG_CN.md) · [5 分钟上手](docs/QUICKSTART_CN.md) · [Fork 仓库做自己的作品](https://github.com/tian77-jq/A-Lang/fork)
>
> **如果这个项目对你有帮助**：欢迎 **Star** 收藏，**Fork** 成你自己的实验作品；也欢迎把真实失败案例或想接入的 Agent 发到 [Issues](https://github.com/tian77-jq/A-Lang/issues)，共同把“能写进简历的 Agent 评测”做得更扎实。

> **安装说明**：**0.20.0 已发布到 PyPI**：`pip install alang-dsl==0.20.0`；也可从 GitHub Release 的 wheel 安装（`pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.20.0/alang_dsl-0.20.0-py3-none-any.whl`）。

**为什么是 A-Lang**

- **判官可靠性审计 Judge-audit**：`alang judge-audit` 用同题正反顺序、多判官、重复运行记录，拆出位置偏见残差、自我偏好、判官一致率/kappa 与 winner 翻转率；离线可跑，`--strict` 可直接进 CI。
- **断言阶梯 L0–L5**：先问结论需要哪一级，再问断言够不够那一级；`alang verify` 约 5 秒离线审计，`pipeline --require-level L4` 可直接做 CI 门禁。
- **判据先要被判**：Agent Zoo 36 个体 × 11 套判据强度 + 多轮反迎合；`citation_supports` 抓「真引用配错内容」，新探针把 `tool_args` 单独宣称质量的漏洞也逼了出来（校验表演 100% → `tool_quality` 0%）。
- **四把手术刀**：`observe` 看慢 / 错 / 钱，`tune` 扫切片与向量维度，`review` 评架构与产品就绪度，`verify` 守证据等级。
- **够用线 Model Fit**：`alang fit` 把「模型 + 提示词 + 工具 + 技能包」当完整配置实测；先过质量/全次通过率/延迟/错误率门槛，再选**单次成功成本**最低的——不选最贵的，选稳定够用且总账最省的。👉 [`docs/MODEL_FIT_CN.md`](docs/MODEL_FIT_CN.md)
- **级联组合 Cascade**：`alang cascade` 把 fit 的逐题证据编译成「便宜模型先答 → 校验失败再升级」的多模型接力方案，在门禁下找更低成功成本组合，并把理想校验器/独立性假设摊开披露。👉 [`docs/CASCADE_CN.md`](docs/CASCADE_CN.md)
- **运行时自评卡审计 Runtime**：`alang runtime --input <trace目录> --trace-dir <同目录> --strict` 审计任意 Agent 输出的 `alang_runtime_v1` scorecard（完成度、tokens/调用/步数、findings、next_hints、按题型健康分），并检查与 trace 一一对应（缺卡/孤儿卡/坏记录/重复 task_id）；纯标准库、只读、不进官方评分公式。
- **游戏开发循环体检 GameDev**：`alang gamedev --input <gamedev.jsonl 或目录> --strict` 审计游戏开发智能体每轮的 `alang_gamedev_v1` 门禁记录（构建 / 端到端通关 / 规则与策略校验 / 视觉评审 / 冻结产物 `sha256`），输出加权完成度、失败门禁点名、flaky 与回归、tokens/耗时/每权重成本，并把「先修哪个门禁、flaky 必须重跑、预算超支」变成下一轮确定性 hint；缺成本不编造，`--strict` 下 flaky 冻结也会被拦下。附 Wallwright v6.3/v6.4 真实冻结记录回放。
- **全链路体检 Pulse**：`alang pulse` 把 trace、fit/cascade、用户反馈、智能体清单与安全评测拼成六维放行单（可观测性 × 成本价格 × 质量 × 满意度 × 可复用 × 安全）；没测的维度不猜分，P0 硬伤一票否决，`--gate` 直接进 CI。👉 [`docs/PULSE_CN.md`](docs/PULSE_CN.md)
- **版本谱系审计 Lineage**：`alang lineage` 用同一套题、同一把断言尺子纵向重跑智能体的多个历史版本，输出通过率曲线（Wilson 区间）、相邻版本配对 McNemar 检验、题级回退门禁，以及通过率看不见的「工具打转 / token / 单次成功成本」退化；天花板时直接说测不出差别，并自动做**套件区分度体检（suite_health）**——查题面是否点名工具、负向断言/边界题是否够，给出 P0/P1 改法。附 smolagents 四版本实测，以及 pydantic-ai 三版本 × 两套难度（先天花板、加难后出现失败与抖动）的真实实验。👉 [`docs/LINEAGE_CN.md`](docs/LINEAGE_CN.md)
- **GitHub 版本雷达 Radar**：`alang radar` 先选靶再跑 Lineage——从 GitHub 公开 release 里找有多个可比版本的项目，自动挑早/中/晚三点版本，用五项公开事实打「可做谱系审计指数」并生成一周选题卡；只负责选靶，不冒充质量排名。附 2026-12-21 真实快照：10 个候选、7 天主排期、3 个备选。👉 [`docs/GITHUB_RADAR_CN.md`](docs/GITHUB_RADAR_CN.md)

<p align="center">
  <a href="https://www.bilibili.com/video/BV1QPULzvEVW"><img src="https://raw.githubusercontent.com/tian77-jq/A-Lang/main/docs/assets/cover.jpg" alt="A-Lang 三分钟视频：智能体评测的下一层，从打分器到修改器" width="720"></a>
</p>

### 30 秒跑通（离线、无需 API Key）

```bash
pip install alang-dsl==0.20.0                           # PyPI（import alang）
alang observe --demo                                     # trace 体检：慢/错/成本 → P0/P1/P2 建议
alang review --preset fin_multiagent --md review.md      # 架构与产品评审：过度设计还是偏轻？
alang tune --k 3 --md tune.md --json tune.json           # 切片 × 向量维度：召回/成本/延迟调参
alang fit --demo                                         # 够用线选型：过线 + pass^k + 单次成功成本
alang radar --catalog data/radar_weekly_2026-12-21.json --gate  # GitHub 版本雷达：先选靶，再排一周 Lineage 选题
alang pipeline --agent mock --qps 20 --duration 2 --out reports/pipeline
```

每条命令都输出 Markdown + JSON（可接 CI），报告结构统一为「先结论、再证据、再建议」。

### 🎓 学 Agent / 写进简历：从 0 到作品集

> **不想只停在“看教程、调通 API、做一个 demo”？** 这里有一条可复现的学习路线：30 分钟跑通 → 1 天做一次真实选型实验 → 4 周做成能写进简历、也能在面试里讲 10 分钟的作品。

- **30 分钟**：`pip install alang-dsl`，用内置 `mock` agent 跑出第一张评测表，不配 API Key。
- **1 天**：用 `alang fit` 对 3–6 个模型配置做对比，不只看单价，而是算「单次成功成本 = 总成本 ÷ 通过次数」。
- **选做**：216 次真实调用的技能包消融，理解“为什么满分模型反而不该默认加技能包”。
- **4 周**：把示例题换成自己的 10–20 道题，留下逐题证据、失败样例和边界说明。

👉 **完整教程（含简历句式、面试 5 问、4 周路线）**：[`docs/LEARN_AGENT_WITH_ALANG_CN.md`](docs/LEARN_AGENT_WITH_ALANG_CN.md)

> **如果你也在找工作或做课程项目**：不用把项目包装成“全能框架”，只要讲清楚「我设了什么门禁、为什么选这个配置、这个实验不能证明什么」，就已经比大多数 demo 更有说服力。

> **如果 A-Lang 帮你省了一次评测返工**：欢迎给仓库一个 [Star](https://github.com/tian77-jq/A-Lang)，或把真实失败案例 / 想接入的框架发到 [Issues](https://github.com/tian77-jq/A-Lang/issues) · [Discussions](https://github.com/tian77-jq/A-Lang/discussions)。被采纳的案例会进入回归集和下一版发布说明。

### 和常见工具的区别（定位差异，不是优劣）

| 你可能已经用过 | 它擅长的 | A-Lang 多走的一步 |
|---|---|---|
| Ragas / DeepEval | RAG / LLM 指标计算 | 指标之上做断言强度审计（L0–L5）、压测与故障注入、输出优化建议 |
| OpenAI Evals / 自写脚本 | 跑数据集、算通过率 | Python 内嵌 DSL、金标/逐题断言、回归 diff、JUnit 与 CI 门禁 |
| LangSmith / 托管平台 | 线上观测与协作 | 纯标准库本地可跑、零依赖、trace 可离线体检，不绑平台 |
| AgentBench / 论文基准 | 统一榜单与模型对比 | 面向「你自己的 Agent」：架构评审、知识库调参、真实踩坑库 |

> **接口自 0.19.9 起冻结**（[`docs/API_FREEZE_v1.md`](docs/API_FREEZE_v1.md)）：198 个公开导出、
> 21 个核心签名、17 个 CLI 子命令有机器门禁 [`tests/smoke_v32.py`](tests/smoke_v32.py)，
> 删一个就红。只想先跑起来？直接看 [`docs/FIRST_USER.md`](docs/FIRST_USER.md)（30 分钟，不改你现有系统）。

## In three sentences: who it is for, what it solves, what you get

1. **For whom**: people who already have a QA / agent system running but cannot say how much
   better it got after switching models or rewriting prompts — students doing a thesis or a
   competition project, and small teams that have to ship.
2. **What problem**: no shared question set, no shared judgement, no CI-consumable verdict.
   "It feels much better" becomes the conclusion, regressions go unnoticed, and a confidently
   fabricated answer can top the board.
3. **What you get**: `pip install alang-dsl`, wrap any agent as an ALP service, run one question
   set with one command, and get **scores + 95% intervals + JUnit + a run-to-run regression diff**;
   when the assertions are too weak it **refuses to claim "quality"** (counted evidence caps at 88,
   structure-only at 72, no assertions at 55) instead of handing you a flattering number.

> **"Write agents like Python. Test them like a production system."**
>
> A-Lang is a **Python-embedded Domain-Specific Language (Internal DSL)** that collapses
> **agent registration · dataset binding · evaluation · fault-injection stress testing · diagnosis**
> into one minimal, composable workflow — **no compiler, no new syntax, just Python.**

> 🇨🇳 **一句话**：把智能体当成一个「值」`load()` 进来，就能 `print` / `for` / `press` / `eval`——
> 注册、数据集、金标评测、并发压测、故障注入、判官诊断，一行一个动作。核心零依赖（纯标准库）、
> MIT 开源；默认接入 DeepSeek-V4-Pro，也支持本地微调小模型与离线启发式。
> 看到能力全貌 👉 [中文宣传册](docs/PRODUCT_BRIEF_CN.md) · [5 分钟上手](docs/QUICKSTART_CN.md)

> ### 🧪 A-Lang Bench · 独立评测页
>
> **把「看起来答对了」，做成证据站得住。** 6 套公开判据 / 44 条可机检用例 / 32 个被测（30 只合成体 + 2 个真实接线）/ 192 组运行 / 1408 次判定——分数之外，直接看见它分不分得开、错在哪。
>
> <a href="https://tian77-jq.github.io/A-Lang/bench/"><img src="https://raw.githubusercontent.com/tian77-jq/A-Lang/main/docs/assets/bench-preview.png" alt="A-Lang Bench 评测页预览" width="720"></a>
>
> **[👉 打开 Bench 评测页](https://tian77-jq.github.io/A-Lang/bench/)** · 数据来自公开快照，可在线核对。
>
> 🔬 **36 只合成体 × 11 套口径 + 多轮反迎合**实测 → **[判别力报告](alang-agent-zoo/DISCRIMINATION-REPORT.md)** 与 **[最新发现](alang-agent-zoo/EVAL-FINDINGS.md)**：二手来源盲信/伪精确/过度纠偏/校验表演在 `qa_citation` 下 100%、`citation_support` 下 0%；校验表演在 `tool_args` 排第 1、`tool_quality` 下 0%；受挤压就改口单轮全对、第二轮被质疑即改口，必须逐轮断言。
>
> 📦 **不想先学协议？直接拿开放数据跑**：36 个说 ALP 协议的确定性智能体、11 套断言 / 108 条题、知识库、多轮套件与 17 条实测记录，已打包成一个 70KB 的 [`alang-open-data-v1.json`](alang-agent-zoo/open-data/alang-open-data-v1.json)；纯标准库即可查看协议对话。3 步开跑：`git clone https://github.com/tian77-jq/A-Lang.git` → `cd A-Lang/alang-agent-zoo` → `python run_eval.py --set qa_citation --mode inline`。👉 **[开放数据与 Agent Zoo 中文指南](docs/OPEN_DATA_CN.md)** · [Open Data 说明](alang-agent-zoo/open-data/README.md)

---

## 💡 The gap A-Lang fills

The agent ecosystem is fragmented: you *build* an agent in one framework, then hand-roll
hundreds of lines of concurrency + scoring glue just to *test* it.

| Category | Example projects | What's missing |
|---|---|---|
| DSL, no eval/stress | Nexa (AGPL-3.0), AgentScript (closed runtime) | evaluation + stress |
| Eval, no DSL | AgentCompass, EvalScope, ageval | DSL + stress |
| Stress, no eval-DSL | RateMyAgent, agentstorm | eval + DSL |

**A-Lang is the one form that unifies `DSL + evaluation + stress + judge + data flywheel`.**
A full competitive mapping lives in [`docs/A_LANG_COMPETITIVE.md`](docs/A_LANG_COMPETITIVE.md).

---

## 🧭 One command, full chain (v0.18)

Most tools measure one thing well. Production readiness needs the **whole chain**, because
a great pass-rate with a 3s P95, or a fast agent that silently fails on tool errors, is not shippable.

```bash
alang pipeline --agent mock --qps 20 --duration 2 --out reports/pipeline
```

| Stage | What is measured | Real metric you get |
|---|---|---|
| 🧠 **brain** | intent recognition on a labelled set | accuracy + misclassified samples |
| ✋ **hands** | tool calling (chain / args / fallback) | pass-rate, arg-accuracy, recovery |
| 📚 **knowledge** | chunking × top_k, auto-tuned by RSI | recall@k, context cost, gain vs baseline |
| ⚡ **harness** | target-QPS load with token-bucket pacing | actual QPS, P50/P95/max, error rate |
| 🩹 **healing** | fault injection → diagnose → retry → re-test | recovery rate, root cause, category |
| 🔁 **rsi** | self-optimisation over real knobs | learning curve, best params, gain |

Everything is pure standard library and runs offline. Point it at a real service instead:

```bash
alang alp serve --agent mock --port 8800      # wrap any agent as an ALP service
alang alp verify --endpoint http://127.0.0.1:8800   # 12-point conformance check
alang pipeline --agent http://127.0.0.1:8800 --qps 50 --duration 5
```

### New in v0.19 — evidence a CI can actually gate on

Ten releases (0.19.0 → 0.19.9) with one theme: **the number on the board has to survive review, and a
pipeline has to be able to fail because of it.** Every item below was driven by a measured defect,
not by a feature list.

| Capability | Command / API | Why it matters |
|---|---|---|
| **Evidence classes** | `classify_assertions`, `alang assertions` | *counted* evidence (`citations_gte`, `tool_count`) caps at 88 and never claims quality; only *verifiable* evidence (`citation_contains`, `tool_arg`) reaches 100 |
| **Assertion ladder** | `alang verify`, `alang.verify` | which rung (L0–L5) your assertions actually sit on, and what that rung can see: 14 mutant agents (10 defective) × 38 items, ~5 s, offline — L1 still hands a fabricator 100.00 ([docs](docs/VERIFY_LADDER.md)) |
| **Ladder gate** | `alang pipeline --require-level L4` | the default pipeline assertion is `no_error` (L1); the gate refuses to let a 0.8-score pipeline imply `quality`, and can print that rung's MS/Det/RV as evidence |
| **Cross-vendor check** | `tools/xvendor.py` | same ladder against 8 deployed models from 2 vendors: all drop (15.35–29.39 pts), τ(L1,L5)=0.643, p=0.031, 5/28 inversions; a live 6-model Qwen run (684 calls) drops 37.72–49.12 with ranks rewritten (flash 1→3, plus 4.5→1) |
| **Confidence interval** | `metrics.pass_rate_ci` | Wilson 95% interval + standard error — 5/5 and 50/50 stop looking equally certain |
| **Run fingerprint** | `RunMeta.suite_fingerprint / python / platform / alang_version` | two runs are only comparable when it is the same suite on the same stack |
| **Regression gate** | `alang diff A B`, `alang eval --diff BASE` | exit `4` = not comparable, `5` = regression; the report states both "intervals overlap" and the per-case regressions, plus failure-pattern deltas (resolved / new / persisting) |
| **JUnit for CI** | `alang eval --junit`, `leaderboard --junit`, `pipeline --junit` | one `testcase` per suite case / contestant / stage; `<error>` (crashed) stays apart from `<failure>` (asserted wrong) |
| **HTML run report** | `report.eval_html()` | metric cards, pass-rate bar and a per-case table (including the input) in one self-contained file |
| **Honest thresholds** | `meets_thresholds` | no thresholds + any failed case ⇒ exit 1 (it used to exit 0 and print "met"); `by_tag.<tag>.pass_rate` adds per-group floors so a critical group cannot hide behind the overall average |
| **Offline probe backend** | `probe_agent`, `build_probe_env` | wraps a pinned-commit probe subprocess as an Agent: inherits only a minimal env whitelist (never API keys, `PYTHONPATH`, or framework switches like `*_DISABLE_TRACING`), passes the case input through `input_env`, parses `ALANG_RESULT=<json>`, and fails closed (`decision=ERROR`) on non-zero exit, timeout, missing result line or invalid JSON |
| **Crash-safe checkpoint** | `Checkpoint.update()`, `_FileLock` | cross-process concurrent updates: 90/90, no lost writes, no `PermissionError` |
| **ALP status codes** | `_STATUS_BY_KIND`, `max_body_bytes` | 400 / 413 / 502 finally match the semantics, and clients read back the structured error body |
| **CLI error discipline** | — | a wrong `--questions` path prints one line and exits 2 — no traceback, and it can no longer masquerade as "the agent failed" |

Exit codes are part of the contract now (CI branches on them, not on log parsing):

| Command | Codes |
|---|---|
| `eval` | `0` met · `1` not met (no thresholds: any failed case) · `2` degraded measurement · `3` invalid measurement |
| `diff`, `eval --diff` | `0` no regression · `4` not comparable · `5` regression |
| `diff` / `leaderboard` / `pipeline` | `2` unreadable input or unwritable export path |
| `pipeline` | `0` overall ≥ 0.6 · `1` below |

```bash
alang eval --suite agent_baseline --agent mock --junit junit.xml
alang diff runs/<base>/result.json runs/<cand>/result.json      # exit 5 on regression
alang leaderboard --target http://a --target http://b --preset qa_cited --junit board.xml
```

### New in v0.20.0 — 够用线 Model Fit

不选最贵的，选「过线且每次成功最便宜」的。`alang fit` 用你自己的题集，把「模型 + 提示词 + 工具 + 技能包 + 校验器」当成完整配置来实测：

- **先过硬门槛再比省钱**：通过率、全次通过率 `pass^k`、错误率、P95、成功成本、月成本、断言档位；
- **单次成功成本 = 总成本 ÷ 通过次数**：失败调用与重试都算钱，缺 `usage.cost` 不会冒充 0；
- **看见抖动**：同一题重复 `repeat` 次（默认 3），只有每次都过才算稳；
- **统计不确定性与失败定位**：每行带 Wilson 95% 置信区间，小样本/区间过宽会提醒；列出未全过的题、标签、抖动与首个失败样本，直接指向要修哪类题；
- **多厂商一键配置**：`alang fit --config examples/model_fit_multivendor.json` 支持 Qwen / DeepSeek / 智谱 GLM / Kimi 等 OpenAI 兼容端点；密钥只写环境变量名，拒绝明文；
- **路由预览是上限估算**：便宜先走、失败升级参考能省多少，同时明确假设与未计项；
- 演示「小模型 + 技能包」相比旗舰成功成本省 **96.5%**、月成本 ¥20 vs ¥600（合成演示，非真实跑分）。
- **真实首测（2026-12-20）**：Qwen 三档 × 裸跑/技能包 × 12 题 × 3 次 = 216 次真实 API 调用（约 ¥0.588）。推荐 **`qwen-plus（裸跑）`**：通过率 100%、pass³ 100%、单次成功成本 ¥0.000197，较旗舰 `qwen3.8-max` 省 **96.96%**；`qwen-flash` 挂技能包从 75.0%→88.9% 但仍未过 90% 门禁。报告与题集见 [`reports/model_fit_real_2026-12-20/`](reports/model_fit_real_2026-12-20/README.md)。
- **多厂商实测（2026-12-20）**：Qwen / DeepSeek-V4.1-Flash / 智谱 GLM-5.4 / Kimi-K3.1-Pro / 旗舰共 6 个裸模型 × 12 题 × 3 次（216 次调用，约 ¥0.946）。`qwen-plus（裸跑）` 仍最省（100% 通过，¥0.000197/次成功，较旗舰省 97.1%）；DeepSeek-V4.1-Flash 也过线（¥0.000512/次成功）可做备选；GLM/Kimi/旗舰都 100% 但成本超 ¥0.001 门禁。报告见 [`reports/model_fit_multivendor_2026-12-20/`](reports/model_fit_multivendor_2026-12-20/README.md)。

```bash
alang fit --demo                         # 3 个配置 × 12 题 × 3 次合成演示
alang fit --target ... --label ... --suite my_suite.json --repeat 3 \
  --min-pass-rate 0.90 --min-pass-all-rate 0.80 \
  --max-cost-per-success 0.02 --volume 10000 --gate --md fit.md --json fit.json
# 多厂商配置（环境变量令 key_env 指向密钥）
alang fit --config examples/model_fit_multivendor.json \
  --suite data/model_fit_real_suite.json --repeat 3 \
  --min-pass-rate 0.90 --min-pass-all-rate 0.80 --gate --md fit.md --json fit.json
```

真实 API 复现：`python scripts/run_model_fit_real.py --repeat 3`（需 `DASHSCOPE_API_KEY`，约 ¥0.6）。`api_agent` 现已自动记录真实延迟、估算 `usage.cost`，并从裸 JSON 或 Markdown 代码围栏（json）回复中解析 JSON 对象。

完整说明：[`docs/MODEL_FIT_CN.md`](docs/MODEL_FIT_CN.md)；理论推导：[`docs/MODEL_FIT_THEORY_CN.md`](docs/MODEL_FIT_THEORY_CN.md)。`fit` 只支持单轮 `expect` 用例；多轮套件先用 `run_suite`。

### New in v0.20.0 — 级联组合 Cascade：从「选一个模型」到「排一支接力队」

单模型选型之后，真正的省钱做法常常是**便宜模型先答，确定性校验失败再升级到强模型**。`alang cascade` 读取 fit 的逐题逐次证据，枚举长度 1–3 的有序接力链，在原门禁下选**单次成功成本最低**的组合，并披露理想校验器/题目内独立等假设：

```bash
alang fit --config examples/model_fit_multivendor.json \
  --suite data/model_fit_real_suite.json --repeat 3 \
  --min-pass-rate 0.90 --min-pass-all-rate 0.80 --max-cost-per-success 0.001 \
  --json fit.json --md fit.md
alang cascade --fit fit.json --max-stages 3 --gate --md cascade.md --json cascade.json
```

- 每一棒给出被调用概率、边际成功增益、边际成本、单次调用成本与 P95；
- 候选表同时保留未过线方案，说明“差在哪”，不把失败方案包装成推荐；
- `cascade` 不调用模型、不执行路由，只做离线编译；落地前必须验证校验器误放行率与额外延迟；
- 合成演示：便宜模型单模型 55.6% 不过线 → 中模型 100%/¥0.0100 → 级联「便宜 → 中」估算 100%/¥0.006444，省 35.6%（演示数据，非真实跑分）。

完整说明：[`docs/CASCADE_CN.md`](docs/CASCADE_CN.md)。

**真实多厂商结果（2026-12-20，6 配置 × 12 题 × 3 次 = 216 次真实调用，约 ¥0.96）：** 单模型推荐 `qwen-plus（裸跑）`（100%，单次成功成本 ¥0.000197，月 ¥1.97）；`alang cascade` 离线编译推荐 **`qwen-flash（裸跑） → qwen-plus（裸跑）`**，升级率 16.7%，估算单次成功成本 **¥0.000121**，较单 qwen-plus 再省 **38.5%**，较旗舰 qwen3.8-max 省 **98.1%**。多阶段数字是依赖「理想校验器」假设的估算，不是上线实测；完整候选表、失败题定位与复现命令见 [`reports/cascade_real_2026-12-20/README.md`](reports/cascade_real_2026-12-20/README.md)。

### New in v0.20.0 — 全链路体检 Pulse：一张能签字的六维放行单

选对模型、排好接力队之后，上线前还差一张总账：**可观测性、成本价格、质量效果、用户满意度、可复用性、安全性**。`alang pulse` 把已有证据拼成六维体检：

```bash
alang pulse --demo          # 合成演示：故障 trace 被 P0 一票否决
alang pulse --trace trace.jsonl --fit fit.json --cascade cascade.json \
  --feedback feedback.json --manifest examples/agent_manifest.json \
  --slo-p95-ms 6000 --gate --md pulse.md --json pulse.json
```

- **没测就不猜分**：缺证据的维度标「未测」，综合分只按已测维度权重归一，同时披露覆盖率；
- **硬伤一票否决**：运行出错 trace ≥20%、明文密钥、未脱敏 PII、副作用工具无人工确认、安全评测 <80% → `blocked`；
- **不虚高**：满意度按 CSAT 的 Wilson 95% 下界计分；缺安全评测安全分封顶 55；级联节省只作估算提示、不计分；
- **`--gate` 可直接进 CI**：非 `ready` 退出码 1（P0 / 证据不足 / 综合分低于 70 / 任一维 <60 / 仍有 P1 未关闭）。

示例报告（**trace 与 fit 为真实调用；反馈/清单/安全测评为合成样例**）：真实 qwen-plus 24 次调用 0 错误、P50 772 ms，但 P95 8023 ms 超过 6000 ms 目标；真实 fit 推荐 qwen-plus 单次成功成本 ¥0.000197；Pulse 综合 94.4/100 仍给出「需优化后再放行」，不让平均分掩盖 8 秒尾延迟。完整报告、口径与复现命令见 [`reports/pulse_real_2026-12-20/README.md`](reports/pulse_real_2026-12-20/README.md) 与 [`docs/PULSE_CN.md`](docs/PULSE_CN.md)。

### New in v0.19.10 (unreleased) — the criteria, turned on themselves

Three additions, each one closing a hole the previous report had written down as unsolved.

| Capability | Where | Why it matters |
|---|---|---|
| **Per-question criteria** | `press(expect_by_question=…)`, `Leaderboard(expect_by_question=…)` | global `expect` can only say "every question must look like this"; it cannot say "this question is 0.19.9, not 0.18.1". Per-question keys are *merged* over the global ones, so adding one `contains` never silently drops `decision` / `citation_supports` |
| **Honest denominator** | `PressReport.pass_rate` | was `passed / n`; with per-question criteria that quietly counted un-judged questions as failures. Now it is `passed / judged` |
| **Similarity choice, measured** | `alang-agent-zoo/bench/sim_compare.py` | bigram vs LCS vs difflib on real zoo answers: honest floor 56–68%, fake ceiling 64–73% — they **overlap**, so the operating point (0.4) is chosen for margin, not for a fantasy of clean separation |
| **Fine-tuning regression gate** | `alang-agent-zoo/finetune_check.py` | compares two versions suite-by-suite instead of on an average; any drop > 5 pt exits 1. A tuned model that gains on QA but loses citations fails the gate |

```bash
python run_eval.py --all --mode inline --findings   # 36 agents × 11 criteria + multi-turn
python run_multiturn.py                             # 双轮反迎合逐轮判定
python bench/sim_compare.py                         # why 0.4, with numbers
python finetune_check.py --base tool_trace --tuned tool_wrong_arg   # exit 1 = regression
```

#### v0.19.10 addendum (2026-12-18) — a third-party audit, re-checked and closed

A community closed-box audit of `alang-dsl 0.18.4` (isolated venv, 10 scripts, 208 checks,
PyPI wheel/sdist SHA256 verified) raised three findings. Status on current main:

| Finding (0.18.4) | Status on main (0.19.10) | Pinned by |
|---|---|---|
| **F1** `eval_chunking(..., chunkers=["ontology"])` raised `TypeError` (missing `ontology_terms`) | fixed: `OntologyChunker(ontology_terms=())` has an empty default, `eval_chunking(..., ontology_terms=[...])` forwards terms, and `alang serve` accepts `ontology_terms` | `tests/smoke_v37.py` |
| **F2** README quick-start `run("帮我比较 LangGraph 和 LlamaIndex")` failed on a stock install without saying how to plug a framework in | fixed: `load()`/`run()` error now names `register(name, spec)` with examples; the README sample registers both names first | `tests/smoke_v37.py` |
| **F3** `alang alp spec` printed "not installed" and still exited 0 | fixed: `alang/specs/{ALP,AER}_SPEC.md` ship inside the wheel (verified on a freshly built wheel); a genuinely missing spec now exits 1 | `tests/smoke_v37.py` |

#### Tune — an evaluation that ends in an actionable suggestion

`alang tune` sweeps the two knobs that quietly decide retrieval quality, latency and token
bill, then turns the measurements into prioritized advice instead of leaving a table to read:

- **Chunking sweep** — strategy × size × overlap (`fixed` / `recursive` / `sentence` /
  `parent_child` / `ontology`): chunks, mean size, sentence-boundary integrity, recall@k,
  precision, MRR, average context chars (a token-cost proxy) and per-query ms.
- **Vector-dimension sweep** — recall / MRR / mean & p95 latency / float32 memory estimate /
  index build time per dimension, so "64 dims is enough here" is a measurement, not a guess.
- **Advice, not just numbers** — `recommend_chunking()` / `recommend_dim()` pick the cheapest
  configuration that loses at most `tolerance` recall, and `advise()` emits P0 / P1 / P2 items:
  low recall → raise `top_k` / add ontology terms / switch to RRF; same recall at ≥1.5× less
  context → switch config; smaller dim with equal recall → cut memory and latency.

```bash
alang tune --k 3 --md tune.md --json tune.json       # built-in KB: 9 chunk configs × 5 dims
alang tune --docs corpus.txt --queries qa.tsv        # your corpus; TSV = question<TAB>gold
```

Python: `tune_kb(docs, queries)` · `sweep_chunking(...)` · `sweep_vector_dims(...)` ·
`alang nl`: `"帮我做知识库调优"` routes to the same path (`action="tune"`). Default vectors are
deterministic ngram hashing (a reproducible baseline); pass
`embed_fn=make_embedding("api", ...)` to sweep a real provider's dimension curve.

#### Architect — from "how did it score" to "what should it become"

`alang review` turns an evaluation into an architecture and product judgement. It scores an
8-axis task profile (complexity, determinism, knowledge, tools, multi-turn, independent
perspectives, risk, cost/latency pressure) against 9 architecture patterns and 13 domains
(12 vertical + general), then answers three questions in one report:

1. **Architecture fit — is multi-agent worth the money?** A deterministic financial-report
   verification agent built as 4 experts is judged `over_engineered` (score 56/100) and gets
   an executable migration path back to a workflow: rules compute, one model call per
   judgement node, citations, human gate — plus the expected 2–5× call overhead of experts
   and 50–80% savings from collapsing to one chain. Industry research built as a single
   tool loop is judged `under_engineered` and told how to split into a supervisor + experts.
2. **Technical + business + product advice** — P0/P1/P2 items across tools (contracts,
   `eval_toolcalls`), knowledge base (`alang tune`), deterministic checks, human gates,
   auditability, positioning ("who / what / why"), trust (conclusion → evidence → metrics),
   pricing anchors and domain-specific risks, with per-domain KPIs and must-have controls.
3. **Evaluation plan** — the 9 axes of agent evaluation (task success, tool use, workflow,
   RAG, reliability, safety, efficiency, multi-agent collaboration, product experience),
   each mapped to the A-Lang tool that measures it, plus the next commands for this agent.

```bash
alang review --preset fin_multiagent --md review.md --json review.json
alang review --domain finance_verify --pattern workflow --purpose "核验年报" --hitl --kb --checks 6
alang review --list domains        # also: patterns / axes
```

Python: `review_agent(profile)` → `AgentReview` (`to_markdown` / `to_dict`) ·
`build_profile({...})` · `task_traits` · `rank_patterns` · `migration_steps` ·
NL: `"帮我评审一下这个多智能体财报核验智能体的架构"` → `action="review"`.

#### Lessons — real scars, not best-practice folklore

The advice is backed by a reusable case library distilled from real projects (Hengjian
financial-report verification, the FDE industry-research expert team, and a real-browser
multi-agent run where the top gear hung on "executing" until a human stopped it). Eleven
lessons carry symptoms, root cause, fixes, acceptance checks and an anti-pattern trap, and
`review_agent` matches them to the profile by **symptom keywords (3) > same domain (2) >
same architecture (1)**, adding a `lessons` section (九) plus P1 items when a known symptom
is spelled out:

- **Role drift** (`role_drift`) — experts start answering for each other / the supervisor
  flattens open disagreements; fix with task packets (scope + prohibitions + deliverable
  fields), isolated contexts, structured result cards, a separate audit node, and
  `alang.swarm` mesh/consistency thresholds.
- **Rule overload** (`rule_overload`) — a pile of if-else/regEx walls leaves the model
  filling blanks and kills long-tail requests; the 5-layer split (`RULE_MODEL_LAYERS`:
  safety → computation → judgment → verification → presentation) says rules only guard
  "what must not happen", tools own "is the number right", and judgement goes back to the
  model, with per-rule hit/misfire telemetry and fail-open outside red lines.
- **Numbers never generated by the model** (`number_from_model`), **intent taxonomy
  mismatch** (a 0.6B general intent model scored 70.8% on a finance holdout because the
  label space was wrong), **multi-agent timeout/settlement**, **human publish gate**,
  **progressive disclosure**, **doc-vs-implementation drift** (claimed 8 banks, shipped 5),
  **eval honesty** (never sell a 0-baseline as an improvement), **single entry before
  expert team**, and **honest "not registered / no evidence" as a first-class outcome**.

```bash
alang review --list lessons                  # also: layers
alang review --preset fin_drift_case --md drift.md --json drift.json
alang review --domain general --pattern workflow --purpose "客服回复" --symptoms "超时,卡住" --rules 35
```

`SystemProfile` gained `symptoms` and `rule_count` (>=30 handwritten rules triggers a
"rule load" P1 item); `match_lessons(profile, limit=6)` is usable standalone and
exported at package top level together with `LESSONS`, `RULE_MODEL_LAYERS`, `get_lesson`.

#### Observe — runtime observability checkup (traces in, bottlenecks + fixes out)

Evaluation tells you whether the agent got the right answer; `alang observe` tells you what
actually happened while it ran. It ingests the JSONL written by `alang.trace` (or tolerant
OTel-shaped spans: `start_time_unix_nano`, `status_code`, key/value attribute lists, JSON array
files, or in-memory `Span` objects) and produces a human-first report:

1. **Where it is slow** — span P50/P90/P95/P99, trace-level end-to-end latency, the slowest
   spans, self-time attribution by span name (inclusive minus direct children, labelled as an
   approximation), and the longest root-to-leaf critical path per trace.
2. **Where it fails** — failure clusters normalised by span name + error signature
   (`timeout: HTTP 504 for request 12345` → `timeout: HTTP N for request N`), root-cause
   candidates (deepest, earliest failing leaf), and repeated-call loop warnings (same span
   name ≥ N times under one parent, or repeated along a parent chain — parallel root spans from
   a batch or load test are not loops; each warning carries a `reason`). `alang press` now binds
   its worker-thread `agent.ask` spans under the `press` root span in the same trace, so the
   batch → request hierarchy and critical path are visible to `observe`.
3. **Where the money goes** — token and cost totals by model and by span name when attributes
   carry `tokens` / `prompt_tokens` / `completion_tokens` / `cost_usd`; if nothing is recorded
   it says so explicitly instead of inventing numbers.
4. **Observability maturity** — a 7-dimension scorecard (correlation, completeness, error
   visibility, latency diagnosability, cost visibility, failure attribution, capacity/parse
   honesty) plus a health verdict (healthy / degraded / failing / empty) and optional SLO
   checks (`--slo-p95-ms`, `--slo-error-rate`).
5. **Robustness** — empty files, malformed lines, non-object records, missing trace/span ids,
   orphans, duplicate span ids, negative durations and unfinished spans never crash the
   report; they are counted, disclosed in section 五 and turned into prioritized advice.

```bash
alang observe --demo --md observe.md --json observe.json
alang observe --trace spans.jsonl --slo-p95-ms 3000 --slo-error-rate 0.05
# Import existing exports without rewriting them: OTLP, OpenAI Agents SDK, LangGraph,
# smolagents get_full_steps(), or Google ADK Event/Session JSON
alang observe --trace smolagents_steps.jsonl --trace-format auto
alang observe --trace google_adk_events.json --trace-format google-adk
```

smolagents users can append `json.dumps(agent.memory.get_full_steps(), ensure_ascii=False)` as one
JSONL line per run; `observe` maps Action/Planning steps to timed LLM spans, keeps tool calls as
untimed child spans (never invents per-tool latency), records errors once, and reports missing
timing/token fields honestly. See [`docs/FRONTIER_AGENT_CN.md`](docs/FRONTIER_AGENT_CN.md) §2. The report's
`provenance` block records the detected format, input kind and whether an adapter was applied, so imported
snapshots are not mistaken for native live traces.

Google ADK `Event` / `Session` JSON is also accepted directly. The adapter walks **every** part
(not just `parts[0]`), creates one TOOL child per `function_call` so parallel calls are not dropped,
keeps thought text separate from visible text, and only treats a visible-text event with no tool
calls/responses as `FINAL_ANSWER`. Audit attributes (`adk.pre_tool_thought`,
`adk.thought_before_text`, `adk.parallel_tool_calls`, `adk.unparsed_parts`) make replay truncation
visible; missing event timing is never invented.

Python: `observe(source, name=..., slo_p95_ms=..., slo_error_rate=...)` → `ObserveReport`
(`to_markdown` / `to_dict`) · `demo_trace()` for a deterministic sample ·
NL: `"用演示 trace 分析可观测性"` → `action="observe"`. `alang review` now also lists
`alang observe` in its evaluation plan, and CLI failures in `review` / `observe` exit 2 with a
one-line reason instead of a traceback.

Code-quality self-check on main after the fixes (also cleared the 3 `tools/` debt items the audit's
numbers would have exposed — `zoo_dashboard.py` template split into `tools/zoo_dashboard.html`,
`suite_gate.py` main split into helpers, two unused imports removed):

```text
$ python -m alang quality
代码质量体检：57 个文件 / 21555 行代码
  评分 94.35（A）  正确性 100.00 / 可维护性 100.00  error=0 warning=0 info=42
```

`python tests/smoke_v02.py` … `smoke_v41.py`: all green (v25/v26 assertions that had drifted from
the 30-agent zoo were updated to match current behaviour; v16's action-space assertion now
lists `tune`, `review` and `observe` alongside `algos` as language-side actions outside the 7-label local model).

Per-version detail: [`CHANGELOG.md`](CHANGELOG.md) · `docs/RELEASE_NOTES_v0.19.{0..9}.md`

### New in v0.18 — the pipeline, in one command

| Capability | Command / API | Why it matters |
|---|---|---|
| **Native eval engine** | `alang eval --suite agent_baseline --agent mock` | `pip install alang-dsl` no longer needs an external eval center (`core`); suites, checks, thresholds and reports are built in |
| **Full-chain pipeline** | `alang pipeline`, `run_pipeline()` | six stages, one report, one score, per-stage suggestions |
| **ALP v1 spec (frozen)** | [`docs/ALP_SPEC.md`](docs/ALP_SPEC.md), `alang alp spec` | third parties can implement the protocol without installing this package |
| **ALP conformance** | `alang alp verify --endpoint URL` | 12 checks; proves an implementation is `alp/1` compliant |
| **A2P state report protocol (`a2p/1`)** | [`docs/A2P_SPEC.md`](docs/A2P_SPEC.md), [`docs/A2P_STATE.schema.json`](docs/A2P_STATE.schema.json), `alang a2p spec / validate` | long-horizon runs report standardized JSON state evidence (interrupt/recovery/state checks); `alang horizon --input runs.a2p.jsonl --gate` consumes it directly — no full trace upload, no control over the agent's internals |
| **Algorithm catalog** | `alang algos`, `alang algos --bench` | 23 algorithms across slicing / retrieval / tool-selection / comms / optimisation / fine-tuning, each tagged with the stage it belongs to |
| **Algorithm comparison** | `compare_retrieval()` | BM25 vs bigram vs vector vs RRF on the same corpus, recall@1 + MRR + context cost |
| **Code quality self-check** | `alang quality --md q.md` | AST audit (unused imports, silent excepts, long functions, heavy imports) with correctness / maintainability split |
| **Isolated config** | `ALANG_HOME` env var | tests and CI never read a developer's real API key |

### New in v0.18.1 — a leaderboard that cannot crown a hallucination

Measured, not assumed: with the usual `decision=ANSWER + no_error` assertion, an agent that
confidently invented "the year 1374, accuracy 98.6%" scored **100.00 and took first place**,
while the rule-following support agent came fourth. The formula was fine; the *evidence* was too weak
to justify a perfect score.

Scores are now capped by assertion strength, and the board says which question it actually answers:

| Assertion tier | Evidence | Cap | Board verdict |
|---|---|---|---|
| **strong** | verifiable evidence: `citation_contains` (citation points at a named doc), `tool_arg`, `tool_chain` | 100 | quality board |
| **medium** | content (`contains`, `text`, `regex`) **or counted evidence** (`has_citation`, `citations_gte`, `tool_called`, `tool_count`) | 88 | correctness / provenance board — fake citations still pass |
| **weak** | structure only (`decision`, `no_error`, `latency_lt`) | 72 | performance board — hallucination passes too |
| **none** | no assertions | 55 | performance board |

```bash
alang leaderboard --target http://a --target http://b --preset qa_grounded
alang assertions --expect '{"no_error":true}'   # exit 1: this cannot support a quality claim
```

JSON carries `assertions.tier`, `assertions.quality_claimed` and per-row `score_raw` / `score_cap`,
so CI can gate on it. Also fixed in this release: `load("http://host:port")` crashed instead of
routing to the ALP client; MCP servers replying `202 + empty body` to notifications broke the
HTTP transport; and MCP tool arguments were hard-coded to `question`, so `query`/`expression`
tools failed with missing-argument errors (now inferred from each tool's `inputSchema`).

### New in v0.18.4 — the checker turned on itself

`alang quality` scored this repo **67.40 (D)** before this release: 31 warnings, all technical debt
(long functions, too many branches, over-long lines) sitting in the exact modules users depend on.
This release pays that debt down with behaviour-preserving refactors, not suppressions:

| Module | Before | After |
|---|---|---|
| `alang/quality.py` | `check_file()` 173 lines / 76 branches | `_FileCheck` class: line → module → node rule groups |
| `alang/checkpoint.py` | `checkpointed_press()` 105 / 26 | plan → restore → one-record → aggregate helpers |
| `alang/compare.py` | `compare()` 101 / 26, `to_markdown()` 22 | `_build_qset` / `_press_one` / `_serial_one`, `_md_press` / `_md_serial` |
| `alang/config.py` | `resolve_diagnose()` 31 branches | `_pick()` priority list + `_provider_env_key()` |
| `alang/nl.py` | `run()` 20 branches | `_ACTIONS` dispatch table, one handler per action |
| `alang/suite.py` | `_compare()` 19 branches | `_COMPARATORS` registry of single-purpose predicates |
| `alang/report.py` | `compare_html()` 21 branches | headers / cells / winner / p95 helpers |
| `alang/webui.py` | 14 long lines, table HTML duplicated | `renderTable()` handles `_win`, one table builder |

```text
$ python -m alang quality
代码质量体检：39 个文件 / 12600 行代码
  评分 95.40（A+）  正确性 100.00 / 可维护性 100.00  error=0 warning=0 info=34
```

> Snapshot above is from the v0.18.4 checkout (alang/ + tools/). A stock wheel ships only the
> package (no `tools/`), so an installed copy reports slightly fewer files — a 2026-12-18
> third-party audit re-ran it and got 36 files / 12,144 lines, same 95.40 A+, error=0 warning=0.
> For the current main snapshot see the v0.19.10 addendum below.

Behaviour was held fixed on purpose: the daily report and the leaderboard markdown were snapshotted
before/after and compared byte-for-byte (ranking shuffles aside, since latency is measured live).
One real bug fell out of the refactor: `lte` / `gte` checks raised `TypeError` when the threshold was
not numeric; they now return `False` and record the miss instead of crashing the run.

Regression: `smoke_v22` 6 + `smoke_v23` 7 + `smoke_v24` 4 + `smoke_v25` 9 groups, all green;
the zoo's own `alang quality --path alang-agent-zoo` stays at 99.10 (A+).

### New in v0.18.3 — counted evidence no longer buys a quality claim

v0.18.1's tiers left one gap, and the zoo walked straight into it: `citations_gte=1` **counts**
citations but never **checks** them, so a fabricated `doc#ghost-1998` passed with 100% and ranked
first (99.64) on the default `qa_grounded` board. The same held for `tool_count` — under `tool_flow`
the "called the tool with wrong arguments" agent passed 100%, because only the call count was asserted.

Evidence is now split in two:

| Evidence kind | Checks | Tier |
|---|---|---|
| **counted** (proof that a citation/call exists) | `has_citation`, `citations_gte`, `tool_called`, `tool_not_called`, `tool_count` | medium (88), `quality_claimed=false` |
| **verifiable** (proof that the citation/call is *right*) | `citation_contains`, `tool_arg`, `tool_chain`, `tool_error` | strong (100) |

Consequences on the board: the headline reads *performance leader*, not *quality leader*, whenever
only counted evidence is present; the per-row note states that fabricated citations and
wrong-argument calls pass too; `alang assertions` prints the evidence composition.

```bash
alang assertions --expect '{"citations_gte":1}'      # exit 1: counted evidence, no quality claim
alang assertions --expect '{"citation_contains":"doc#xixia"}'   # exit 0
```

Migration note: a board that passed `expect={"citations_gte": 1}` and claimed quality now caps at
88. Add `citation_contains="doc#<id>"` (or `tool_arg`) to keep the 100 cap.

### New in v0.18.2 — a zoo that proves the board can tell behaviours apart

Twenty agents, each doing exactly one thing, run over **real ALP HTTP** with the same questions
and only the assertion set changed. Numbers below come from `run_eval.py --findings`, not from prose.

```bash
cd alang-agent-zoo
python launcher.py start          # 20 ALP services, ports 8801–8820
python run_eval.py --all --findings
```

| Assertion set | Tier / cap | The fabricating agent ("编造型") |
|---|---|---|
| `structure` (answered? errored?) | weak / 72 | **100% pass, rank #1** |
| `qa_grounded` (`citations_gte=1`) | strong / 100 → **medium / 88** since v0.18.3 | 0% pass, rank #14, 0.00 |
| `qa_citation` (+ `citation_contains="doc#xixia"`) | strong / 100 | 0% pass, rank #12, 0.00 |

Two scoring fixes came out of running it:

- **`citation_contains` was documented but not implemented.** It sat in `GROUNDED_CHECKS` while
  `agent.py` had no such assertion, so following the advice produced "unknown assertion" and a
  zero board. It now verifies citation *content*: a faked `doc#ghost-1998` fails where
  `citations_gte=1` happily passed it (99.67, first place).
- **A 0-pass agent kept ~50 points.** `0.2` base + latency credit meant a fast fabricator scored
  49.8 against 70 for a correct-but-slow agent. Rule: **asserted board + 0 passes ⇒ 0 points**,
  with `score_raw` kept for explanation.

Full write-up: [`alang-agent-zoo/README.md`](alang-agent-zoo/README.md) ·
[`alang-agent-zoo/EVAL-FINDINGS.md`](alang-agent-zoo/EVAL-FINDINGS.md) ·
[`docs/RELEASE_NOTES_v0.18.2.md`](docs/RELEASE_NOTES_v0.18.2.md)

### What "no big-model gamble" means

A-Lang never requires a specific LLM. A backend is one of:

1. **your own endpoint** — `api_agent(base_url=..., model=..., api_key=...)`
2. **your own service behind ALP** — `load_agent("http://host:port")`
3. **a local small model** — `--local-model Qwen3-0.6B --local-adapter <lora>`
4. **pure heuristics** — offline, deterministic, zero cost

The evaluation layer is identical for all four, which is what makes cross-backend comparison meaningful.

---

## ✨ Core features (v0.19.9)

- **Self-owned eval protocol (ALP)** — `alp_serve()` wraps any third-party agent into a zero-dep
  HTTP service (`/manifest` + `/eval`); `load_agent()` loads any ALP service back into an `Agent`
  you can feed to `press`/`compare`/`eval_suite`. Third parties plug in once via the protocol and
  get evaluated — no need to import our library.
  👉 **5-minute onboarding guide: [`docs/ALP_QUICKSTART.md`](docs/ALP_QUICKSTART.md)**;
  runnable demos: [`examples/alp_third_party.py`](examples/alp_third_party.py) (zero-dep) and
  [`examples/alp_quickstart.py`](examples/alp_quickstart.py) (via `alp_serve`).
- **A2P state report protocol (`a2p/1`)** — ALP normalizes "how to ask / how to answer"; A2P
  normalizes "how a long-horizon run actually went". An external runner writes one JSON report per
  run (`interrupted` / `recovered` / `recovery_attempts` / `step_budget_exceeded` / `state_checks`),
  either as a single object, a `{"reports": [...]}` container or JSONL. `alang horizon` recognizes
  `protocol: "a2p/1"` automatically, so no full trace or prompt upload is needed and A-Lang never
  controls the agent's internal flow. Protocol ≠ SDK: any language can emit the JSON.
  👉 Spec: [`docs/A2P_SPEC.md`](docs/A2P_SPEC.md) · Schema: [`docs/A2P_STATE.schema.json`](docs/A2P_STATE.schema.json) ·
  Protocol boundaries (ALP = Q&A face, A2P = process face, AER = diagnosis face): [`docs/PROTOCOL_BOUNDARIES.md`](docs/PROTOCOL_BOUNDARIES.md) ·
  CLI: `alang a2p spec / schema / validate --input runs.a2p.jsonl / demo`.
- **HTML report export (report)** — `report_html()` / `write_html()` turn any result object
  (`PressReport` / `CompareReport` / `IntentEvalReport` / `trust_report` / `ExecReport`) into a
  single self-contained HTML page: metric cards, tables, pure-CSS bars, print-friendly, no CDN and
  no JS. Ready to hand to a non-technical stakeholder.
- **Native suite runs → HTML + JUnit** — `run_suite()` writes `result.json` / `report.md` /
  `report.html` / `junit.xml` in one run; `report.eval_html()` renders metric cards with the Wilson
  interval and a per-case table, `report.junit_xml()` feeds any CI that speaks JUnit.
- **Regression gate (diff)** — `diff_runs(base, cand)` / `alang diff A B` compare two runs of the
  same suite: fingerprints decide comparability first (exit `4` if not), then per-case regressions
  and interval overlap are both reported (exit `5` on regression). Cases whose `input` or assertion
  `expected` values changed between runs are marked `changed` and excluded from paired regression and
  paired pass-rate deltas. `alang eval --diff BASE` does it right after a run.
- **Leaderboard (multi-agent scoring)** — `Leaderboard` plugs in N ALP services (or Agent/callable),
  runs the identical question set under the identical rate limit, and ranks them with a published
  formula: `100 × (0.5×pass + 0.3×latency + 0.2) × (1−error)²` (no assertions →
  `100 × (0.5 + 0.5×latency) × (1−error)²`). Speed is min-max normalised, sub-millisecond
  differences are treated as noise, and an always-failing agent scores exactly 0 — it cannot rank
  well by crashing fast. Export to `.md` / `.json` / `.html`; CLI: `alang leaderboard`.
- **Evaluation center (bench)** — `Dataset` (JSONL dataset load/save/stats/stratified split),
  `label_intents()` (LLM data labeling), `evaluate_intent()` (per-class P/R/F1 + confusion),
  `trust_report()` (accuracy + ECE calibration + confidence gap), `verify_code()` /
  `verify_across_environments()` (run LLM-generated code for real, across Python envs),
  `latency_stats()` (p50/p95/p99 linear-interpolation percentiles).
- **DeepSeek-V4-Pro by default** — default cloud model `deepseek-v4-pro` (1M context), used for
  intent reasoning and diagnosis with a circuit-breaker: no key or any failure falls back to the
  local heuristic in milliseconds (no hanging, no errors). `ALANG_LOCAL_ONLY=1` forces fully offline.
  `PRICING` covers peak/off-peak (`estimate_cost(..., peak=True)`); point `base_url` at your own
  vLLM/SGLang server for local deployment (no API key needed).
- **Fine-tuned intent model** — `alang-intent-0.6b-v2` (Qwen3-0.6B + LoRA, r=16): **dev 97.3%,
  test 98.7%, 7/7 actions correct on real inference**. Fine-tuned on A-Lang's own 7-action intent
  set (`compare`/`press`/`chunk`/`kb_eval`/`eval`/`diagnose`/`list`). `parse_intent(..., local_model=...,
  local_adapter=...)` runs it locally at zero API cost. Backend chain: cloud (DeepSeek-V4-Pro,
  default, with circuit breaker) → local model → heuristic — whichever is configured; no key or
  `ALANG_LOCAL_ONLY=1` falls straight back to local with zero network wait. Data builder, training
  script, model card, and honest base-vs-tuned eval are included (see `docs/INTENT_MODEL_CARD.md`).
- **A-Lang Studio workbench** — `python -m alang serve` starts a local web UI (zero-dep stdlib server):
  configure your own model API, pick a paradigm, click run, see the report. Point-and-click, no coding needed.
- **Algorithm library (application-oriented)** — dimension reduction (RP / PCA), clustering (k-means),
  retrieval acceleration (IVF / PQ) — each with a plain-language "what problem it solves / what gain it brings"
  description (`describe_algorithm()`), so non-CS folks can *see* the algorithm without hand-writing it.
- **Retrieval speedup + dim reduction** — `fast_retriever()` pre-embeds a corpus, optionally reduces vector
  dimension, and builds an IVF/PQ index; `benchmark_search()` measures flat vs ivf vs pq throughput/recall/speedup.
- **Model API driver** — `api_agent()` wraps any OpenAI-compatible `/chat/completions` endpoint
  (DeepSeek / Qwen / OpenAI / Moonshot) into an `Agent` you can feed to every operator.
- **Minimalist DSL** — `load()` an agent and you can `print` / `for` / `press` / `eval` it like a native Python value.
- **Framework comparison** — `compare()` runs N backends over one question set, ranked by
  pass-rate / latency / error-rate / **token cost**; `compare(mode="press")` runs the same
  backends under target-QPS concurrency, ranked by **throughput / latency / error-rate**.
- **Tool-calling evaluation** — `eval_toolcalls()` + `Answer.verify(tool_called / tool_arg /
  tool_chain / tool_error / …)` scores call-chain correctness, argument accuracy, and error recovery.
- **Chunking strategies** — 6 chunkers (`fixed` / `sentence` / `recursive` / `semantic` /
  `parent_child` / `ontology`) + `eval_chunking()` retrieval-quality scoring
  (recall@k / precision@k / MRR / granularity / context integrity).
- **Semantic chunking with real embeddings** — `make_embedding("ngrams")` (deterministic local
  vector, swappable for a fine-tuned embedding model) or `make_embedding("api")` (OpenAI-compatible
  `/embeddings`); `semantic` chunker now works out of the box.
- **Knowledge-base eval** — `eval_knowledge_base()` scores ontology coverage, index recall,
  knowledge-graph triples, and vertical-domain fit; `eval_graph()` adds entity/alias resolution,
  relation density, and contradiction detection.
- **Natural-language driving** — `parse_intent()` / `run()` turn "帮我比较 LangGraph 和 LlamaIndex"
  into a live `compare()`; heuristic intent recognition (your local fine-tuned model) +
  deep reasoning via any OpenAI-compatible API.
- **Model cards** — `model_card()` / `ModelCard` codify open-source fine-tuned-model disclosures
  (base model, params, method, data, license, eval) for the A-Lang model product line.
- **Multi-agent / mesh-topology eval** — `node()` / `router()` / `mesh()` + `eval_routing()`
  (routing accuracy / confusion matrix / latency), `eval_consistency()` (cross-agent agreement /
  consensus / outliers), `eval_mesh()` (topology validity / end-to-end + per-hop latency). Any
  `load()` backend — including `mcp_agent("mcp://…")` — can be a node, so **N MCP servers = one mesh**.
- **Read/write split testing** — `split_press()` drives read & write paths independently
  (read QPS / write QPS / read:write ratio / latency / error-rate) and measures **write backlog**
  (mean/P95 queue wait, peak depth, queued rate) via a serial write consumer.
- **Checkpoint & resume** — `checkpointed_press()` incrementally persists results (atomic
  `.tmp` + `os.replace`), so a long stress run resumes from where it stopped instead of restarting.
- **Token-level cost metrics** — `Answer.usage` → input/output tokens, cost (¥), TTFT; aggregated
  by `press()` and surfaced as a column in `compare()`.
- **Fault injection (chaos engineering)** — simulate real-world production failures
  (`timeout` / `ratelimit` / `malformed` / `server` / `drop`) with a single `fault_rate=0.3`.
- **Precise token-bucket rate limiting** — high-resolution pacing for stress runs (Windows high-res timer aware).
- **Hybrid judge system** — local heuristic rules **or** any OpenAI-compatible API (DeepSeek, Moonshot, OpenAI…)
  with key persistence (`~/.alang/config.json`) and source tracing.
- **MCP client** — `mcp://` (HTTP) and `mcp+stdio://` transports with **SSE streaming, decode-as-you-receive**.
- **Declarative suites** — `with suite("name")` for writing cases; `suite_from_json()` to import legacy suites;
  `verify_roundtrip()` to prove the round-trip is lossless.
- **Zero required dependencies** — pure Python standard library; only the optional `qr()` PNG needs `qrcode`.

---

## 📦 Quick start

```bash
# 方式一：从 PyPI 安装当前版 0.20.0
pip install alang-dsl==0.20.0    # distribution name on PyPI; import it as `alang`

# 方式一·备用：从 GitHub Release 的 wheel 安装（离线 / 内网可用）
pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.20.0/alang_dsl-0.20.0-py3-none-any.whl

# 方式二：取 0.20.0 源码包，离线 / 内网自己装（sdist 内含 docs/ 与 tests/，装完可自检）
# 从 GitHub Release 下载 alang_dsl-0.20.0.tar.gz 后：
pip install alang_dsl-0.20.0.tar.gz

# 方式三：从本仓库自己构建当前版本（0.20.0 就是这样产出的）
python -m build --wheel --outdir dist . && pip install dist/alang_dsl-0.20.0-py3-none-any.whl

# 注：v0.20.0 的 GitHub Release 附 wheel + sdist

# 一条命令跑完全流程（离线可跑，出 Markdown + JSON 报告）
alang pipeline --agent mock --qps 20 --duration 2 --out reports/pipeline

# 跑一个套件（不需要外置评测中心）
alang eval --suite agent_baseline --agent mock --repeat 2

# 元评测：从套件自动生成断言强度评估（不用手抄 expect）
alang assertions --suite alang/suites/agent_baseline/suite.json

# 独立门禁：复核一次 run 是否「判了才说通过」（可接 CI）
python tools/suite_gate.py --result runs/<run_id>/result.json \
                           --suite alang/suites/agent_baseline/suite.json
```

> 不需要 pip 也能跑：下载源码包解压后直接 `python -m alang serve`（纯标准库，无第三方依赖）。

### 一行装好 + 双击启动（面向非命令行用户）

```bash
# macOS / Linux / WSL / Git Bash
bash scripts/install.sh            # 装完并校验；加 --studio 装完直接启动
```

```bat
:: Windows：双击 install.cmd，或命令行执行
scripts\install.cmd                :: 装完并校验；加 /studio 装完直接启动
```

装好之后有三种启动方式，任选其一：

| 方式 | 命令 | 适用 |
|---|---|---|
| 应用入口 | `alang-studio` | 装完即用，端口被占会自动顺延并提示 |
| 模块入口 | `python -m alang serve` | 不想依赖 PATH 时最稳 |
| 双击启动 | Windows 双击 `A-Lang-Studio.cmd`；macOS 双击 `A-Lang-Studio.command` | 完全不用碰命令行 |

> `install.cmd` 的提示语是英文——不是偷懒：cmd.exe 按系统 OEM 代码页解析批处理文件，
> 批处理里写 UTF-8 中文会破坏命令解析（实测会报「不是内部或外部命令」）。中文说明放在
> README 与 `install.sh` 里，功能两者完全一致。

```python
import alang
```

> Development install (editable): `pip install -e .`

**No-code workbench (A-Lang Studio):**

```bash
python -m alang serve        # starts the local workbench, opens your browser
```

Then configure your model API, pick a paradigm (press / compare / chunking / knowledge-base /
retrieval-speedup), click run, and read the report — no Python required.

```python
from alang import *

# 1. Register / load an agent (mock | callable | dict | mcp:// | mcp+stdio:// | eval-center adapter)
agent = load("mock")
print(agent("Plan a 3-day trip to Ningxia"))      # print is still print

# 2. Declaratively author cases
with suite("travel_qa") as s:
    s.case("Where to stay in Yinchuan?", decision="ANSWER")
    s.case("Budget for 2 people", decision="ANSWER")
s.run(agent).report()

# 3. One-line high-concurrency stress test + 30% fault injection
press(agent, questions, qps=500, duration=60, fault_rate=0.3).report()

# 4. Trace → diagnose (local heuristics or a remote judge API)
diagnose(tracer.export())

# 5. Framework comparison — pass-rate / latency / token cost, one call
compare(agent_a, agent_b, questions=[("Where to stay?", {"decision": "ANSWER"})]).report()

# 6. Chunking + knowledge-base evaluation
eval_chunking(doc, [("首府", "银川是首府")], chunkers=["sentence", "fixed"])
eval_knowledge_base([doc], ontology=["银川", "贺兰山"], domain="文旅").to_markdown()

# 7. Natural language → the same DSL (DeepSeek-V4-Pro by default, local fallback)
#    register(name, spec) makes any framework name addressable: spec can be "mock", "http://host:port",
#    or an adapter .py / callable; bare framework names are NOT built-in backends.
register("LangGraph", "mock")
register("LlamaIndex", "mock")
run("帮我比较 LangGraph 和 LlamaIndex", questions=[("预算", {"decision": "ANSWER"})])

# 8. Simulate a production deployment
with virtual_env(agent, "prod-like") as env:
    env.serve()
    env.qr()
```

> To attach your private eval-center backends / suites, point `ALANG_EVALCENTER` at its root —
> then `load("cement_sales")`, `eval_suite(agent, "safety_guard")`, `list_suites()`, `list_agents()` light up.

---

## 🧰 API surface

| Area | Exports |
|---|---|
| Agent | `Agent`, `Answer`, `MockAgent`, `load`, `mock_agent`, `wrap`, `api_agent` |
| Stress | `press`, `PressReport` |
| Compare | `compare`, `CompareReport` |
| Tool calling | `eval_toolcalls`, `ToolReport`, `ToolCall`, `MockTool`, `Toolbox`, `tool_calls_of` |
| RAG / chunking | `chunk`, `retrieve`, `eval_chunking`, `Chunk`, `STRATEGIES`, 6 chunker classes |
| Embedding | `make_embedding`, `bag_of_ngrams` |
| Knowledge base | `eval_knowledge_base`, `KBReport`, `extract_triples` |
| Knowledge graph | `eval_graph`, `GraphReport`, `canonical_entity`, `extract_negations` |
| Multi-agent / mesh | `node`, `AgentNode`, `router`, `Router`, `mesh`, `Mesh`, `eval_routing`, `RoutingReport`, `eval_consistency`, `ConsistencyReport`, `eval_mesh`, `MeshReport` |
| Read/write split | `split_press`, `RwReport`, `PathStats`, `BacklogStats` |
| Checkpoint | `checkpointed_press`, `Checkpoint` |
| Natural language | `parse_intent`, `NLIntent`, `run`, `register`, `unregister`, `clear_registry` |
| Intent model | `INTENT_ACTIONS`, `build_intent_prompt`, `parse_intent_label`, `local_intent` |
| Model cards | `model_card`, `ModelCard` |
| Token cost | `estimate_cost`, `PRICING`, `Answer.usage` |
| Tracing | `tracer`, `TraceRecorder`, `Span` |
| Deploy | `virtual_env`, `DeployEnv` |
| Diagnosis | `diagnose`, `Diagnosis`, `TAXONOMY` |
| Fault injection | `inject_faults`, `FaultInjector`, `FAULT_TYPES` |
| Judge config | `configure_diagnose`, `resolve_diagnose`, `persist_from_env` |
| MCP | `mcp_agent` |
| Suites | `suite`, `SuiteBuilder`, `CaseBuilder`, `suite_from_json`, `verify_roundtrip` |
| Eval center | `eval_suite`, `list_suites`, `list_agents` |
| Algorithms | `reduce_dims`, `random_projection`, `pca_reduce`, `fit_reducer`, `kmeans`, `build_index`, `FlatIndex`, `IVFIndex`, `PQIndex`, `benchmark_search`, `describe_algorithm`, `list_algorithms` |
| Retrieval algos | `BM25Index`, `rrf_fuse`, `tokenize`, `UCB1Selector`, `compare_retrieval`, `RetrievalBenchmark` |
| Native eval engine | `Suite`, `Case`, `CheckSpec`, `load_suite`, `save_suite`, `run_suite`, `judge`, `render_run_md` |
| Run reports | `eval_html`, `junit_xml`, `junit_leaderboard`, `junit_pipeline`, `metrics.pass_rate_ci` |
| Regression gate | `diff_runs`, `DiffReport`, `load_result` |
| Full-chain pipeline | `run_pipeline`, `PipelineReport`, `stage_brain` / `stage_hands` / `stage_knowledge` / `stage_harness` / `stage_healing`, `rsi_search`, `retrieval_utility` |
| ALP conformance | `conformance`, `conformance_markdown` |
| Assertion strength | `classify_assertions`, `Coverage`, `ASSERTION_PRESETS`, `assertion_preset`, `TIER_CAP` |
| Fast retrieval | `fast_retriever` |
| Workbench | `python -m alang serve` (or `from alang.server import serve`) |

CLI: `python -m alang configure --from-env` · `diagnose-config` · `list suites|agents` · `serve`
· `eval [--junit|--diff]` · `diff` · `pipeline [--junit]` · `leaderboard [--junit]` ·
`alp serve|verify|spec` · `a2p spec|schema|validate|demo` · `horizon --input ... [--gate]` ·
`algos [--bench]` · `evalcard` · `assertions` · `quality`

---

## 🗺️ Roadmap

- [x] **v0.7** — Fault injection, independent repository, MCP SSE streaming, round-trip verification
- [x] **v0.8** — Framework comparison (`compare()`) + token-level cost metrics (`Answer.usage` → TTFT / cost)
- [x] **v0.9** — Chunking strategy eval (6 chunkers + retrieval-quality scoring), knowledge-base eval
  (ontology / index recall / knowledge graph / vertical domain), natural-language driving
  (`parse_intent` / `run`; local intent + remote deep reasoning)
- [x] **v0.10** — Tool-calling evaluation (`eval_toolcalls` + tool assertions), semantic chunking with
  real embeddings (`make_embedding` ngrams/api), knowledge-graph eval (`eval_graph`), model cards
  (`model_card` / `ModelCard`)
- [x] **v0.11** — Multi-agent / mesh-topology eval (`swarm.py`: `node` / `router` / `mesh` +
  `eval_routing` / `eval_consistency` / `eval_mesh`); N MCP servers → one mesh
- [x] **v0.12** — Read/write split testing (`split_press`: read/write QPS, ratio, write backlog)
  + checkpoint & resume (`checkpointed_press`: incremental atomic persistence)
- [x] **v0.13** — `compare(mode="press")` concurrent comparison (throughput / latency / error-rate
  ranking under target-QPS pressure)
- [x] **v0.14** — Algorithm library (RP/PCA dim reduction, k-means clustering, IVF/PQ retrieval
  acceleration with plain-language descriptions), `fast_retriever()` + `benchmark_search()`,
  `api_agent()` model driver, and the A-Lang Studio local workbench (`python -m alang serve`)
- [x] **v0.15** — fine-tuned intent model `alang-intent-0.6b-v1` (Qwen3-0.6B + LoRA on A-Lang's
  own 7-action intent set), wired into `parse_intent()` as a local tier with 3-level fallback;
  data builder / training script / model card / honest base-vs-tuned eval included.
  (Judge & embedding fine-tuned models still on roadmap)
- [x] **v0.16** — self-owned eval protocol (`alp_serve` / `load_agent`), evaluation center
  (`Dataset` / `label_intents` / `evaluate_intent` / `trust_report` / `verify_code` /
  `latency_stats`), and DeepSeek-V4-Pro as the default cloud model (peak/off-peak pricing,
  local-deployment support).
- [x] **v0.16.1** — third-party onboarding: `docs/ALP_QUICKSTART.md` (5-minute guide, field tables,
  curl self-test, six real pitfalls) + two runnable demos (zero-dep and `alp_serve`),
  `alp_serve(quiet=True)` by default (no access-log noise), smoke_v19 locks the guide's claims.
- [x] **v0.17** — HTML report export (`report_html` / `write_html`, five report types), and the
  multi-agent leaderboard (`Leaderboard`, identical question set + identical rate limit, published
  scoring formula, `.md` / `.json` / `.html` export, `alang leaderboard` CLI).
- [x] **v0.17.1** — stability patch: cloud-first DeepSeek with circuit-breaker fallback, graceful
  degradation when the optional eval-center is absent, `warmup` for clean latency metrics, input
  guards, and the `alang run` NL CLI. 18/21 smoke suites green (3 need the optional external `core`).
- [x] **v0.17.2** — DeepSeek-V4-Pro restored as the default cloud backend (`cloud_preferred`,
  `ALANG_LOCAL_ONLY` escape hatch); local-only runs stay millisecond-fast and offline-safe.
- [x] **v0.18** — Native eval engine (no external `core` needed) · full-chain `pipeline`
  (brain → hands → knowledge → harness → healing → RSI) · ALP v1 spec frozen + 12-point
  conformance · 23-algorithm catalog with stage tags & retrieval benchmark · `alang quality`
  AST self-audit · `ALANG_HOME` config isolation
- [x] **v0.18.1** — assertion-strength tiers with score caps (weak assertions can no longer
  crown a hallucination) · `alang assertions` · `--preset` · `load(url)` routing ·
  MCP `202` empty-body notifications · MCP tool args inferred from `inputSchema`
- [x] **v0.18.2** — the zoo (`alang-agent-zoo/`, 20 agents over real ALP HTTP) as a regression bed ·
  `citation_contains` actually implemented · asserted board + 0 passes ⇒ 0 points
- [x] **v0.18.3** — counted vs verifiable evidence split (`citations_gte` / `tool_count` cap at 88);
  weak assertions can no longer buy a quality claim
- [x] **v0.18.4** — `alang quality` 67.40(D) → 95.40(A+) by paying down technical debt, not by
  suppressing rules
- [x] **v0.19.0** — calibration (per-answer `confidence`, ECE-based `trust`), zoo grown to 24 agents,
  AER eval cards (`alang evalcard`)
- [x] **v0.19.1** — "judged before claiming pass": unknown assertions rejected at load, cases with no
  checks fail, duplicate ids rejected, assertion value types validated
- [x] **v0.19.2** — tool reliability: bounded trace spans, recursive-slice offset fixed, sdist builds,
  error taxonomy (`error_kind`), `press(qps=None)`
- [x] **v0.19.3** — crash-safe checkpoint (`_FileLock`, atomic `update()`), ALP status codes
  (400/413/502) with `max_body_bytes`
- [x] **v0.19.4** — `alang --version`, `py.typed`
- [x] **v0.19.5** — `eval_html()` run report, auto-written `report.html`, case `input` in the table
- [x] **v0.19.6** — Wilson 95% interval, run fingerprint, `junit_xml` + `eval --junit`, and the
  "no thresholds + failures ⇒ exit 1" fix
- [x] **v0.19.7** — `diff` regression gate (exit 4/5), deep-copied `to_dict()` (no more alias mutation)
- [x] **v0.19.8** — `junit_leaderboard()` / `junit_pipeline()`; `leaderboard --junit`,
  `pipeline --junit`; one shared JUnit document builder
- [x] **v0.19.9** — CLI error discipline: unreadable input / bad `--expect` / unwritable export print
  one line and exit 2 instead of dumping tracebacks
- [ ] **v1.0** — cloud workbench (multi-tenant stress testing) + enterprise/personal tiers

---

## 🛡️ License & architecture

- **License:** [MIT](LICENSE) — deliberately avoiding the AGPL-3.0 copyleft contamination carried by Nexa.
- **Architecture:** Internal DSL. We lean on Python decorators + context managers, so native `print`/`for`/control flow just work.

---

## 📁 Layout

```
alang/      the language itself (pure stdlib) — includes algos.py (algorithm library),
            server.py + webui.py (A-Lang Studio workbench), intent_model.py (local intent model)
scripts/    build_intent_dataset.py (7-action data builder) · emit_intent_modelcard.py ·
            finalize_intent.sh (train-complete eval pipeline)
data/intent/   alang_intent_{train,dev,test}__v1.jsonl (rule-built, template-isolated)
examples/   hello · real_adapter · mcp_echo_server · alp_third_party (zero-dep ALP service) ·
            alp_quickstart (alp_serve → load_agent → press/compare) · leaderboard_demo (HTML 榜单)
tests/      30 smoke suites (v02–v31) + acceptance.py. Most pass out of the box;
            v04–v06 need the optional external eval center via ALANG_EVALCENTER.
            Tests run deterministic & offline via ALANG_LOCAL_ONLY=1.
docs/       A_LANG.md (design) · A_LANG_COMPETITIVE.md (competitive survey) · A_LANG_VISION.md ·
            ALP_QUICKSTART.md (5-minute third-party onboarding) ·
            INTENT_MODEL_CARD.md (intent model card, generated from real eval) ·
            API_FREEZE_v1.md + api_freeze_v1.json (what is frozen, enforced by tests/smoke_v32.py) ·
            FIRST_USER.md (30-minute path for your first real user) ·
            RELEASE_NOTES_v0.19.{0..9}.md (per-version notes)
CHANGELOG.md  per-version changes 0.18.4 → current, plus the exit-code contract
```

---

## 🇨🇳 一句话简介

A-Lang 是一门寄生在 Python 上的内嵌 DSL：把智能体当成一个「值」`load()` 进来，
就能 `print` / `for` / `press` / `eval` —— 注册、数据集绑定、金标评测、并发压测、故障注入、判官诊断，一行一个动作。
核心零依赖、纯标准库，MIT 开源。


