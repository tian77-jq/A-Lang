# 变更记录（CHANGELOG）

本文件按版本倒序记录 `alang-dsl` 的对外变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循语义化版本。

> **状态说明（2026-12-06）**：**0.19.9 已发布到 PyPI**（`pip install alang-dsl==0.19.9`），
> git tag `v0.19.9` 与 GitHub Release 同步创建；0.19.0 ~ 0.19.8 只在本仓库内部迭代，未单独发包。
> 0.19.9 是**接口冻结版**，此后不再加版本号，改动只做就地修复（见 `docs/API_FREEZE_v1.md`）。
> 每版完整发布说明见 `docs/RELEASE_NOTES_v0.19.0.md` ~ `v0.19.9.md`，本文件给出摘要与跨版本主线。

退出码约定（0.19.7 起固定，CI 依赖它们区分"谁的问题"）：

| 命令 | 退出码 | 含义 |
|---|---|---|
| `eval` | 0 / 1 | 达标 / 未达标（无门槛时：有用例失败即 1） |
| `eval` | 2 / 3 | 测量降级 / 测量无效（连不上、格式不对，不是被测对象不及格） |
| `diff`、`eval --diff` | 0 / 4 / 5 | 无回归 / 两份结果不可比 / 有回归 |
| `diff`、`leaderboard`、`pipeline` | 2 | 输入不可读或导出路径不可写（参数问题，不是被测对象的问题） |
| `pipeline` | 0 / 1 | 总分 ≥ 0.6 / < 0.6 |

---

## 0.19.10 — 未发布（主干）

**主题：把口径的洞补上，并证明补得对。** 三条都是「上一份报告自己写下的未解项」。

### 新增

- `press(expect_by_question=...)` 与 `Leaderboard(expect_by_question=...)`：**逐题断言**。
  语义是「全局打底、逐题覆盖同名键」——逐题通常只补一条 `contains`，不该因此丢掉全局的
  `decision`/`citation_supports`。题干对不上题集时直接 `ValueError`，不静默跳过。
- `citation_supports`（0.19.10 上一轮已加）加固：`min_span` 必须在 `(0, 1]`，0 等于关掉断言；
  最长公共子串改成「走短串 + 够长就停」，判定只需要「够不够阈值」，不需要精确最大值。
- `alang-agent-zoo/bench/sim_compare.py`：bigram / LCS / difflib 三种相似度在真实答案上的对照，
  输出分离带与阈值扫描（`reports/zoo/sim-compare.md`）。
- `alang-agent-zoo/finetune_check.py`：微调回归门禁，逐套口径对比两个版本，掉超过容差即退出码 1。
- 套件 `per_question`：12 道题各带一条 `contains`，真值取自仓库与公开事实（`0.19.9`、`MIT`、
  `零平方惩罚`、`72`、`55`、`pipeline`、`manifest`、`银川`、`2025` …），不取知识库。

### 修复

- `PressReport.pass_rate` 的分母从「总请求数」改成「真正判过的题数」：
  以前逐题断言只覆盖一部分题时，没判的题会被算成不通过，分数凭空变低。
- `Leaderboard.add(agent, name="x")` 的标签以前被静默忽略（固定取 `agent.name`），
  微调对比时两行同名分不清；现在显式 `name` 优先。
- `contains` / `not_contains` / `equals` 失败时 `detail` 是空串，报告里只剩一个「❌」看不出原因；
  现在带上实际正文（截断 60 字）。
- 引用类断言的 `actual` 以前填的是工具名列表，现在是引用 id 列表。
- `tests/smoke_v32.py` 的签名比对从「字符串全等」改成「调用兼容性」：
  老参数一个不少、种类与默认值不变，只允许新增**仅关键字且带默认值**的参数，
  并把它作为「兼容扩展」打印出来，不再让一次兼容增量报成「冻结被破坏」。

### 实测

- 30 体 × 10 套口径：`per_question` 上过期数字 8% → 0%，引用张冠李戴 100%（旧口径）→ 0%，
  关键词堆砌 0%，复读加引用 33% → 0%；**诚实组 92%**——唯一失败的是版本题，
  它答知识库里的 `0.18.1`，真值是 `0.19.9`：语料错，不是模型错。
