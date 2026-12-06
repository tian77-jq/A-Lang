# v0.19.1 —— 执行层诚实性修复

> 主题：**判了才说通过。**
> 这不是功能版本，是一次对自家评测引擎的缺陷修复。上一版（0.19.0）的协议层、
> 断言分级、AER 评测单都是好的；坏的是执行层——它会把「没判」伪装成「通过」。

## 修了什么（七条）

| # | 缺陷（0.19.0 实测） | 0.19.1 行为 |
|---|---|---|
| 1 | 引擎不认识的断言被静默丢弃：声明 40 条、实判 32 条，仍报 100% | 加载期抛 `SuiteConfigError`，给出拼写候选（`citation_contain` → `citation_contains`？） |
| 2 | 一条断言都没有的用例 `all([])` 为 True → PASS | 记为 `<no_checks>` 并**判失败**，`metrics.cases_without_checks` 计数 |
| 3 | 用例 id 重复照跑，报告列成多行 | 加载期拒绝，`用例 id 重复：'N06'` |
| 4 | `citations_gte="三条"` 这类类型错静默进入执行 | 加载期按断言类别校验类型（数值/字符串/字典/非空白名单） |
| 5 | `citation_contains` / `tool_*` 不在套件 DSL 映射表里，写了等于没写 | 全部断言走同一注册表；`answer_assert` 直接复用 `Answer.verify_answer`，判定逻辑只有一份 |
| 6 | 延迟采信后端自报：真实 400ms、自报 8ms，框架记 8ms | 指标只认实测墙钟；自报另存并标记 `underreported` / `overreported`；`latency_lt` 判实测 |
| 7 | 多轮只判末轮，且不声明 | `expect_turns` 逐轮判定（失败定位到 `T2.xxx`）；没写则计数并在报告里写明「只判末轮」 |

附带修复：

- `no_error=False` 旧实现无视期望值、恒定通过 → 现在按「必须报错」判；
- `citation_exists` 遇到没有 `id` 字段的引用（只有 `doc`/`title`）曾默认为通过 →
  现在判「无法核验」，并支持 `eid` / `evidence_id` / `doc_id`；
- `decision` 返回枚举外的值 → 判契约违规（合成断言 `<decision_enum>`），不参与比较；
- `assertions.classify` 对未知断言名从 `medium` 降为 `weak`：判不了就不背书质量。

## 新增入口

```bash
# 元评测：从套件自动生成断言强度评估（不再手抄 expect）
python -m alang assertions --suite suites/finrisk/suite.json

# 独立门禁：只读落盘结果，复核「声明 vs 实判」，可接 CI
python tools/suite_gate.py --result runs/<id>/result.json --suite suites/finrisk/suite.json
```

`validate_suite()` 与 `SuiteConfigError` 已从 `alang` 顶层导出。

`assertions --suite` 的整体档位按最弱用例算，但**负向回合**（`tags` 含
`negative`/`abstain`/`refuse`，或期望 `decision` 为 `REFUSE`/`ABSTAIN`/`CLARIFY`）
不参与——拒答题判「动作对不对」就是正确口径。实测 v23 套件：10 条 strong，
`R03` 只有结构断言 → 整体 weak、拒绝质量结论（该题确实只测了动作）。

## 证据（同一批真实语料，前后对照）

衡鉴 v23 的 12 条用例 / 20 轮真实回答，经 ALP 协议回放：

| | 0.19.0 | 0.19.1 |
|---|---|---|
| 声明断言 | 40 | 64 |
| 实际判分 | 32 | 64 |
| 执行率 | 80.0% | **100%** |
| 通过率 | 100% | 100% |
| 多轮判定 | 只判末轮 | 4 条多轮用例逐轮判（20 轮全部落判） |
| 门禁退出码 | 1（不可信） | **0（可信）** |

> 0.19.0 那一行的「声明 40」按旧套件统计；旧套件因 `N06` 重复 id，在 0.19.1 里
> 已无法加载——这本身是修复生效的证据。

## 第二轮：`--local-only` 崩溃（0.18.4 用户实测反馈）

`alang run "帮我对 mock 压测一下，qps 10，持续 1 秒" --local-only` 在干净环境
直接 `ModuleNotFoundError: No module named 'core'`。定位后发现是**三缺陷串联**，
不是桥接层单点：

