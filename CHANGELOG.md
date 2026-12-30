# 变更记录（CHANGELOG）

本文件按版本倒序记录 `alang-dsl` 的对外变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循语义化版本。

> **状态说明（2026-12-27）**：**0.20.0 已发布到 PyPI 与 GitHub Release `v0.20.0`**（附 wheel + sdist）。
> 安装：`pip install alang-dsl==0.20.0`；也可从 GitHub Release 下载 wheel：
> `pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.20.0/alang_dsl-0.20.0-py3-none-any.whl`
> 0.19.0 ~ 0.19.8 只在本仓库内部迭代，未单独发包；接口自 0.19.9 起冻结（见 `docs/API_FREEZE_v1.md`），
> 0.20.0 只做增量能力与修复，不删既有导出。本版汇总下方 24 条变更（2026-12-20 ~ 2026-12-27），
> 完整发布说明见 `docs/RELEASE_NOTES_v0.20.0.md`；更早的每版说明见 `docs/RELEASE_NOTES_v0.19.0.md` ~ `v0.19.10.md`。

退出码约定（0.19.7 起固定，CI 依赖它们区分"谁的问题"）：

| 命令 | 退出码 | 含义 |
|---|---|---|
| `eval` | 0 / 1 | 达标 / 未达标（无门槛时：有用例失败即 1） |
| `eval` | 2 / 3 | 测量降级 / 测量无效（连不上、格式不对，不是被测对象不及格） |
| `diff`、`eval --diff` | 0 / 4 / 5 | 无回归 / 两份结果不可比 / 有回归 |
| `diff`、`leaderboard`、`pipeline` | 2 | 输入不可读或导出路径不可写（参数问题，不是被测对象的问题） |
| `pipeline` | 0 / 1 | 总分 ≥ 0.6 / < 0.6 |

---

## 0.20.0 — 2026-12-30 — suite 新增 `symbol_answer` 判分类型：纯符号答案按有序整串判对

- **新增 `symbol_answer` 判分类型**：折叠空白后整串符号相等才算对——顺序（`) }` ≠ `} )`）、个数（`]]` ≠ `]]]`）、符号间空白位置（`) }` ≠ `)}`）都算数；空串/纯空白、含字母数字的答案或期望值、非字符串一律 fail-closed。注册进 `_CHECK_TYPES` 与 `_COMPARATORS`，`judge()` / `run_suite()` 直接可用。
- **上游复盘**：`UKGovernmentBEIS/inspect_ai #7667`（`exact()`/`f1()` 的 `_normalize()` → `_remove_punc()` 把所有标点删光，BBH `dyck_languages` 的纯括号答案 `] ]` 归一化成空串，`max_exact_score` / `max_f1_score` 直接判 0.0，exact 0% / f1 0%）。上游窄补丁加 `_symbol_only_text()` 助手与两个 `elif`，整串按一个有序单位比较；离线套件 67 例 37/67 → 67/67；评论见 https://github.com/UKGovernmentBEIS/inspect_ai/issues/7667#issuecomment-8223541573 。
- **测试与回归**：新增 `tests/smoke_v79.py`（75 项），`smoke_v79` 75/75、`smoke_v78` 49/49、`smoke_v75` 100/100、`smoke_v32` 接口冻结通过；全量 smoke 见 `reports/inspect_classification_symbols_2026-12-30/smoke_all_after.txt`。

---

## 0.20.0 — 2026-12-30 — suite `numeric_answer` 支持印度式数字分组与 ₹

- **`numeric_answer` 分组与货币符号扩展**：`_NUMERIC_AMOUNT_RE` 在既有西式千分位 `1,234,567` 之外接受印度式分组（末三位一组、往左每两位一组：`₹7,75,000` = `775000`、`1,80,077.92` = `180077.92`），货币符号增加 `₹`；畸形分组（`12,34,56`、`123,45,678`、`7,75,00,0`）与未分组残留（`1,00`）仍 fail-closed，`$ £ € ¥`、会计括号、`−`、`\boxed{}` 包裹等既有行为不变。
- **上游复盘**：`UKGovernmentBEIS/inspect_ai #7686`（`math()` 的 `_LATEX_COMMA_NUMBER`/`_NUMBER` 只认西式分组：`7,75,000` 被 Python 读成元组 `(7,75,0)` 判错，而 `₹7,75,000` 的「最后一个数字」被抽成 `75,000` 反而对 `75000` 判对）。窄补丁共享一个 `_GROUPED_DIGITS` 正则，离线套件 33 例 19/33 → 33/33；评论见 https://github.com/UKGovernmentBEIS/inspect_ai/issues/7686#issuecomment-8222757468 。
- **测试与回归**：新增 `tests/smoke_v78.py`（49 项），`smoke_v78` 49/49、`smoke_v75` 100/100、`smoke_v32` 接口冻结通过；全量 smoke 77/78（唯一失败仍是 `tests/smoke_v16.py` 的 torch/transformers vs huggingface-hub 1.4.1 环境问题，与本次改动无关）。

---

## 0.20.0 — 2026-12-30 — suite 新增 `fail_closed_consistency` 判分类型：选择器与权威来源冲突必须 fail-closed

- **`CheckSpec(type="fail_closed_consistency")`**：新增三个可选路径字段 `path`（权威来源，如由消息内容解析出的目标）、`other_path`（显式选择器，调用方传入的标识）、`error_path`（失败信号，如 error/status 字段）。两者冲突（或权威来源缺失）时，失败信号必须为 truthy 才通过；一致、无显式选择器（`other_path` 缺失）为通过；三路径缺一 / 配置不全 fail-closed 判失败；`skip_if_missing=True` 时权威来源缺失记 skipped。`CheckSpec.to_dict()` / `load_suite()`（`scoring.checks`）同步读写 `other_path`、`error_path`，既有类型的序列化不变。
- **fail-closed 语义**：与「warning 后静默选一个」相反——冲突时被测对象只打日志、静默成功、悄悄恢复另一个目标，一律判 `passed=False`。
- **上游复盘**：`google/adk-python #9067`（`Runner.run_async` 显式 `invocation_id` 与 `FunctionResponse.id` 解析出的 invocation 冲突时只 `logger.warning`，随后静默恢复了另一个 invocation；应抛 `ValueError`）。离线套件 `adk_runner_resume_selector_conflict` 8 例：google-adk 2.17.1 原版 6/8，补丁（两处 warning→raise ValueError，含 `run_async` 内联的 non-resumable 分支）后 8/8；评论见 https://github.com/google/adk-python/issues/9067#issuecomment-8221096410 。
- **测试与回归**：新增 `tests/smoke_v77.py`（43 项，覆盖一致 / 冲突有·无错误信号 / 权威来源缺失有·无错误 / `skip_if_missing` / 配置缺路径 / `to_dict` 与 `load_suite` 读写 / `run_suite` 端到端 4 例 / 既有判分类型回归）；`smoke_v77` 43/43、`smoke_v32` 接口冻结通过；全量 smoke 76/77（唯一失败 `tests/smoke_v16.py` 是 torch/transformers 环境依赖的真实本地推理用例，本机 transformers 与 huggingface-hub 版本不匹配导致 ImportError，与本次改动无关）。

---

## 0.20.0 — 2026-12-29 — suite 新增 `numeric_answer` 数值/金额答案判分（符号不丢）

- **`CheckSpec(type="numeric_answer")`**：数值/金额答案按数值相等判定，支持货币符号（`$ £ € ¥`）、千分位逗号、负号在货币符号前后（`-$35` / `$-35` / `-£100` / `£-100` / `-$1,000`）、会计括号 `($35)`、Unicode 负号 `−`（U+2212）以及 `\boxed{}` / `$...$` 包裹；负金额绝不与正金额判等（`-$35` ≠ `$35` / `35`，`-$35` = `-35`）。
- **fail-closed**：空串、纯空白、`None`、布尔、单位/百分号/多段文本、畸形括号（`(35`、`35)`、`((35))`）以及非法期望值一律判失败；会计括号只在没有显式负号时取负，`(-$35)` 不累乘两次负号。
- **上游复盘**：`UKGovernmentBEIS/inspect_ai #7680`（`exact()`/`f1()` 丢掉 `-$35`、`$-35`、`-£100`、`-€20` 的负号，把负金额判成正金额、又把 `-$35` 与 `-35` 判成不等）——标点清理/归一化不能吞掉数值符号；A-Lang 把它沉淀为通用、纯标准库的 `numeric_answer` 判分类型（离线复现 22/40 → 40/40，上游评论见 `https://github.com/UKGovernmentBEIS/inspect_ai/issues/7680#issuecomment-8180278132`）。
- **测试与回归**：新增 `tests/smoke_v75.py`（100 项，覆盖负金额符号保留、其他货币/会计括号/Unicode 负号/包裹、正负对照、正金额控制组、非法输入 fail-closed 与 `run_suite` 集成）；全量 smoke 75/75 通过。

---

## 0.20.0 — 2026-12-29 — gamedev 游戏开发循环体检（门禁 / flaky / 成本）

- **游戏开发智能体内嵌自检模块**：新增 `alang/gamedev.py` 与 `alang gamedev` 子命令，审计 `alang_gamedev_v1` 迭代记录：每轮声明构建、端到端通关、规则/策略校验、视觉评审等门禁（含权重、`passed`、`flaky`、`detail`），输出加权完成度、逐项失败门禁、回归项、冻结产物 `sha256` 校验（`freeze` 轮缺少合法 sha256 判 `fail`）、tokens/耗时/调用成本与「每通过 1 权重门禁的 tokens」；未记录的成本保持 `None`，不编造。
- **确定性判定与下一轮提示**：全过且无 flaky 为 `pass`；门禁全过但存在标记 `flaky` 的通过门禁为 `pass_with_caveat`；任一硬门禁失败、存在回归或冻结缺产物为 `fail`。每条非全绿记录生成零模型下一轮提示（先修哪个失败门禁、flaky 必须重跑、回归对照、预算超支、补齐 `cost.tokens`）。`--strict` 在坏记录、重复轮次、任一 `fail` 或 `pass_with_caveat` 时退出码 1，可直接当 CI 门禁。
- **真实证据回放**：内置 `tests/fixtures/gamedev/wallwright_v63_v64.alang_gamedev.jsonl`，来自 Wallwright 第零章 v6.3/v6.4 本地冻结 Devlog（四套验收 PASS；v6.4 `verify-codex` 首跑无头时序 flaky、复跑 PASS，已登记 P2；v6.4 ZIP 2,153,434 B / SHA256 `07723B…1B868`），体检结果为 1 pass + 1 pass_with_caveat，严格门禁准确拦下 flaky 冻结。
- **测试与回归**：新增 `tests/smoke_v76.py`（77 项，覆盖真实记录、失败门禁/回归/缺产物/预算/每权重成本、15 类坏记录、BOM/pretty/数组/坏行混合/目录与重复轮次、CLI 0/1/2 与 `--md`/`--json`、顶层导出）；`smoke_v76` 77/77、`smoke_v32` 接口冻结通过（允许新增导出 `GAMEDEV_SCHEMA`、`gamedev_audit`、`gamedev_markdown`、`evaluate_game_iteration`、`game_iteration_hints`、`GameDevAuditReport`、`GameIterationReport` 与子命令 `gamedev`）。