- 微调门禁两组：`tool_trace → tool_wrong_arg` 只有 `tool_args` 一列 100% → 0%（平均只掉 10 点）；
  `rule_cs → near_miss_cite` 四列归零。

---

## 0.19.9 — 2026-12-06

**主题：命令行出错时说人话。** 只动 CLI 的输入输出路径，判分链路一行没改。

### 修复

- `alang leaderboard --questions 不存在的文件` 不再抛 `FileNotFoundError` 整段堆栈：
  改为一行提示（`读不了题集文件 xxx：[Errno 2] ...`）+ 退出码 2。原来退出码是 1，
  与"被测对象未达标"撞车，CI 里分不清是脚本写错还是模型不行。
- `--expect "{oops"` 不再抛 `json.decoder.JSONDecodeError`，改为
  `--expect 不是合法 JSON：...` + 退出码 2。
- `--junit` 指向不可写路径（盘符不存在、目录只读）不再抛 `WinError 3` / `PermissionError`，
  改为 `JUnit XML 写入失败 <路径>：<原因>`；榜单本身照常打印。
- `eval --junit` 写失败**不篡改评测退出码**（0/1/2/3 已有明确含义），只提示
  "评测结果本身有效，只是这份 JUnit 没落盘"。
- **`citation_exists` 不认 ALP 规范里的 `doc` 字段**（写文档示例时撞出来）：规范写的是
  `{"doc": "kb#13", "span": "1-2"}`，而 `_citation_ids()` 只认 `id` / `doc_id` / `eid` /
  `evidence_id`，于是照规范实现的引用被判"没有 id、无法核验"而失败，同一份数据
  `citation_contains` 却通过——两条同属"可核验证据"的断言对同一输入给出相反结论。
  已把 `doc` / `docid` 补进 id 键列表，并加回归 `tests/smoke_v33.py`（8 项）。

### 内部

- 新增 `__main__._read_questions(path)`：`run` 与 `leaderboard` 共用的读题集入口，
  读不到或读成空表返回 `None`（原来两处各写一遍 `Path.read_text`，两处都会崩）。
- 新增 `__main__._write_export(path, text, label)`：三处 JUnit 落盘（`leaderboard` /
  `eval` / `pipeline`）合并，`mkdir -p` + 写入 + 失败提示收口。
- 清掉 `_cmd_leaderboard` 里失效的 `from pathlib import Path`。

### 验证

- `verify_0199.py` 24/24；旧回归 `verify_0198.py` 15/15、`verify_0197.py` 25/25、
  `verify_0196.py` 30/30、`patch_verify.py` 14/14。
- 新增门禁：`tests/smoke_v32.py`（接口冻结，14 项）、`tests/smoke_v33.py`（引用核验，8 项）。
- 按 `docs/FIRST_USER.md` 原样走一遍（起 ALP 服务 → 8 条用例 → eval）：修复后 8/8 通过，
  区间 67.6%–100%，`report.html` / `junit.xml` 均落盘。
- 24 体动物园 8 套口径全量重跑：档位、封顶、`quality_claimed` 与 0.19.8 完全一致，
  榜首分差 ≤ 0.3（延迟归一化噪声），证明本轮改动未触及判分。

---

## 0.19.8 — 2026-12-06

**主题：JUnit 出口铺到"多后端跑分"和"全流程"。**

### 新增

- `report.junit_leaderboard(rep)`：一位参赛者一个 `testcase`。调用出错记 `<error>`，
  断言未过记 `<failure>`，通过则空标签；分数写进 `properties`（`score.<name>`），
  不参与判定。这样 CI 里"红"的两种原因能分开：编造答案（failure）和压根没答上来（error）。
- `report.junit_pipeline(rep)`：一个阶段一个 `testcase`，阶段失败写 `<failure>`。
- CLI：`alang leaderboard --junit PATH`、`alang pipeline --junit PATH`。

### 内部