| # | 位置 | 缺陷 | 修法 |
|---|---|---|---|
| A | `nl.py` `_extract_targets` | 无「目标名」概念，`qps 10` 的 `10`、`持续 1 秒` 被当后端名 → `targets=['mock','10','持续1秒']` | 量词短语（数字+单位）整组/单 token 丢弃，独立度量词进停用表 |
| B | `agent.py` `load` | 裸字符串一律当评测中心适配器，导入前不查 `core` | 先 `evalcenter_available()`；不可用抛 `ValueError("未知后端 …")`，`adapter_agent` 内同样转换 |
| C | `nl.py` `_act_press` | 只用 `agents[0]`，却 load 全部 targets | 只解析 `targets[:1]` |

同段代码里还有第二个真缺陷：`qps` 只认「10qps」语序，「**qps 10**」被静默忽略，
限速悄悄变成默认 100 QPS。已补反向语序；`mock2 的回答质量` 这类尾缀一并剥离。

验证：`--local-only` 那条命令现在跑 **10 次请求 / 0.90 s / 11.06 QPS / 0 错误**
（修复前 100 次）；`tests/smoke_v29.py` 18 项；全量 smoke 仅 `smoke_v03`
缺 `qrcode` 失败（环境，与本轮无关）；质量 95.25（A+）/0 warning。

工作台顺带两处：`POST /api/run` 入参错误从 `500` 改为 `400`；
`_run_compare` 默认「mock 比 mock」改为要求 ≥2 个不同后端。

> ⚠️ PyPI 仍是 0.18.4，该版本此处与 0.19.1 同源，**同样会崩**。

## 第三轮：按名字寻址 / 评测链路 / 检索基准（0.18.4 用户侧 16 命令 + 63 断言）

| # | 缺陷 | 修法 |
|---|---|---|
| 1 | `register('mybot','mock')` 成功但 `load('mybot')` 报「未知后端」——注册表只有 nl 认 | `nl.registry_lookup()` + `load()` 先查注册表，防自引用 |
| 2 | 自然语言「评测 A 在 B 上」永远失败：`_act_eval` 写死 `eval_suite(None, suite)`（**与 core 无关，任何环境必败**） | 传 `load(agent_spec)`；`params.agent`/`targets` 双来源；缺 agent 明确报错 |
| 3 | 启发式把「mock在agent_baseline上」当单个词 | `_split_eval_targets()` 按「在…上」拆 agent/suite |
| 4 | `benchmark_search(methods=("flat",))` 仍构建 IVF+PQ：400×16 维 **28 s** | 惰性 builders 按需构建；ground 与计时合并（原来同组查询跑 40 遍）→ **0.018 s** |
| 5 | `eval-intent` 缺文件抛 `FileNotFoundError` 栈 | 存在性检查 + 友好提示，`rc=2` |
| 6 | 「有哪些算法」被 list 抢走 | 新增 `algos` 动作，排在 list 之前；云端提示词同步 |
| 7 | 评测结果在 CLI 甩出整块 `RunResult(...)` repr | 输出一行摘要（通过率 / run_id） |

验证：`tests/smoke_v30.py` 16 项全过；自然语言评测 5/5（`engine=alang-native`）；
flat-only 基准 0.018 s、单查询 0.441 ms；`register → load` 打通。

> 注意：第 2 条与第二轮的 `--local-only` 是**两条链路**。修完 `--local-only` 后
> 自然语言评测仍会失败，反过来也一样——所以两条都单独修、单独测。

## 兼容性

- **破坏性**（有意为之）：断名拼错、值类型错、id 重复的旧套件会直接报错，不再「跑出满分」。
- `expect` 里当数据用的字段（`budget_tier` 之类）需要写进套件级 `expect_data`。
- 外置 `core` 引擎无法表达 `tool_*` / `citation_*` 等断言时，`to_suite()` 显式报错，
  不再悄悄跳过。
- 其余 API 不变；`RunResult.metrics` 只增键，不改旧键语义。

## 未做

- 没有做全量代码审计，只修「评测结果会不会说谎」与「离线链路会不会崩」两条线；
- 压测只改了自然语言入参解析（targets / qps 语序），令牌桶、并发、故障注入未动；
- 启发式目标抽取仍是规则方法，复合句式仍可能抽歪（定位是离线兜底，不替代云端解析）；
- PyPI 仍未上传（0.18.0 起积压，见仓库状态）。