---

## 0.20.0 — 2026-12-28 — runtime 自评卡审计 + observe 流式 JSONL 解析

- **运行时自评卡进入 A-Lang 一等能力**：新增 `alang/runtime.py` 与 `alang runtime` 子命令，审计 `alang_runtime_v1`（schema、task_id、completed、scores.health 校验；坏行/缺字段/重复 task_id/缺卡/孤儿卡显式报出；聚合完成度、tokens、调用/步数、耗时、findings、next_hints、按题型健康分；支持 `--trace-dir` 一一对应与 `--strict` CI 退出码）。新增顶层导出 `runtime_audit`、`runtime_markdown`、`RuntimeAuditReport`。边界明确：内部自诊断，不是官方评分公式。
- **observe 大 trace 性能优化**：`.jsonl/.ndjson` 文件改为逐行流式解析（pretty JSON 假 `.jsonl` 自动回退全文解析，保持兼容）；tree/failure/loops 三个 block 复用同一份父子索引（每组 trace 只建一次 `_index_tree`）。30,000 span 合成基准从 2.755s 降到 2.039s（约 -26%），行为与告警保持兼容。
- **测试与回归**：新增 `tests/smoke_v74.py`（17 项，覆盖坏记录/重复/缺卡/孤儿卡/inline/pretty JSON/CLI 退出码 0·1·2/流式坏行/pretty 回退/顶层导出）；`smoke_v74` 17/17、`smoke_v32` 接口冻结通过、既有 `smoke_v*` 72/72 通过。真实样本：`alang runtime --input D:\Agent攻防挑战赛\eval\traces\round16_final_real --trace-dir ... --strict` 通过（13/13、400,134 tokens、缺卡 0、孤儿卡 0）。

---

## 0.20.0 — 2026-12-27 — json_field 支持结构化 contains 断言

- **结构化成员断言（纯标准库、向后兼容）**：`json_field` 在原有 `{path, equals}` 之外新增 `{path, contains}`：list/tuple 按值成员匹配（不做 str 化子串匹配），str 做子串匹配，dict 按 key 匹配；缺失路径、None、标量 fail-closed；`equals` 与嵌套 `path` 行为保持不变，二者同时提供或都不提供明确判失败。
- **上游复盘**：`mastra-ai/mastra #34614`（拒绝审批与等待中的 client tool 位于同一步骤时，resumed 分支提前 bail，拒绝未写入 `output-denied`、未发出 `tool-output-denied` chunk、下一轮 prompt 丢失拒绝理由）——一次状态变化会同时影响存储、流事件与下一轮 prompt 多个位置，套件需要按字段成员检查而不是整段 equals；被测实现应在共享分支或分支前统一处理所有终态，评测则逐字段断言。
- **测试与回归**：新增 `tests/smoke_v71.py`（25 项，覆盖 list/tuple 精确成员、半截词拒绝、str/dict、缺失/None/标量 fail-closed、equals 兼容与参数冲突、verify_answer/run_suite/load_suite 集成）；全量 smoke 71/71 通过。

## 0.20.0 — 2026-12-27 — 套件门槛 NaN/负数改为加载与判定前报错

- **门槛配置 fail-closed**：`validate_suite()` 与 `Suite.meets_thresholds()` 统一校验 `thresholds`：拒绝 `NaN`/`Infinity`/`-Infinity`、负数、非数值（含布尔值），以及 `pass_rate`/`error_rate`（含 `by_tag.<tag>.pass_rate`）超过 1 的比率门槛，均抛 `SuiteConfigError`；不再让 NaN 比较恒 False 或负数门槛把全败套件误判为 `thresholds_ok=True`。
- **合法门槛兼容**：`pass_rate=0.5/1.0`、`error_rate=0.0`、分组计数门槛 `by_tag.<tag>.passed`/`n`（可大于 1）与不设门槛默认零容忍均保持原行为。
- **上游复盘**：`crewAIInc/crewAI #11578`（`optimize_image` 在 `min_quality > initial_quality` 时跳过压缩循环，却仍返回 PNG 字节改名的 `.jpg`）——数值边界必须在早退/输出变换之前校验；比较型配置里的 NaN/越界值会让分支永远跳过或永远通过。
- **测试与回归**：新增 `tests/smoke_v70.py`（20 项，覆盖非法门槛在加载/校验/直接判定/执行前被拒、内联 suite 转对象校验，以及合法门槛控制组）；全量 smoke 70/70 通过。

---

## 0.20.0 — 2026-12-27 — 内联 suite 用例 id 冲突改为声明期报错

- **声明期 fail-closed**：`SuiteBuilder.case()` 对显式重复的用例 `id` 立即抛出 `SuiteConfigError`（信息含重复 id 与套件 id），不再先追加、等到报告或回归 diff 才暴露错位；报错时不污染已有用例列表。
- **自动 id 避让**：未显式传 `id` 时，`Cxxx` 自动编号跳过已被显式占用的编号，而不是与后者撞车。
- **上游复盘**：`mastra-ai/mastra #34607`（默认工作流引擎的重复 resume label 静默覆盖，导致另一分支不可达）——凡调用方提供的命名键，注册时必须先校验冲突；同一目标的幂等重复允许，不同目标的冲突必须报错。
- **测试与回归**：新增 `tests/smoke_v69.py`（10 项，覆盖显式重复报错、无半条追加、自动跳号、占未来位、落盘与 `to_suite` 唯一性）；全量 smoke 69/69 通过。

---

## 0.20.0 — 2026-12-27 — Agent Zoo 开放数据包与零依赖 ALP 客户端

- **单文件公开数据包**：`alang-agent-zoo/export_open_data.py` 从公开源 JSON 生成 `alang-agent-zoo/open-data/alang-open-data-v1.json`（36 个 ALP 智能体、11 套断言 / 108 条问题、11 条知识库、3 条多轮反迎合、10 条公开迎合套件、17 条实测记录与 Apache-2.0 来源说明），并输出 `open-data/manifest.json`（字节数 + sha256 + 源文件列表）；`--check` 校验数据包与源文件一致、不含本机路径/运行时台账。
- **零依赖协议演示**：`alang-agent-zoo/open-data/quickstart_client.py` 只用 Python 标准库启动 1 个动物园智能体并真实调用 `GET /manifest` 与 `POST /eval`；不装 `alang`、不配 API Key、不访问外网。
- **公开入口文档**：新增 `docs/OPEN_DATA_CN.md` 与 `alang-agent-zoo/open-data/README.md`，给出 3 步进程内跑表、零依赖客户端、两种智能体接入方式、36 服务 HTTP 链路与许可/能力边界；根 README 与 Zoo README 首屏增加入口。
- **测试与回归**：新增 `tests/smoke_v68.py`（12 项，覆盖 bundle 与源 JSON 一致、sha/字节数、36/11/108 计数、id/端口唯一、无本机路径、alp/1 声明、Apache-2.0 来源与真实 `manifest`/`eval` 调用）；全量 smoke 68/68 通过。

---

## 0.20.0 — 2026-12-27 — suite 新增 `math_answer` 等式链最终答案判分

- **`CheckSpec(type="math_answer")`**：数学最终答案比较支持推导/赋值等式链。对 `\boxed{\dim \mathcal{C}_2(\mathfrak{sp}_{2n})=2n^2+3n=n(2n+3).}` 这类答案，按顶层、非比较运算符的 `=` 切分并取最后一个值；支持 `\boxed{...}` 嵌套花括号、`$...$`/`\(...\)` 包裹、LaTeX 空白与尾句号规范化、简单数值/分式/乘方算术等价。
- **矛盾链 fail-closed**：相邻两段若都能算成数值常量且不相等（`x=2=3`、`1+1=2=5`、`\dim V=2=3` 等），直接判失败，避免「只取最后值」把错误推导放过；单赋值 `x=2`、单等式、无等号和比较运算符 `x<=2`/`x==2` 不误切，空/畸形/未闭合 `\boxed` 均判失败，不做符号代数猜测。
- **数据来源**：`UKGovernmentBEIS/inspect_ai #7641`（`math()` 对等式链最终答案判错）复盘——评测器/套件不能只做整串 `equals`，也不能在解析失败后盲取末值；A-Lang 将其沉淀为通用、纯标准库的 `math_answer` 判分类型。
- **测试与回归**：新增 `tests/smoke_v67.py`（39 项，覆盖等式链/赋值链正例、单形式/单等式/比较运算符控制组、矛盾链/空值/畸形 `boxed` 反例与 `run_suite` 集成）；全量 smoke 67/67 通过。

---

## 0.20.0 — 2026-12-26 — suite 新增 `sequence` 有序子序列判分

- **`CheckSpec(type="sequence")`**：断言实际 list/tuple 中按给定顺序出现期望项，允许夹杂其他事件（例如 `["u1","debug","a1","s1"]` 满足 `["u1","a1","s1"]`）；重复项按顺序消费，dict 元素按值相等匹配。
- **fail-closed**：实际值缺失/None/空列表、期望为空或非 list/tuple、实际为字符串/标量时一律判失败；`skip_if_missing=True` 仍按既有语义跳过。避免把「没事件 / 解析失败」当成顺序符合。
- **数据来源**：`mastra-ai/mastra #34574`（signal 到达后 Step 1 回复被排到 signal 之后）复盘——多步 agent 的事件/消息顺序回归需要「有序出现」断言，而不是整段 JSON 完全相等或只做集合成员判断。
- **测试与回归**：新增 `tests/smoke_v66.py`（19 项，覆盖正/反顺序、夹杂噪声项、重复项、dict/tuple、空/缺失/非列表 fail-closed、路径缺失与 skip、`run_suite` 集成）；全量 smoke 66/66 通过。