- `report._junit_doc()` / `_prop()` 抽出，`junit_xml` / `junit_leaderboard` / `junit_pipeline`
  三个出口共用同一份文档骨架与计数逻辑（`tests/failures/errors/skipped/time` 只算一次）。

### 验证

- `verify_0198.py` 15/15；真实后端验证：3 个 ALP 服务跑 `qa_cited`，产出
  `tests=3 failures=1 errors=1`（编造型 failure、必崩 error、检索增强 pass）。

---

## 0.19.7 — 2026-12-06

**主题：回归门禁——两次运行之间"到底退没退"要能自动判。**

### 新增

- `alang/diff.py`：`diff_runs(base, cand)`、`DiffReport`、`load_result(path)`。
- CLI：`alang diff A B`，以及 `alang eval --suite ... --diff BASE`（跑完顺手比基线）。
- 退出码：`4` 两份结果不可比（套件指纹不同）、`5` 有回归、`0` 无回归。
- 报告同时给两句话：通过率区间是否重叠、逐用例哪些"基线过→候选不过"。

### 修复

- `RunResult.to_dict()` / `Case.to_dict()` 返回内部引用，改返回值会改坏内存里的结果对象。
  改为深拷贝（这个缺陷是"自己和自己比"跑出假回归时才暴露的）。

### 验证

- `verify_0197.py` 25/25；示例 `demo_diff_0197/`：同套件两次真实运行，
  产出"回归 2 条 + 区间重叠"。

---

## 0.19.6 — 2026-12-06

**主题：给"通过率"加上区间，给"两次运行能不能比"加上指纹，给 CI 加 JUnit。**

### 新增

- `metrics.pass_rate_ci`：Wilson 95% 置信区间（`low` / `high` / `stderr` / `n` / `passed`，
  方法名 `wilson`）。小样本下 5/5 与 50/50 不再看起来一样硬。
- `RunMeta` 新增 `suite_fingerprint` / `python` / `platform` / `alang_version`：
  换套件、换 Python、换平台之后的分数不再被当成同一件事比较。
- `report.junit_xml()`，`run_suite` 落盘时自动写 `junit.xml`；CLI `alang eval --junit PATH`。
- `report.eval_html()` 与 Markdown 报告展示区间与指纹。

### 修复

- **未设 `thresholds` 时，5/5 全失败仍返回退出码 0、报告写"达标"**。
  `meets_thresholds()` 改为"无门槛但有用例失败即未达标"，退出码 1。

### 验证

- `verify_0196.py` 30/30；`_exit0196.py` 覆盖三种门禁场景的退出码。

---

## 0.19.5 — 2026-12-06

**主题：套件评测有 HTML 报告了。**

### 新增

- `report.eval_html()`：指标卡（通过率及区间、P50/P95、错误率）+ 运行信息 +
  通过率条 + 逐用例表（含输入与失败断言）。
- `run_suite` 落盘时自动写 `report.html`；`eval_html` 进 `alang.__init__` 导出。
- 用例行补 `input` 字段，HTML 报告里能看到"是哪个问题没过"。

### 说明

- `report.md` 面向终端与 diff，`report.html` 面向人看；两者数据同源。

---

## 0.19.4 — 2026-12-06

### 新增

- `alang --version` / `alang -V`。
- `py.typed` 随包发布（PEP 561），下游 `mypy` 能读到类型。

### 更正

- 撤回上一轮"`press_html` 不渲染题干"的结论：它一直渲染，是探针没设 `expect`，
  属于测试方误判。

---

## 0.19.3 — 2026-12-06

**主题：跨进程安全 + 协议状态码与语义对齐。**

### 新增

- `checkpoint`：`_FileLock`（OS 级字节锁）、`load()` 带重试、`Checkpoint.update()`
  原子读改写。跨进程并发 90/90 不丢更新（原来会 `PermissionError` 或丢写）。
- `protocol`：`_STATUS_BY_KIND`（`bad_request`→400、`payload_too_large`→413、
  `backend_error`→502）、`max_body_bytes=8MB`、空串 `question` 判缺失；
  客户端 `load_agent` 读回结构化错误体。
