# alang-dsl 0.19.10 — 从「打分」到「可执行的优化建议」

发布时间：2026-12-19 · GitHub Release：`v0.19.10`（附 `alang_dsl-0.19.10-py3-none-any.whl` 与 sdist） · 接口自 0.19.9 冻结，本版只做增量，不删既有导出。

> 安装：`pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl`
> （PyPI 同步后：`pip install alang-dsl==0.19.10`）。

这一版在 0.19.9 的评测引擎之上，把「评测只是手段，建议才是交付物」落成六个可直接调用的模块：
断言阶梯、知识库调参、架构/产品评审、真实项目踩坑库、可观测性体检，以及更硬的测试与质量门禁。

## 新增能力

### 1. 断言阶梯 `verify` + 跨厂商横评 `tools/xvendor.py`

- `alang verify` 打印 L0–L5 断言阶梯审计表（含逐题 PI 的 MS / Det / RV），零网络、约 5 秒；`level_of(expect)` 把断言映射到阶梯位置；`pass_only_score(p)` 对齐论文 Table 5 的纯通过率口径。
- `alang pipeline --require-level L0..L5` 作为 CI 门禁：默认压测断言只有 `no_error`（L1），分数高不等于答得对，达不到目标级别直接退出码 1；`--cap-score` 按断言强度封顶（weak 72 / medium 88 / none 55）。
- `alang leaderboard --pass-only` 同批结果双口径对比；`tools/xvendor.py` 支持 8 模型离线复算（τ=0.643，p=0.031）与在线多模型对比，逐模型断点落盘。

### 2. 知识库调参 `alang tune`（`alang/tune.py`）

- `sweep_chunking()`：切片策略（fixed / recursive / sentence / parent_child / ontology）× 块大小 × 重叠，输出块数、句尾完整性、recall@k、precision、MRR、平均上下文成本与耗时。
- `sweep_vector_dims()`：向量维度扫描，输出召回、MRR、延迟、float32 内存估算；`recommend_chunking()` / `recommend_dim()` 在容差内选最省配置。
- `advise()` 给出 P0/P1/P2 建议：低召回、低维持平、overlap 零增益、fixed 句尾差、召回饱和等各有对应动作与预期收益。
- CLI：`alang tune [--docs F] [--queries F] [--strategies ...] [--sizes ...] [--dims ...] [--k N] [--md F] [--json F]`；自然语言「帮我做知识库调优并给出优化建议」同样可触发。

### 3. 架构与产品评审 `alang review`（`alang/architect.py`）

- 内置 **13 个业务领域 × 9 种架构模式 × 9 个评测维度**；输入任务画像（工具数、知识库、记忆、时延预算、人工闸门、症状等）后给出判定：**匹配 / 过度设计 / 架构偏轻 / 可选更优**。
- 输出迁移路径、P0/P1/P2 分层建议（技术 / 业务 / 产品 / 评测四层）、产品就绪度扣分项与下一步评测命令清单。
- 例：财报核验 4 专家多智能体若只是确定性规则复算，会建议收回单入口工作流，并说明 2–5 倍调用开销与 50%–80% 调用节省路径。
- CLI：`alang review --preset ... | --profile f.json | --domain ... --pattern ...`，`--list domains|patterns|axes` 浏览知识库。

### 4. 真实项目踩坑库 `alang lessons`（`alang/lessons.py`）

- 11 条真实踩坑案例：多智能体职责漂移、确定性规则过载、无来源数字、意图标签空间错配、多智能体超时、人工闸门、渐进披露、文档口径漂移、自评口径夸大、先单入口后专家团、评测集与诚实拒答。
- 5 层规则/模型/工具分工表（safety → computation → judgment → verification → presentation）；`review` 自动按症状词、领域、架构匹配相关踩坑并生成 P1 聚合建议；`--list lessons|layers` 可浏览。

### 5. 可观测性体检 `alang observe`（`alang/observe.py`）

- 读取 `alang.trace` JSONL（兼容 OTel 风格字段、JSON 数组、内存列表与 `Span` 对象），输出：
  - **慢在哪**：span P50/P90/P95/P99、trace 端到端延迟与吞吐、最慢 span、自身耗时归因、每条 trace 关键路径；
  - **错在哪**：按 span 名 + 错误签名归一的失败聚类、根因候选、父子关系判定的重复调用/递归循环告警（带 `reason`，并列根 span 不误报）；
  - **钱花在哪**：token/成本按模型与环节归因，缺数据时明说；
  - **成熟度**：7 维评分（关联/完整/错误可见/延迟/成本/失败归因/容量披露）+ healthy/degraded/failing/empty 判定 + SLO 检查（`--slo-p95-ms` / `--slo-error-rate`）；
  - 输出 P0/P1/P2 可执行建议；`alang observe --demo` 可离线看完整示例。
- `TraceRecorder.bind(trace_id, parent_id)` 支持跨线程继承 trace 上下文；`alang press` 的线程池 worker 把每次 `agent.ask` 挂到 `press` 根 span 下并共享 trace_id，批处理层级与关键路径可被 `observe` 看到。

## 修复与加固

- 修复 `parse_intent` 启发式兜底丢失原始话语（`it.raw` 始终含 `text`），使 review 症状匹配与 observe 路径提取可用。
- `alang review` / `alang observe` 对画像读取失败、JSON 损坏、未知架构、缺少输入、写盘失败统一友好报错并退出 2，不再甩 traceback。
- 逐题断言 `press(expect_by_question=...)` / `Leaderboard(expect_by_question=...)` 支持全局打底、逐题覆盖；`citation_supports` 加固 `min_span` 与最长公共子串算法。
- 修复 `observe` 亚毫秒耗时与短窗口显示成 `0.0` 的问题；新增 `_fmt_ms` 与 `%.3f` 窗口格式。
- 社区审计 F1–F3 收口：`OntologyChunker.ontology_terms` 默认值、stock 安装裸框架名注册提示、`alp spec` 缺失时退出码 1。
- 代码质量：57 个文件 / 21555 行 / 94.35（A），error=0、warning=0；新增 `tests/smoke_v38.py` ~ `smoke_v41.py`，全量 smoke v02–v41、pytest、suite gate 自检通过。

## 升级方式

```bash
# PyPI 目前为 0.19.9；0.19.10 请从 GitHub Release 安装
pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl
alang observe --demo
alang review --preset fin_multiagent --md review.md
alang tune --k 3 --md tune.md --json tune.json
```