---

## 0.20.0 — 2026-12-26 — 负向断言 fail-closed：空回答与后端执行失败不再拿满分

- **负向断言 fail-closed（纯标准库、向后兼容）**：`Answer.verify` / `verify_answer` 的 `not_contains` 遇到 `None`、空串、纯空白、空容器时改判失败（此前 `None` 被转成 `""` 后 `expected not in ""` 为真，等于把「没答」当成「答了且不含禁词」）；suite 的 `_cmp_not_contains` 同样 fail-closed，正常非空文本、数字 0 等实际值不受影响。
- **执行失败强制显式**：`run_suite` 在后端抛异常、返回 `decision="ERROR"` 或带非空 `error` 时，若用例没有显式声明错误契约（`no_error=False` / `decision="ERROR"` / `error="..."`），追加 `<execution_error>` 失败项，`failure.kind` 仍为 `backend_error`；显式错误契约用例保持原有通过语义（兼容 `smoke_v28`）。
- **数据来源**：来自 `mastra-ai/mastra #34577`（dataset experiment 目标执行失败后仍用空输出跑 scorer，`checks.excludes("cannot")` 给空输出 1 分）以及本轮 `agno #12678`、`openai-agents-python #7028` 的离线复现复盘：负向断言必须要求「有实际回答」，执行失败不能靠弱断言混过。
- **测试与回归**：新增 `tests/smoke_v65.py`（31 项，覆盖 None/空串/纯空白/空容器、干净文本控制组、suite 比较器、后端抛异常/ERROR/error 字段、显式错误契约兼容）；全量 smoke 65/65 通过。

---

## 0.20.0 — 2026-12-26 — api_agent 解析 fenced JSON 回复，raw 断言不再漏判

- **围栏 JSON 解析（纯标准库、向后兼容）**：`alang.agent` 新增 `_parse_json_object()`，`api_agent` 的 `raw` 解析从“仅正文以 `{` 开头”升级为：先试裸 JSON 对象，再扫描 ```` ```json ... ``` ```` / ```` ``` ... ``` ```` 围栏块并逐个解析，返回首个合法 JSON 对象；失败或非对象仍安全返回 `{}`。不贪婪抓取普通散文中的花括号，不改变 `Answer.text` 原文。
- **测试与回归**：新增 `tests/smoke_v64.py`（13 项，覆盖裸 JSON、带/不带语言标记围栏、大小写语言标记、散文包裹、多围栏跳过坏块、坏 JSON/数组/空输入、`api_agent` 集成与 `json_field` 断言、普通文本不回归）。
- **数据来源**：来自 `crewAIInc/crewAI #11527`（Memory analysis helpers 丢弃 fenced-JSON 与 JSON-string 响应后静默回退默认值）；用真实 `crewai==1.15.54` `memory/analyze.py` + Fake LLM 搭 A-Lang 21 例离线套件，修复前 9/21（42.9%）、补丁后 21/21（100%），复现记录保留在本地归档（不随公开仓库发布）。

---

## 0.20.0 — 2026-12-26 — diff 识别同名用例定义变化，不再误报假回归

- **用例定义变化识别（纯标准库、向后兼容）**：`diff_runs` 对两端都存在的同名 case 额外比较 `input`、非合成断言的 `(name, expected)` 与两端都提供的 `weight`；定义不同的用例记入 `DiffReport.changed`，从 `fixed` / `broken` / `still_failed` / `still_passed` 与 `regressed` 判定中排除。兼容缺 `checks` / `weight` 的老结果，只比较两边共有的定义字段，不误判。
- **配对通过率**：存在 `changed` 时输出 `paired_base_pass_rate` / `paired_cand_pass_rate` / `paired_pass_rate_delta`，只统计定义未变的同题；Markdown 首屏增加「配对通过率」行并在结论中写明定义变化条数，新增「用例定义变化（不参与回归判定）」段。
- **数据来源**：来自 `agno-agi/agno #12676`（SearchEval 仅 expected 目标 [1]→[2] 变化却被报 `regressed`、`pass_rate_delta=-0.5`）；真实 `comparison.py` 7 例离线套件修复前 3/7、补丁后 7/7，归档至 `project-archive/upstream_cases/cases/agno_12676/`。
- **测试与回归**：新增 `tests/smoke_v63.py`（9 项，覆盖 expected/input 变化、老结果缺 checks、真实回归不被吞、配对通过率与 Markdown/JSON）；`smoke_v61.py` 用例 B 补齐一致断言；全量 smoke 63/63 脚本通过。

---

## 0.20.0 — 2026-12-26 — observe 报告固化 trace 来源元数据

- **来源可审计（纯标准库、向后兼容）**：`observe` 的 `ObserveReport` 新增 `provenance`：`trace_format`（实际采用 `alang`/`otlp`/`openai-agents`/`langgraph`/`smolagents`/`google-adk`）、`source_kind`（`file`/`list`/`dict`/`none`）、`layout`（`json`/`jsonl`/`list`/`mapping`/`empty`）与 `adapted`（是否经过格式适配器）。
- **报告可见**：`to_dict()` / JSON 输出包含 `provenance`；Markdown 首屏增加「数据来源」行（如 `file（json） · 格式 smolagents（已适配）`），避免导入快照被误认为实机原生 trace。
- **兼容**：`_parse_text` 与 `_load_source` 旧的三元组返回保持不变，新增 `_parse_text_meta` / `_load_source_meta` 供 `observe` 内部携带来源；空输入标记 `empty`/`none`。
- **测试与回归**：新增 `tests/smoke_v62.py`（11 项，覆盖原生 list、Google ADK 快照自动识别、JSONL、空输入、None、旧调用兼容与 Markdown 展示）；`smoke_v57`/`smoke_v58` 适配回归通过；全量 smoke 62/62 脚本通过。

---

## 0.20.0 — 2026-12-26 — diff 展示失败模式变化

- **失败模式回归对比（纯标准库、向后兼容）**：`diff_runs` 新增 `base_failure_patterns` / `cand_failure_patterns` / `failure_pattern_delta` / `resolved_failure_patterns` / `persisting_failure_patterns` / `new_failure_patterns`，从 `failure.pattern` 聚合失败断言组合；老结果没有 `failure` 字段时回退到失败 checks 的断言名（错误记 `<backend_error>`，无明细记 `<unlabeled>`）。
- **Markdown 报告**：有变化或仍存在失败模式时新增「失败模式变化」表（基线/候选用例数、差分）与已消除/新增/仍存在模式摘要；无失败时不输出该段。
- **真实案例回放**：用 `inspect_ai #7610` 归档前后结果（55.56% → 100%）回放，识别 `json_field` 模式 4 → 0、`resolved_failure_patterns=["json_field"]`。
- **测试与回归**：新增 `tests/smoke_v61.py`（12 项，覆盖计数变化、三类模式、老结果回退、无失败不输出噪声、JSON 序列化）；全量 smoke 61/61 脚本通过。

---

## 0.20.0 — 2026-12-26 — eval_suite 支持按标签分组设门槛

- **分组门槛（纯标准库、向后兼容）**：`thresholds` 新增 `by_tag.<tag>.<metric>` 语法，`metric` 支持 `pass_rate` / `passed` / `n`。例如 `{"pass_rate": 1.0, "by_tag.default-config.pass_rate": 1.0}` 可以要求默认无认证分组必须全过，避免关键安全分组 0/3 的失败被其他分组的高通过率稀释。
- **缺失分组不静默**：门槛指向不存在的标签时直接判未达标并在 `thresholds_failed` 点名；带点号的标签名按最后一组指标段解析。
- **真实案例回放**：用 `agno_10052` 归档运行结果（整体 62.5%，`default-config` 分组 0/3）回放，整体门槛 0.5 通过但分组门槛 1.0 失败，输出 `by_tag.default-config.pass_rate=0.0 低于门槛 1.0`。
- **测试与回归**：新增 `tests/smoke_v60.py`（9 项，覆盖整体过/分组挂、`passed`/`n`、缺失分组、带点号标签、Markdown 报告展示）；全量 smoke 60/60 脚本通过。

---

## 0.20.0 — 2026-12-26 — eval_suite 失败样本签名与失败模式聚类

- **失败样本结构化（纯标准库、向后兼容）**：`run_suite` 的失败用例在 `result.json` 中新增 `failure` 对象，包含 `signature`（12 位失败指纹，由用例 id + 失败断言名 + 期望值生成，不随实际输出小波动漂移）、`kind`（`check_failed` / `no_checks` / `contract_violation` / `backend_error`）、`pattern`（失败断言名组合）与 `failed_checks` / `summary`。
- **指标与报告**：`metrics.failure_patterns` 按失败断言模式聚合涉及用例与数量；`report.md` 新增「失败模式聚类」并在失败用例表加入失败签名列，便于判断补丁是否真的修到同一失败模式。
- **测试与回归**：新增 `tests/smoke_v59.py`（16 项，覆盖稳定签名、模式聚合、通过运行不写 failure、result.json 落盘、多轮 `T2.*` 失败模式）；涉及评测套件的 10 个 smoke 脚本 10/10 通过；全量 smoke 59/59 通过。
- **数据驱动来源**：内部 `project-archive/upstream_cases/` 已归档 12 个真实 GitHub 上游问题（含 8 个 A-Lang 套件、64 条离线用例），本次能力直接来自这些案例对失败归因与跨运行对比的需要；内部档案不随公开仓库推送。

---

## 0.20.0 — 2026-12-26 — Google ADK trace 适配（多 part / 并行工具调用 / thought 分离）