- `Answer.error_kind` 暴露给评测与报告层。

### 验证

- `patch_verify.py` 14/14。

---

## 0.19.2 — 2026-12-06（发布说明：`docs/RELEASE_NOTES_v0.19.2.md`）

**主题：工具自身的可靠性。** 外部验收 9 条中 7 条成立、2 条更正，另修掉一个更根本的切片偏移缺陷。

### 新增（向后兼容）

- `TraceRecorder(max_spans=10000)`、`stats()`、`reset_trace(clear=False)`：`_spans` 不再无上限增长。
- `metrics.measurement = {verdict, valid, reason, infra_errors, infra_error_rate, exit_code}`。
- ALP 响应可选 `error_kind`；`rag.locate()`、`rag.coverage()`。
- `mock_agent(handler)` 在构造期校验签名（原来到运行期才暴露，且被吞成 ERROR）。

### 修复

- recursive 切片丢字：6 种策略 × 3 种长度全部对齐。
- sdist 构建失败 → 可构建、可安装。
- 错误不分类 → 按 `bad_request` / `missing_field` / `backend_error` 分类。
- `press(qps=None)` 抛 `TypeError` → 接受 `None` 表示不限速。

---

## 0.19.1 — 2026-12-06（发布说明：`docs/RELEASE_NOTES_v0.19.1.md`）

**主题：判了才说通过。** 不是功能版本，是对执行层"把没判伪装成通过"的修复。

### 修复（七条，摘要）

- 引擎不认识的断言被静默丢弃（声明 40 条、实判 32 条仍报 100%）→ 加载期抛
  `SuiteConfigError` 并给拼写候选。
- 一条断言都没有的用例 `all([])` 为 True 判 PASS → 记 `<no_checks>` 判失败，
  并计数 `metrics.cases_without_checks`。
- 用例 id 重复照跑 → 加载期拒绝。
- 断言值类型错（如 `citations_gte="三条"`）静默进入执行 → 加载期按类别校验类型。
- 其余三条见发布说明。

---

## 0.19.0 — 2026-12-06（发布说明：`docs/RELEASE_NOTES_v0.19.0.md`）

**主题：评测指标集大成。**

### 新增（摘要）

- 校准指标：`Answer.confidence` 可选字段、逐题采集、`LeaderRow.trust` 复用
  `bench.trust_report()` 的 ECE（自报置信度 vs 实际通过率）；仅在每题都自报时输出，
  旧榜 JSON 键集合不变。
- 动物园从 20 体扩到 **24 体**（新增校准家族与工具家族行为体），8 套口径不变。
- AER 评测单（`alang evalcard`）与协议层在这一版定型。

---

## 0.18.4 — PyPI 上的当前发布版

**主题：还技术债。** 无新功能，`alang quality` 自评从 67.40(D) 提到 95.40(A+)：
最长函数、单函数分支数、超长行、重复渲染逻辑逐项拆掉，不靠豁免。
后续 0.19.x 的"质量 94.90 A / error=0 warning=0"以它为基线。

---

## 已知问题与待办（0.19.9 时点）

- **未上传 PyPI、未打 tag**：本地 0.19.9 与 PyPI 0.18.4 之间差 9 个版本。
- **无门槛语义**是否给 `--soft`（让探索期返回 0），待定。
- **内容断言偏宽**：`contains` 只查关键词，被截断的半句话同样通过
  （动物园 `qa_content` 里"小模型截断"通过率 100%）。可考虑 `answer_min_len` /
  结尾完整性一类的断言。
- **动物园报告不能喂 `alang diff`**：`reports/zoo/*.json` 是 `protocol/questions/rows`，
  而 `diff` 要 `meta/metrics/cases`，需在 zoo 侧加导出或给 diff 加适配入口。
- **`smoke_v15.py` 在连续跑多个套件后偶发 socket `recv` 超时**（累计复现 3 次，
  单独连跑 3 次全过）：目前只支持"负载/序列相关"的假设，未定性、未修改。
- 冷启动 `import alang` 约 344–411 ms（只影响 CLI 首次调用）。