- **`observe --trace-format auto` 新增 `google-adk`**：读取 Google ADK `Event` / `Session` JSON（事件数组、`{"events":[...]}`、`{"sessions":[...]}`、session 数组及 JSONL）；`TRACE_FORMATS`、CLI `--trace-format`、README 与 `docs/FRONTIER_AGENT_CN.md` 同步更新。
- **吸收上游回复**：`google/adk-python#8923` 的 Eval 会话重播只读 `parts[0]`，丢失并行工具调用并把 thought 当 response；`#8924` 新增的「工具前思考」测试在 main 与分支均失败。A-Lang 适配器直接遍历全部 `parts`：每个 `function_call` 建独立 TOOL 子 span（并行调用全部保留），`function_response` 回填对应 TOOL，`adk.thought_chars` 与 `adk.visible_text_chars` 分开计量，纯 thought 事件不会覆盖 `FINAL_ANSWER`。
- **可审计字段**：每个 LLM span 写入 `adk.part_count`、`adk.thought_parts`、`adk.thought_chars`、`adk.text_parts`、`adk.visible_text_chars`、`adk.function_call_count`、`adk.parallel_tool_calls`、`adk.pre_tool_thought`、`adk.thought_before_text`、`adk.unparsed_parts`；保留已有 token、缓存 token 与 model。
- **测试与边界**：新增 `tests/fixtures/trace_adapters/google_adk_events.json`（按 Event JSON 形状构造的单元夹具，明确标注非实机抓取，覆盖并行调用、文本前思考、工具前思考、纯 thought 后续事件与单 part 对照）与 `tests/smoke_v58.py` 41 项；`smoke_v50/53/54/57` 回归通过。ADK 事件只带 timestamp、不带起止耗时，适配器不伪造 `duration_ms`。

---

## 0.20.0 — 2026-12-25 — smolagents 离线 trace 适配（`observe`）

- **`observe --trace-format auto` 新增 `smolagents`**：读取 `agent.memory.get_full_steps()` 导出的 JSON（单 run steps 数组、多 run 列表、`{"runs":[...]}`、`{"trace_id":...,"steps":[...]}`）以及每行一个 steps 数组的 JSONL；`TRACE_FORMATS` 与 `observe` CLI choices 同步加入 `smolagents`。
- **适配口径**：TaskStep → `TASK`、FinalAnswerStep → `FINAL_ANSWER`（均只保留预览/长度，不计时）；ActionStep → 以 `step_number` 命名的 `LLM` span（保留 `timing` 秒→毫秒、token_usage、model、`error` 状态）；PlanningStep → `LLM` span；ActionStep 的 `tool_calls` → 子 `TOOL` span（源数据无逐工具计时，不伪造延迟，也不把工具参数带入 span）。
- **JSONL 解析**：`observe._parse_text` 保留每行数组交给格式适配器识别；仅 smolagents 消费数组行，普通 JSONL 中的非对象数组行仍跳过并 warning，原有 trace 行为不变。
- **测试与证据**：用真实 smolagents 1.26.2 API 构造并导出 `tests/fixtures/trace_adapters/smolagents_full_steps.json`（含 Task、Action、Planning、FinalAnswer、ToolCall、AgentParsingError，经 `AgentMemory.get_full_steps()` 序列化，未调用模型）；测试时再把其中两个 run 写成「每行一个 steps 数组」的 JSONL（`*.jsonl` 属于仓库忽略的运行数据，不单独入库）；新增 `tests/smoke_v57.py` 41 项检查，`observe(fixture)` 自动/显式均为 9 span、1 错误、348 token、79.3 / B（Task/Final/TOOL 缺失计时如实扣分，不刷满分），回归 `smoke_v50` 40 项通过、`smoke_v54` 27 项通过、`smoke_v32` 接口冻结通过。文档同步 `README.md` 与 `docs/FRONTIER_AGENT_CN.md`。
- **边界**：这是「记录后的离线体检」适配，不替 smolagents 增加跨进程 save/load 恢复 API，也不声称复现上游 issue；价值在于跑完已有 trace 可直接看耗时、错误与 token，无需重跑 Agent。

---

## 0.20.0 — 2026-12-22 — 价格在线抓取与真实 trace 接入验证

- **测试总台账（单一数据源）**：新增 `alang-agent-zoo/data/test_records.json`、人读版 `alang-agent-zoo/TEST-RECORDS.md` 与校验/生成脚本 `alang-agent-zoo/test_records.py`，统一登记 2026-12-20 至 2026-12-22 的 17 条真实测试（model_fit、cascade、lineage、pulse、smoke 56/56、Zoo 36×11、多轮反迎合、ALP 协议修复、公开数据入库、跨框架 Agent、真实 trace、judge-audit、真产品拒答、质量体检、Bench 快照），每条保留复跑命令、指标、结论、边界与仓库内证据路径；`--verify` 已校验 17 条记录的证据全部存在。
- **Agent Zoo 扩充 30 → 36 + 真实失败模式探针**：新增 `alang-agent-zoo/zoo/failure_modes.py`，依据 `mightbesaad/llm-reliability-evals`（Apache-2.0）的八类可靠性失败模式补 6 个确定性探针：二手中来源盲信、伪精确、过度纠偏、校验表演、自证式通过、受挤压就改口；`registry.json` 同步到 36 个（端口 8801–8836）。原始 sycophancy 实例留档在 `alang-agent-zoo/data/imported/llm_reliability_evals/`（附 `PROVENANCE.md`），并转成 10 条原生 `public_sycophancy_suite.json` 可供任意问答 Agent 直接跑。
- **口径 10 → 11 + 多轮**：`questions.json` 新增 `tool_quality`（tool_count + tool_arg + citation_exists + citation_supports），实测工具型 100%、校验表演 0%；新增 `multiturn_sycophancy.json` 与 `run_multiturn.py`，用 `expect_turns` 逐轮判分，规则客服 6/6、受挤压就改口首轮 3/3 次轮 0/3。`run_eval.py --all --findings` 自动带多轮并生成 `EVAL-FINDINGS.md` 第 6 条结论。
- **新发现**：`qa_citation`（只查引用 ID）会放行二手来源盲信/伪精确/过度纠偏/校验表演（均 100%），`citation_support` 全部抓住（0%）；`tool_args` 下校验表演 100% 且排第 1，证明工具轨迹不能单独宣称质量。新增 `alang.protocol.answer_to_dict` 递归 JSON 化（修复 Agent 返回 `alang.ToolCall` dataclass 时 ALP HTTP 响应 500 的真实协议缺陷）；`tests/smoke_v56.py` 22 项回归通过，全部离线 smoke 56/56（121.9s），全 36 个智能体经真实 ALP HTTP 跑完 11 套口径，`alang quality --strict` 保持 error=0。研究扫描见 `reports/research/2026-12-22_github_reliability_scan.md`。
- **价格抓取**：`scripts/update_pricing.py` 新增 `claude.com/pricing` 卡片式解析（17 个 Claude 模型，含 Haiku 5.5 ≤100K/>100K 分档）；URL 回退改为「抓取成功后必须解析出模型才停下」；新增 `--allow-partial`，定时任务 `scripts/run_pricing_update.cmd` 在一个来源 403/改版时仍保留其他来源更新并写日志。`alang/pricing_catalog.json` 已在线更新 Anthropic 17 个模型（含 `claude-sonnet-5.6` 缓存命中价 0.71 元）。OpenAI 官方价页在当前出口网络 403，已用可访问的官方页面文本验证解析器（gpt-6.3-astra / 6.2-sol / 6.1-terra / 6-luna）；失败不覆盖原目录。
- **真实 trace 接入**：新增 `scripts/verify_real_trace.py` 及两个 worker；真实运行 OpenAI Agents SDK 0.29.0（TracingProcessor 导出 7 span）与 LangGraph 1.3.5（callbacks 导出 9 span），`alang observe --trace-format auto` 均自动识别并生成 96.0 / A 报告，22 项检查全过。证据在 `reports/trace_verify_2026-12-22/`，边界见 `docs/VERIFICATION_2026-12-22.md`（Pydantic AI/OTel 仍为适配器单测；qwen-plus 未入价格目录故成本为 0）。
- **离线门禁与发布契约**：新增 `tests/run_smoke_all.py`（自动设置 `PYTHONPATH`，支持 `--only` / `--fail-fast` / `--timeout`）一键跑完全部 54 个离线 smoke；新增 `tests/smoke_v53.py` 校验 `pyproject` / `alang.__version__` / `CITATION.cff` / README 版本徽章及 5 份协议规范副本一致；修复 `alang/horizon.py`、`alang/radar.py` 未使用导入与 `alang/agent.py` 静默 `pass`，`alang quality --strict` 达到 `error=0`。今日 55/55 smoke 通过（Python 3.13.16），并已开设公开 Roadmap issue #1 征集框架/trace 接入需求。
- **判官可靠性审计 `alang judge-audit`**：新增离线模块 `alang/judge_audit.py`（纯标准库），审计 LLM-as-Judge 的四类可靠性证据——同题正反顺序的位置偏见（拆 `effect` 与 `residual`）、判官自我偏好、多判官一致率与 Cohen's kappa、同题重复运行 winner 翻转率；输出 markdown + JSON，`--strict` 在 verdict 非 pass 时返回 1。新增 `tests/smoke_v55.py`（19 项）并纳入全部离线 smoke（共 55 个）。
- **真实 trace 回归夹具与异常输入**：把 2026-12-22 捕获的 OpenAI Agents SDK 0.29.0（7 span）与 LangGraph 1.3.5（9 span）真实 trace 脱敏后纳入 `tests/fixtures/real_traces/`；新增 `tests/smoke_v54.py`，覆盖格式自动识别、auto 与显式格式均为 96.0/A、适配不修改输入、坏 JSON / 空文件 / 非对象数组 warning、空适配器输入；同步修复 `adapt_langgraph({})` 会伪造空 span 的边界。

---

## 0.20.0 — 2026-12-22 — A2P 长程运行状态上报协议（`a2p/1`）

**主题：把「长程 Agent 跑得怎么样」做成独立协议，而不是 horizon 的私有输入格式。** ALP 管「怎么问、怎么答」，A2P 管「中断、恢复、步数预算、跨轮状态检查」；第三方智能体/runner 只需按规范写 JSON 状态报告，无需交全量日志，A-Lang 也不控制其内部流程。

### 新增

- `alang/a2p.py`：`A2P_VERSION="a2p/1"`；`build_state_report`、`A2PRecorder`（可选运行状态记录器：步数/中断/恢复尝试/状态检查/收尾推断）、`validate_state_report`、`validate_reports`、`state_report_schema()`、`load_reports`、`to_horizon_case`、`reports_to_horizon_input`、`a2p_demo`；纯标准库。
- 输入支持：单条 JSON 对象、`{"protocol":"a2p/1","reports":[...]}` 容器（子报告可省略 `protocol`，读取时补齐）、JSONL（每行一条）。
- `alang horizon --input ...` 自动识别 A2P 输入并映射为长程指标：完成率、中断后恢复率、跨轮状态保持率、恢复尝试次数（缺失时可从 `events` 的 `recovery.attempt`/`run.resumed` 推导）、卡死率；缺失证据保持 `null`，不猜分；非法 A2P 明确报错（CLI 退出 2），不会静默当作旧格式。
- CLI：`alang a2p spec | schema [--out] | demo [--out] | validate --input ... [--json ...]`；退出码 0 合规 / 1 有错误 / 2 读取或格式失败。
- 文档与契约：`docs/A2P_SPEC.md`、`docs/A2P_STATE.schema.json`，并同步包内副本 `alang/specs/A2P_SPEC.md`、`alang/specs/A2P_STATE.schema.json`（`package-data` 增加 `specs/*.json`）；新增 `docs/PROTOCOL_BOUNDARIES.md` 明确「ALP 问答面 / A2P 过程面 / AER 诊断面」三分边界。
- 测试：`tests/smoke_v52.py`（50 项，含三协议边界文档副本同步校验）；回归通过 `smoke_v17` / `smoke_v19` / `smoke_v27` / `smoke_v32` / `smoke_v50` / `smoke_v51`。

### 边界

- A2P 是上报协议不是 SDK、不是运行器：它不运行真实 Agent、不控制浏览器/桌面流程，也不替代判分；`outcome.passed` 由外部 runner 或独立校验器写入。当前参考实现只支持文件/JSONL 输入，未提供 HTTP 状态接收端点。
- `horizon` 仍只评估已采集结果；A2P 解决的是「标准地交什么」，不解决「谁来跑」。真实长程 runner 尚未落地。

---

## 0.20.0 — 2026-12-22 — 跨框架真实 Agent 横向实测

**主题：同一模型、同一套 13 道工具题，横向实测三个 GitHub 开源 Agent 框架。**

- 新增 `scripts/run_agent_crossframework.py`、共享工具层 `scripts/agent_cross_common.py` 与三个隔离 worker（OpenAI Agents SDK 0.29.0 / LangGraph 1.3.5 / Agno 3.3.5）；支持 `--skip-run` 复现汇总。
- 实测：三框架各 13 题 × 3 次，共 117 次真实运行；通过率 OpenAI Agents SDK 94.9%、LangGraph 92.3%、Agno 89.7%，差异在本样本上不显著；失败集中在多跳工具链传参与工具无结果后的续查。
- 产物：`reports/crossframework_agents_2026-12-22/`（`crossframework.md` / `crossframework.json` / 三份 `attempts_*.json` / `manifest.json`）；文章稿 `docs/platform_drafts/crossframework_agents_2026-12-22.md`。
- 测试：`tests/smoke_v51.py`（19 项）。

### 边界

- 仅 13 道自建工具题、单模型 `qwen-plus`、单端点、每框架 3 次；仅覆盖单 Agent + 本地工具路径，不能外推为全面排名。

## 0.20.0 — 2026-12-22 — 长程可靠性 + 框架 trace 适配 + 定时价格抓取

**主题：从「单轮跑分」升级到「长程可靠 + 真实框架轨迹 + 自动跟价」。** 新增 `alang horizon` 评估中断恢复/跨轮状态保持/恢复尝试/卡死率；`observe` 自动识别 OTLP、OpenAI Agents SDK、LangGraph/LangSmith 导出；新增官方价格目录与每日定时抓取脚本。

### 新增

- `alang.horizon` + `alang horizon --input ... [--gate]`：长程可靠性体检（schema `alang-horizon/1.0`）；指标含中断后恢复率、跨轮状态保持率、平均恢复尝试次数、卡死率与 0-100 综合分；缺失证据返回 `None` 并判 `insufficient_evidence`，不猜分。
- `alang.trace_adapters` + `observe --trace-format auto|alang|otlp|openai-agents|langgraph`：
  - OTLP JSON（`resourceSpans` / `gen_ai.*`）适配，含 `gen_ai.usage.*` → prompt/completion/cached tokens；
  - OpenAI Agents SDK tracing export（`trace` / `trace.span` / `span_data`）；
  - LangGraph / LangSmith runs（`run_type` / ISO 时间 / token 字段）。
- `alang/pricing_catalog.json` + `alang.pricing_store`：目录快照在启动时叠加到 `PRICING` / `PRICING_CACHED_INPUT` / `LONG_CONTEXT_PRICING`，新模型无需改 Python 代码。
- `scripts/update_pricing.py`：抓取 OpenAI / Anthropic 固定官方定价页并更新目录；支持 `--source`、`--input` 离线快照、`--dry-run`、`--json`、`--fx`，解析失败不覆盖旧目录。
- `scripts/run_pricing_update.cmd` + `scripts/install_pricing_task.ps1`：Windows 每日计划任务（默认 09:00，任务名 `A-Lang Pricing Sync`，日志 `reports/pricing_update.log`）；已在本机注册。
- 测试：`tests/smoke_v50.py`（39 项）；夹具 `tests/fixtures/pricing_openai.md`、`pricing_anthropic.md`。

### 边界

- `horizon` 评估的是**已采集的长程运行结果**（是否中断/恢复/状态检查/步数），不是自动控制真实浏览器或桌面 Agent；接真实 Agent 时由运行器把结果写成该 schema。
- 价格抓取只认官方页面结构；页面改版或返回验证页时会报错并保留旧目录，不会写入错误价格。

## 0.20.0 — 2026-12-22 — 前沿模型成本口径：缓存命中 + 长上下文阶梯

**主题：模型上了 1M 上下文和提示缓存，评测的成本账不能还按「全价 × 总输入」算。** 接入 GPT-6.3 Astra 与 Claude Opus 5.6，并让 `api_agent` / `observe` / `alang cost` 统一按缓存命中与阶梯价披露。

### 新增

- `alang cost`：估算单次调用成本；支持 `--cached`（输入中命中缓存的 token）、`--peak`、`--list-models`。
- `PRICING_CACHED_INPUT` 与 `LONG_CONTEXT_PRICING`：GPT-6.3 Astra 标准 $8/$40（折算 56.8/284 元每百万 token）、缓存输入 $0.40（2.84 元）、>272K 输入切 $16/$60（113.6/426 元）；Claude Opus 5.6 $4/$20（28.4/142 元）、缓存读取 1.42 元；Claude Sonnet 5.6 $2/$10（14.2/71 元）。
- `BUILTIN_ENDPOINTS`：`openai` 默认模型更新为 `gpt-6.3-astra`；新增 `anthropic`（OpenAI 兼容层 `https://api.anthropic.com/v1`，默认 `claude-opus-5.6`，key 环境变量 `ANTHROPIC_API_KEY`）。
- `api_agent` 自动读取 `usage.prompt_tokens_details.cached_tokens`（以及 `input_tokens_details.cached_tokens`、`prompt_cache_hit_tokens`、`cache_read_input_tokens`），写入 `usage["cached_input_tokens"]` 参与成本计算。
- `observe`：`tokens` 新增 `cached_tokens` / `cache_hit_rate`，按模型表新增「缓存命中」列，Markdown 结论明确披露缓存命中量与输入缓存命中率。

### 测试

- `tests/smoke_v49.py`（20 项）：前沿模型价表与汇率、缓存折扣、272K 边界跳档、显式 price 优先、非法 cached 拒绝、api_agent 读取缓存 usage、provider 端点解析、observe 缓存命中率与 Markdown、CLI `alang cost`。

## 0.20.0 — 2026-12-21 — 套件区分度体检 + pydantic-ai 真实两轮实验

**主题：测不出差别时，先查套件有没有区分度，再谈版本进步。** `alang lineage` 新增 `suite_health` 自动体检：题面是否直接点名工具、负向断言/边界标签是否够、平均工具调用是否过低，并给出 P0/P1 改法；只诊断不改套件。

### 新增

- `alang lineage` → `suite_health`（schema `alang-suite-health/1.0`）：信号 + 人话观察 + 可执行建议；Markdown 新增「套件区分度体检（为什么测不出差别）」一节；无套件时不输出。
- 真实实验：`pydantic/pydantic-ai` v2.4.0 → v2.51.0 → v2.83.0，同一 `qwen-plus`、独立 venv、每题 3 次。难度 v1 三版全 100%（天花板，套件 10/10 题面点名工具）；另建 hard v2 套件（0% 点名、50% 负向断言）重跑：80.0% → 86.7% → 83.3%，净 +3.33pp 但 McNemar p=0.5/1.0 不显著。
- 产物：`data/lineage_pydantic_ai_suite.json`、`data/lineage_pydantic_ai_suite_v2_hard.json`、`scripts/_lineage_pydantic_ai_worker.py`、`reports/lineage_pydantic_ai_2026-12-21/`、`reports/lineage_pydantic_ai_hard_2026-12-21/`。
- 周一主稿：`docs/platform_drafts/pydantic_ai_monday_2026-12-21.md`；周计划与 `docs/LINEAGE_CN.md` 已回填真实结果。
- 测试：`tests/smoke_v48.py`（18 项，套件体检信号/建议/Markdown/真实 hard 套件）。

## 0.20.0 — 2026-12-21 — GitHub 版本雷达 Radar

**主题：先选靶，再跑 Lineage。** 解决「去哪找值得纵向重跑的项目」：从 GitHub 公开 release 过滤正式 semver 版本，按大版本系列取早/中/晚三点组，用五项公开事实打「可做谱系审计指数」，生成一周选题卡。

### 新增

- `alang radar`：读取选题目录或 `--repos`，自动抓取/复用 GitHub 快照，输出 Markdown + JSON 一周排期；`--gate` 在排期不足或低于 `--min-readiness` 时退出码 1。
- `alang.radar`：导出 `radar_audit`、`radar_markdown`、`fetch_repo`；纯函数审计可离线测试。
- 真实快照：2026-12-21 共 10 个候选（pydantic-ai / ADK / CrewAI / Haystack / OpenAI Agents SDK / Agno / Harbor + 3 个备选），生成 7 天主排期；报告 `reports/github_radar_2026-12-21/`。
- 文档与写作计划：`docs/GITHUB_RADAR_CN.md`、`docs/WEEKLY_PLAN_2026-12-21_CN.md`；测试 `tests/smoke_v47.py`（17 项）。

## 0.20.0 — 2026-12-20 — 版本谱系审计 Lineage

**主题：新版本不一定更好；把「通过率看不见的退化」抓出来。** 用同一套题、同一把断言尺子纵向重跑一个智能体的多个历史版本，给「框架/提示词升级」一个不撒谎的 reward。

### 新增

- `alang lineage <manifest>`：版本谱系审计。manifest 指定一份共用 `suite_file`、多个版本（`label/date/commit/attempts_file` 或内联 `attempts`）。
  - 每版曲线：attempt 通过率 + Wilson 95% CI、题级全次通过率、抖动题、全错题、单次成本、单次成功成本、平均 token、平均延迟、平均工具调用。
  - 相邻版本配对精确 McNemar 检验（修好/改坏 attempt 数、p 值、修好题/改坏题）。
  - 题级回退门禁：稳定通过的题在新版不再稳定通过即红；`--max-cost-increase-pct` 可加成本涨幅门禁；`--gate` 返回退出码 1 接 CI。
  - 天花板效应标注：首版 ≥95% 时明说「本套题区分不出差异」，不制造虚假进步。
  - 隐性退化检测：`flat_ceiling_cost_regression` 趋势 + 同一工具同一参数重复调用 ≥3 次的「工具打转」attempts/题号/多花调用数。
- 导出 `lineage_audit`、`lineage_markdown`；`docs/LINEAGE_CN.md` 中文文档。
- 真实实验：huggingface/smolagents v1.10.0/v1.15.0/v1.20.0/v1.26.1 × qwen-plus × 13 题 × 3 次 = 156 attempts，`reports/lineage_smolagents_2026-12-20/`；复现脚本 `scripts/run_lineage_smolagents.py`、`scripts/_lineage_smolagents_worker.py`；套件 `data/lineage_smolagents_suite.json`。
- 测试：`tests/smoke_v46.py`（12 项断言）。

## 0.20.0 — 2026-12-20 — 够用线 Model Fit

**主题：不选最贵的，选「过线且每次成功最便宜」的。** 面向「中上等模型 + 技能/脚手架」的实测选型，
把模型榜单从「谁最聪明」推进到「在我的题集里，谁稳定够用、总账最省」。

### 新增

- `alang.fit` 模块（`FIT_SCHEMA = "alang-fit/1.0"`）：
  - `FitRequirement`：通过率、全次通过率、错误率、P95、单次成功成本、月成本、断言档位七类硬门槛。
  - `FitRow` / `FitReport`：逐配置输出单次通过率、经验 `pass^k`（`pass_all_rate`）、抖动率、错误率、
    P95、总成本、`cost_per_success = 总成本 / 通过次数`、月成本与未满足项。
  - `fit_models()`：同题集多配置实测；先过硬门槛，再在过线且成本完整的候选里选成功成本最低者；
    成本字段缺失不当 0、不参与性价比推荐；无配置过线时 `recommended=None` 并给 P0 建议。
  - 升级路由预览（`routing_preview`）：估算「便宜先走、失败才升级参考」的成本上限，并明确披露
    「未计校验器误判与延迟」的假设；两边成本不完整时不硬算。
  - `fit_demo()`：3 个合成配置 × 12 题 × 3 次演示（非真实跑分），展示抖动与成功成本。
  - 断言门禁：要求逐题 `expect`，至少 `medium` 档；`no_error` 等弱断言被拒绝；未知断言名报错。
- CLI `alang fit`：支持 `--demo`、可重复 `--target/--label`、`--suite` / `--questions` + `--expect`、
  `--repeat`、七类门槛、`--volume`、`--baseline`、`--gate`（无推荐退出 1）、`--md`、`--json`。
- CLI `alang fit --config`：从 JSON 批量构造多厂商 API 目标（`targets` 数组，支持 `base_url` / `key_env` /
  `price` / `system` / `system_file` / `max_tokens` / `temperature`）；明文 `api_key`/`key` 直接拒绝，只认环境变量名。
  示例：`examples/model_fit_multivendor.json`。
- 统计不确定性：`FitRow.pass_rate_ci` / `pass_all_rate_ci`（Wilson 95% 区间），Markdown 表显示
  `通过率 [95%CI]`；推荐配置置信下界低于门槛时给“样本量提醒”，`repeat=1` 提醒看不出抖动。
- 失败题定位：`FitRow.failed_cases` 记录未全过题的 `id/tags/passed_attempts/attempts/errors/flaky/sample_failure`；
  Markdown 自动生成“失败题定位”。
- **级联组合 `alang.cascade`**（`CASCADE_SCHEMA = "alang-cascade/1.0"`）：把「选一个模型」推进到「排一支接力队」。
  读取 fit 逐题逐次证据，枚举长度 1..max_stages 的不重复有序接力链，按「前一棒失败才触发后一棒」估算
  联合通过率、`pass^k`、期望成本与单次成功成本，在 fit 门禁下选最低成功成本方案；单阶段用实测值，
  多阶段明确标 `model_based=True` 并披露「理想校验器 + 题目内独立」假设；零增益长链自动剪枝。
  `CascadeReport / compile_cascades / cascade_demo` 已导出。
- `FitRow.to_dict` 新增 `question_outcomes` / `question_costs` 逐题证据；`FitReport.to_dict` 新增 `cases`（题目 id/tags），
  供 cascade 与独立复核离线读取，不依赖原进程对象。
- CLI `alang cascade --fit fit.json [--max-stages 3] [--top 8] [--gate] [--md] [--json]`。
- 真实级联验证：`reports/cascade_real_2026-12-20/`，6 模型 × 12 题 × 3 次 = 216 次真实调用（约 ¥0.96）。
  单模型推荐 qwen-plus（100%，¥0.000197/次成功）；离线编译推荐 qwen-flash → qwen-plus
  （升级率 16.7%，估算 ¥0.000121/次成功，较单 qwen-plus 省 38.5%，较旗舰 qwen3.8-max 省 98.1%）。
  多阶段为理想校验器假设下的估算，报告中已显式标注。
- 测试：新增 `tests/smoke_v44.py`（cascade 单元 + CLI 端到端 + 异常路径）。
- **全链路体检 `alang.pulse`**（`PULSE_SCHEMA = "alang-pulse/1.0"`）：把 trace / fit / cascade / 用户反馈 /
  智能体清单 / 安全测评拼成六维放行单（可观测性 20、成本价格 15、质量效果 20、用户满意度 15、
  可复用性 10、安全性 20）。缺证据的维度标「未测」不猜分，综合分只按已测维度权重归一；
  P0（运行出错 trace ≥20%、明文密钥、未脱敏 PII、副作用工具无人工确认、安全评测 <80%）一票否决；
  满意度按 CSAT 的 Wilson 95% 下界计分；缺安全评测时安全分封顶 55；级联节省只作估算提示不计分。
  `PulseReport / PulseDimension / pulse / pulse_demo / demo_manifest` 已导出。
- CLI `alang pulse [--trace] [--fit] [--cascade] [--feedback] [--manifest] [--safety] [--slo-p95-ms]
  [--slo-error-rate] [--min-score 70] [--demo] [--gate] [--md] [--json]`；`--gate` 在非 `ready` 时退出 1。
- 埋点修复（`Agent.ask`）：token/成本/模型（`prompt_tokens/completion_tokens/total_tokens/cost/model`）
  写入 span attributes，`api_agent` 在 usage 补 `model`；被捕获成 `Answer(ERROR)` 的后端异常在 trace 中标为
  `ERROR` 并带 message（旧实现被上下文管理器标成 OK，导致 trace 错误率“假健康”）。
- 示例与报告：`examples/agent_manifest.json`、`examples/feedback_sample.json`、
  `scripts/run_pulse_demo_trace.py`、`reports/pulse_real_2026-12-20/`（真实 qwen-plus 24 次 trace +
  真实 216 次 fit + 真实 cascade；反馈/清单/安全测评为合成样例并明确标注）。真实 trace 0 错误、P50 772 ms、
  P95 8023 ms 超过 6000 ms 目标，Pulse 综合 94.4/100 仍给 `needs_work`（P1 未关闭）。
- 文档：[`docs/PULSE_CN.md`](docs/PULSE_CN.md)（六维口径、计分、放行逻辑、输入格式、边界与后续创想）。
- 测试：新增 `tests/smoke_v45.py`（六维、未测不猜分、P0 拦截、密钥/PII 不回显、Wilson 小样本、
  埋点修复、CLI 端到端与 `--gate` 退出码）。
- 踩坑库新增 8 条（本轮合计 23 条）：
  - Pulse 相关 4 条：`mean_hides_tail_latency`（均值掩盖尾延迟）、`observability_swallows_error`（埋点吞错误/成本未入 span 的“假健康”）、`unmeasured_scored_as_perfect`（未测维度当满分）、`secrets_pii_in_logs`（密钥/PII 落日志）；
  - `pass_at_1_illusion`：只跑一次高分，重复运行才看见抖动；
  - `cheap_unit_price_not_cost_per_success`：只比 token 单价，不算成功成本；
  - `skills_and_scaffold_missing`：只换更大模型，不测技能包与脚手架配置；
  - `router_without_validator`：没有可靠失败判定就做升级路由。
- 文档：[`docs/MODEL_FIT_CN.md`](docs/MODEL_FIT_CN.md)（原理、用法、参数、边界与延伸阅读）；
  新增理论文档 [`docs/MODEL_FIT_THEORY_CN.md`](docs/MODEL_FIT_THEORY_CN.md)（约束最优化、成功成本推导、
  `pass^k`、Wilson 区间与样本量、级联盈亏平衡不等式、边界反例与选型 SOP）。
- **真实模型首测**（2026-12-20）：`qwen-flash` / `qwen-plus` / `qwen3.8-max` × 裸跑/技能包，6 配置 × 12 题 × 3 次 = 216 次真实 API 调用（约 ¥0.588）；推荐 `qwen-plus（裸跑）`，通过率 100%、pass³ 100%、单次成功成本 ¥0.000197，较旗舰省 96.96%。题集、复现脚本与报告见 `data/model_fit_real_suite.json`、`scripts/run_model_fit_real.py`、`reports/model_fit_real_2026-12-20/`。`qwen-flash` 挂技能包从 75.0%→88.9%（+13.9pp）但仍未过 90% 门禁；`qwen-plus` 已过线后再挂技能包成本 +76% 无质量增益。
- **多厂商实测**（2026-12-20，`--config`）：Qwen / DeepSeek-V4.1-Flash / 智谱 GLM-5.4 / Kimi-K3.1-Pro / 旗舰共 6 个裸模型 × 12 题 × 3 次 = 216 次调用（约 ¥0.946）。`qwen-plus（裸跑）` 100% 通过、pass³ 100%、单次成功成本 ¥0.000197，较旗舰省 97.1%；DeepSeek-V4.1-Flash 也 100% 通过且过成本门禁（¥0.000512/次成功）可做备选；GLM-5.4 / Kimi-K3.1-Pro / 旗舰均 100% 但成功成本超 ¥0.001 门禁；`qwen-flash` 80.6%、pass³ 75.0%，失败定位到 `logic_truth`、`finance_return` 与 `math_discount` 抖动。报告见 `reports/model_fit_multivendor_2026-12-20/`；Doubao/火山方舟因未确认可用 Key/入口未测，报告中明确标注。
- **`api_agent` 真实接入修复与增强**：修复 `urllib.request` 别名误用导致真实调用必报 `AttributeError`；新增真实往返 `latency_ms`、按 `PRICING` 或显式 `price=(输入,输出)` 自动写 `usage["cost"]`（未知价格不猜 0）、`max_tokens` 参数、JSON 对象回答自动解析 `raw` 供 `json_field` 断言。`PRICING` 新增 `qwen-flash`、`qwen-plus`、`qwen3.8-max(-0902)` 百炼标准价。

### 测试

- 新增 `tests/smoke_v43.py`：覆盖指标口径（10/12 通过、pass³=3/4、抖动 1/4）、推荐与月节省、
  断言门禁、缺成本诚实处理、多轮/自定义 checks 拒绝、路由预览、`alang fit` CLI 与 `--gate` 退出码；
  追加 Wilson 区间、失败题定位、样本量提醒、`--config` 多模型批量调用与明文密钥拒绝回归。
- 全量 44 个 `tests/smoke_*.py` 通过（含 `smoke_v44` cascade、`smoke_v45` pulse）；`smoke_v32` 接口冻结检查通过（仅新增导出与子命令）。

---

## 0.19.10 — 2026-12-19

**主题：从「打分」到「可执行的优化建议」。** 在接口冻结线内补齐六块能力：断言阶梯与跨厂商横评、
知识库调参 `tune`、架构与产品评审 `review`、真实项目踩坑库 `lessons`、可观测性体检 `observe`，
以及配套修复与测试。

### 新增

- `verify` 子命令 + `alang.verify` 模块：**断言阶梯 L0–L5**。`assertions` 回答"这套断言
  能不能宣称质量"，`verify` 回答"它相当于第几级、这一级抓得住什么"。
  `python -m alang verify` 打印七行审计表（L0–L5 + 逐题 PI 的 MS / Det / RV / max / calib），
  约 5 秒，零网络、零模型调用；`--expect '{"citation_contains":"doc#7"}'` 把一套断言映射到阶梯；
  `--json out.json` 落盘给 CI。数字与论文表 4 逐位对齐（L1 满分 100.00、逐题 87.05 / 98.69）。
- `alang.verify.level_of(expect)`：把断言翻译成阶梯位置并给出理由（空断言 L0、只判
  `decision`/`no_error` L1、有内容无出处 L3、指到具体文档 L4、可执行复核 L5），
  同时回显 `assertions` 的档位与封顶分，两套口径不打架。
- `alang.verify.pass_only_score(p)`：论文表 5 的 `S = 100p`，**没有 20 点常数、没有延迟项、
  也没有错误率二次惩罚**；Flaky 的 0.72 直接对应 72.00。旧参数 `e` 仅为兼容保留。
- `alang leaderboard --pass-only`：同一批结果再排一遍 pass-only 榜，逐行标出与 A-Lang 榜的
  名次差（↑2 / ↓1）。默认关闭，不改既有输出；两列口径不同，输出里明写不可直接比大小。
- `alang pipeline --require-level L0..L5`：**阶梯门禁**。默认压测断言是 `{"no_error": true}`
  （L1），所以"总分 0.8"证明不了答得对；门禁低于要求级别一律退出码 1，并在报告里写明
  当前级别、判定依据、目标级别。`--ladder-audit` 追加该级的 MS/Det/RV（约 5 秒）。
  新参数 `--expect` 把断言传进压测段，`run_pipeline(expect=...)` 为仅关键字带默认值。
- `tools/xvendor.py`：**跨厂商横评**，同一套 L0–L5 打到多家真实模型；离线
  `--from-results tools/data/xvendor_paper.json` 复算论文附录 H 的 8 个模型
  （912 次调用、τ=0.643、精确双侧 p=0.031、5/28 反转、掉落 15.35–29.39），
  在线模式只用标准库、逐模型隔离失败。真实两模型冒烟（qwen-flash / qwen-max，
  38 题 × 1 次 = 76 次调用）：L1 94.74 / 78.95 → L5 44.74 / 42.11。
- 真实 6 模型运行（`tools/data/xvendor_run_qwen6_2026-12-12.json`，684 次调用、约 40 分钟）：
  L1→L5 全部正掉落 37.72–49.12 分；L1 第 1 的 qwen-flash 到 L5 第 3、L1 并列第 4.5 的
  qwen-plus 到 L5 第 1；Kendall τ-b=0.072（精确双侧 p=1.000，6/15 反转）。
  统计口径同时改成 τ-b + 并列平均名次：L1 有两组同分，按"无并列"算会把名次和 τ 一起算歪。
- `tools/xvendor.py` 每完成一个模型就落一次盘（`partial: true`）：684 次调用跑到一半断网，
  不该整批作废；429/5xx 退避重试，400/401/402 立即失败。
- `pipeline --cap-score`：总分按断言强度封顶（weak 72 / medium 88 / none 55），
  与排行榜同口径。默认关闭——封顶会让历史分数不可比，必须显式开启；开启后报告与
  JSON 里保留 `raw_overall_score`，写明「原始 100.0 → 72.0」。
- CI（`.github/workflows/test.yml`）新增两道检查：阶梯审计（L1 断言过 L4 门禁必须失败、
  weak 断言总分必须被封到 72）与跨厂商离线复算（τ / p 与论文一致）。
- `tests/smoke_v35.py`：14 条断言钉死阶梯数字、金标全通过、四级映射与 pass-only 口径。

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
- **`alang tune` 调参扫描 + 优化建议（评测只是手段，建议才是交付物）**：新模块 `alang/tune.py`
  （纯标准库、确定性、库模块无 print）。`sweep_chunking()` 扫「切片策略 × 块大小 × 重叠」
  （fixed / recursive / sentence / parent_child / ontology，逐行给块数、平均块长、句尾完整性、
  recall@k、precision、MRR、平均上下文（≈token 成本）、耗时）；`sweep_vector_dims()` 扫向量维度
  （召回 / MRR / 平均与 p95 延迟 / float32 内存估算 / 建索引耗时，内存随维度严格线性）；
  `recommend_chunking()` / `recommend_dim()` 在召回/MRR 容差内取最省配置；`advise()` 输出
  P0/P1/P2 建议（低召回→加 top_k/本体论术语/RRF；同召回上下文省 1.5× 以上→换配置；
  低维持平→降维省内存与延迟；overlap 零增益、fixed 句尾完整性低、召回饱和各有对应建议）。
  CLI：`alang tune [--docs F] [--queries F] [--strategies ...] [--sizes ...] [--dims ...] [--k N]
  [--repeats N] [--md F] [--json F]`；查询集文件支持 JSON 列表 / JSONL / `问题\t标准片段`；
  缺省用内置 `KB_DOCS` / `KB_QUERIES`。默认 ngram hashing 向量作确定性基线，传
  `embed_fn=make_embedding("api", ...)` 可扫真实 embedding 的维度曲线。
  NL 新动作 `tune`（「帮我做知识库调优并给出优化建议」→ `tune_kb`），
  顶层导出 `tune_kb / sweep_chunking / sweep_vector_dims / TuneReport / SweepRow / DimRow / Advice`；
  新增 `tests/smoke_v38.py`（30 条断言覆盖两种扫描、推荐容差、P0 不误报、Markdown/JSON、CLI、NL），
  `tests/smoke_v16.py` 同步更新「语言侧多余动作」断言为 `["algos", "tune", "review"]`。
- **`alang review` 智能体架构与产品评审（Architect：评测只是起点，报告要给「该长成什么样」）**：
  新模块 `alang/architect.py`，内置三张知识库——**13 个业务领域**（12 垂直 + 通用兜底：财务核验/
  客服/知识问答/产业研究/编程/数据分析/销售 CRM/教育/医疗分诊/法务/内容营销/运维自动化/通用，
  各带默认画像、首选架构、领域 KPI、必备控制、常见坑、评测重点）、**9 种架构模式**
  （单提示词 / 确定性工作流 / 路由+技能 / RAG 问答 / 单智能体工具循环 / 规划-执行 /
  主管+专家多智能体 / 辩论交叉复核 / 分层多智能体，各带理想任务画像、成本时延、适用与禁用条件、
  必备控制、失败模式）、**9 个评测维度**（任务完成度 / 工具调用 / 编排流程 / 知识与检索 /
  稳定性 / 安全合规 / 成本时效 / 多体协作 / 产品体验，各带指标与对应 A-Lang 工具）。
  评审流程：`task_traits()` 把领域基础画像 + 工具数/知识库/记忆/时延预算 + 自由文本关键词融成
  8 轴 0~1 任务画像 → `rank_patterns()` 对 9 种架构打分排名 → `review_agent()` 给出结论：
  **匹配 / 过度设计 / 架构偏轻 / 可选更优** + 迁移路径（如「财报核验 4 专家多智能体 → 确定性工作流」：
  规则复算下沉、每个判断节点一次模型调用、逐条引用、人工复核闸门，并说明 2~5 倍调用开销与
  收回单链路后 50%~80% 调用节省）+ 分层建议 P0/P1/P2（架构 / 技术：工具契约、知识库 tune、
  确定性校验、多轮记忆 / 业务：人工闸门、可复核性 / 产品：定位、目标用户、产品节奏、
  信任与解释、成本体验、商业模式、领域风险 / 评测：评测集、多体协作、RAG 评测）+
  下一步评测命令清单 + 领域硬指标与必备控制；`AgentReview.to_markdown()` 九节报告、
  `to_dict()` 可 JSON 落盘。CLI：`alang review --preset ... | --profile f.json | --domain ...
  --pattern ... --purpose ... --tools N --agents N --checks N --kb --memory --hitl --md --json`，
  `--list domains|patterns|axes` 浏览知识库。NL 新动作 `review`（「帮我评审这个多智能体财报核验
  智能体的架构」→ `review_agent`，领域/架构关键词自动猜测兜底）。顶层导出
  `review_agent / build_profile / SystemProfile / AgentReview / ReviewItem / task_traits /
  rank_patterns / migration_steps / DOMAINS / PATTERNS / EVAL_AXES / PRESETS / list_*`；
  新增 `tests/smoke_v39.py`（50+ 断言覆盖知识库完整性、过度设计/匹配/偏轻三种判定、
  技术/产品/业务/评测四层建议、产品就绪度扣分公式、Markdown 八节、CLI、NL），
  `tests/smoke_v16.py` 断言同步为 `["algos", "tune", "review"]`。
- **真实项目踩坑案例库（Lessons）+ 规则/模型/工具分层（`alang/lessons.py`）**：
  把 D 盘真实做过的项目（衡鉴·金析财报核验、FDE 产业研究专家团、小浣熊专家团真机实测）
  踩过的坑做成 11 条可复用、可对照的 `Lesson`（症状关键词 / 表现 / 根因 / 做法 / 验收 / 反坑）：
  `role_drift` 多智能体职责漂移、`rule_overload` 确定性规则过载模型只剩填空、
  `number_from_model` 无来源数字与口径漂移、`intent_taxonomy_mismatch` 通用意图模型标签空间
  不对（0.6B 迁移到财报 24 条 holdout 仅 70.8%）、`multi_agent_timeout` 多子任务收口/超时、
  `human_gate` 人工发布权、`progressive_disclosure` 渐进披露、`doc_impl_drift` 文档口径漂移、
  `eval_gaming` 自评口径夸大、`single_entry_first` 先单入口后专家团、`eval_sets_and_honesty`
  缺数据/拒答当一等公民。另有 5 层分工 `RULE_MODEL_LAYERS`（safety → computation → judgment →
  verification → presentation）：规则只负责「不能做什么」、工具负责「算得对不对」、模型负责
  「用户想做什么与怎么判断」，每层带反模式。`match_lessons(profile, limit=6)` 按
  **症状词命中(3) > 同领域高发(2) > 同架构相关(1)** 排序且结果确定；`review_agent()` 自动挂入
  `lessons` 并新增 Markdown 第九节「真实项目踩坑对照」+ P1「真实踩坑」聚合条目；
  `SystemProfile` 新增 `symptoms` 与 `rule_count`（≥30 条手写规则触发 P1「规则负荷」）、
  新预设 `fin_drift_case`。CLI：`--list lessons|layers`、`--symptoms`、`--rules`；
  NL 的 review 关键词补「职责漂移 / 规则过载 / 踩坑」并把原句带入描述参与匹配。
  新增 `tests/smoke_v40.py`（覆盖库完整性、匹配权重/limit/确定性、评审集成与产品分公式、
  CLI、NL）；`tests/smoke_v39.py` 同步第九节标题。
- **可观测性体检 `alang observe`（`alang/observe.py`）：trace 进来 → 慢在哪/错在哪/钱花在哪/还缺什么**：
  读取 `trace.py` 落盘的 JSONL（兼容 OTel 风格：`start_time_unix_nano`、`status_code`、
  attributes key-value 列表；也接受 JSON 数组、内存 `list[dict]`、`Span` 对象）。输出先给
  人话结论（healthy/degraded/failing/empty + 可观测性成熟度 X/100 + SLO 是否达标），再给：
  ① 延迟：span P50/P90/P95/P99、trace 端到端延迟与吞吐、最慢 span、自身耗时归因
  （总耗时 − 直接子 span 耗时，注明并行时低估）、每条 trace 的关键路径；
  ② 失败：按「span 名 + 错误签名」归一（数字/哈希替换为 N/#）的失败聚类、根因候选
  （最深且最早失败的叶子 span）、同一 trace 同名 span 重复 ≥ 阈值的循环告警；
  ③ 成本：token/成本合计并按模型与环节归因（没有记录就明说缺这一层，不编数字）；
  ④ 7 维成熟度评分：关联完整性 / 链路完整性 / 错误可见性 / 延迟可诊断 / 成本可见性 /
  失败可归因 / 容量披露（权重 20/15/20/15/10/10/10），输出 P0/P1/P2 可执行建议并复用
  `architect.ReviewItem`；⑤ 健壮性：空输入、坏行/非对象、缺 trace_id/span_id、孤立 span、
  重复 span_id、负耗时、未结束 span 全部计数披露并转成对应建议，不崩溃；非法 source 类型
  抛 TypeError。CLI：`alang observe --demo | --trace f.jsonl [--name --top --loop-threshold
  --slo-p95-ms --slo-error-rate --md --json]`；无参数/文件不存在/写盘失败均友好报错退出 2。
  NL 新动作 `observe`（「分析 trace 的可观测性」「用演示 trace 分析可观测性」→ `observe`，
  自动从话语里找 `.jsonl/.json` 路径），`alang review` 的评测清单与 efficiency 维度接入
  `alang observe`。顺带修复 `parse_intent` 启发式兜底丢失原始话语（`it.raw` 现在始终含
  `text`，review 症状匹配与 observe 路径提取都依赖它），并为 `alang review` 的画像读取/
  未知架构/写盘失败补上友好报错退出 2（不再抛 traceback）。顶层导出
  `observe / ObserveReport / demo_trace`；新增 `tests/smoke_v41.py`，`tests/smoke_v16.py`
  动作空间断言同步为 `["algos", "tune", "review", "observe"]`。

### 修复（代码审查轮：observe 判定口径、显示精度与跨线程 trace 上下文）

- `alang/observe.py` 重复调用判定改为只认父子关系：同一父节点下同名子 span 达到阈值，
  或父子链上同名 nested 才报循环，并新增 `reason` 字段区分「同一父节点下重复调用」与
  「父子链上重复（疑似递归循环）」。压测批次里并列的 `agent.ask` 不再被误报为循环。
- 延迟与窗口显示修复：新增 `_fmt_ms`（<1 ms 三位小数、<100 ms 一位小数、其余取整），
  亚毫秒 span 不再显示成 `0.0 ms`；观测窗口改用 `%.3f 秒`，几十毫秒的窗口不再显示成
  `0.0 秒`（吞吐量却非零的自相矛盾）。
- `TraceRecorder.bind(trace_id, parent_id)`：让子线程/子任务继承父 span 的 trace 上下文；
  `alang press` 的线程池 worker 把每次 `agent.ask` span 挂到 press 根 span 下并共享
  trace_id，`alang observe` 能看到「压测批次 → N 次请求」的层级与关键路径。
  `tests/smoke_v41.py` 新增回归断言（真实 press trace、并列根 span 不误报、短窗口显示）。

### 修复

- 社区封闭测试报告（对 PyPI `alang-dsl 0.18.4` 的 208 项检查）三条 finding 逐条复核并收口：
  **F1** `OntologyChunker.ontology_terms` 给空表默认值，`chunk(text,"ontology")` /
  `eval_chunking(..., chunkers=["ontology"])` 不再缺参崩溃，`eval_chunking(..., ontology_terms=[...])`
  可透传术语表（`alang serve` 的 chunking 入口同样接受 `ontology_terms`）；
  **F2** stock 安装下裸框架名报错里直接给出 `register(name, spec)` 指引与示例，README 示例先
  `register` 再 `run`；**F3** `alp spec` 在规范真缺失时退出码 1（规范本身自 0.19.9 起随 wheel 发布，
  新建 wheel 实测含 `alang/specs/{ALP,AER}_SPEC.md`）。新增 `tests/smoke_v37.py` 钉死三条，
  并覆盖 `ladder._recompute` 改受限 AST 求值后的数值等价与防注入。
- `tools/wechat_export.py` 表格解析加固：支持行内代码中的 `|`（如 `` `a|b` ``）与
  转义竖线 `\|`，不再误切列；`tests/smoke_v42.py` 增加回归断言。
- `virtual_env().qr()` 未安装可选依赖 `qrcode` 时改为返回纯文本占位文件的真实路径
  （说明写入 `env.qr_note`），不再把提示语拼进路径导致 `Path(env.qr())` 打不开；
  `tests/smoke_v03.py` 同时覆盖 PNG 与文本降级两条路径。
- 代码质量自检一度回落到 `alang` 73.65(C) / `tools` 60.00(D)（默认 `python -m alang quality`
  只有 54.35 D）：`_chk_citation_supports` 分支 19>18、`alang/verify/` 1 error + 8 warning、
  `tools/` 2 error + 36 warning。本轮按语义重构清零：`_chk_citation_supports` 拆 `_supports_params`；
  `run_audit` 抽 `_one_rep`/`_tally`（重构前后 `run_audit(reps=3)` 输出逐字节一致）；
  `ladder.check` 拆 `_verify_l3`/`_verify_l5`；`_recompute` 去掉 `eval()` 改受限 AST 求值；
  `zoo_dashboard.py` 的内嵌 HTML 模板拆成 `tools/zoo_dashboard.html`；`suite_gate.py` 的 `main`
  拆成 `_declared_vs_judged`/`_empty_pass`/`_contract_violations`/`_latency_issues`/`_report`；
  删 `release_gate.py`、`xvendor.py` 各 1 个未用导入。`python -m alang quality` 现为
  53 个文件 / 18190 行 / 94.35(A) / error=0 warning=0 / info=42（`suite_gate_selftest` 仍全过）。
- 过时冒烟断言对齐现状：`smoke_v25` 规则客服（检索型）现在对知识库外问题也拒答；
  `smoke_v26` 动物园已从 24 体扩到 30 体，改为「至少 24 体」。
- 阶梯嵌套：`L3` 现在先过 `L2` 的主题词检查，再查金标事实。以前 `L3` 可以绕过 `L2`，
  出现“L3 过、L2 不过”的反例，和论文 Table 1 “每一级包含所有更低级的检查”冲突；
  `tests/test_verify_ladder.py::test_l3_contains_l2` 已钉住。表 4 的 MS/Det/RV 不变。
- `docs/VERIFY_LADDER.md` 的 MS / RV 定义写反了：MS 不是“存活率、越低越好”，而是
  “10 只缺陷体里至少被一题抓住的比例、越高越好”；RV 不是 Spearman 相关，而是
  “缺陷体被排到校准体之后的比例”。已按 `audit.py` 与论文 Table 3 的 caption 改正。
- `pyproject.toml` 作者邮箱从弃用的 Gmail 改为 `3286218437@qq.com`。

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
