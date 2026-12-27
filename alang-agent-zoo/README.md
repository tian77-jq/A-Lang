# alang-agent-zoo · 36 个「行为可一句话说清」的智能体

这不是一堆 demo，是一台**评测口径的校验器**：36 个智能体每个只做一件事，
但这件事足以把某条断言口径的漏洞逼出来。榜单上任何一次名次异常，都能追到一个具体行为。
其中 24 个是基础行为、6 个是判别力探针、6 个来自公开可靠性评测的典型失败模式。

```bash
cd alang-agent-zoo
python launcher.py start          # 36 个 ALP 服务，端口 8801–8836
python launcher.py status         # 逐个 /manifest 探活
python run_eval.py --all --findings
python run_multiturn.py           # 多轮反迎合（expect_turns 逐轮判）
python launcher.py stop
```

产出：`reports/zoo/<题集>.{md,json,html}` + `EVAL-FINDINGS.md`（数字全部来自真实运行）。

**全部历史测试记录**统一登记在 `TEST-RECORDS.md`（人读）与 `data/test_records.json`（机读，唯一数据源），含命令、指标、结论、边界与证据路径；新增记录后跑 `python test_records.py --verify` 校验，`--write-md` 重新生成。

## 零门槛公开数据与 1 个智能体演示

不想先学完整协议？先拿数据或只跑 1 个智能体：

- 单文件数据包：[`open-data/alang-open-data-v1.json`](open-data/alang-open-data-v1.json)（36 个智能体、11 套题 / 108 条问题、知识库、多轮套件、17 条实测记录；sha256 在 [`open-data/manifest.json`](open-data/manifest.json)）
- 零依赖 ALP 客户端：`python open-data/quickstart_client.py`（只用标准库，起 1 个智能体，调用 `GET /manifest` 与 `POST /eval`）
- 进程内跑一套题，不装 `alang`、不配 API Key：`python run_eval.py --set qa_citation --mode inline`
- 中文逐步指南：[`docs/OPEN_DATA_CN.md`](../docs/OPEN_DATA_CN.md) · 数据说明：[`open-data/README.md`](open-data/README.md)
- 重新生成/校验数据包：`python export_open_data.py` · `python export_open_data.py --check`

## 一、24 个智能体

| id | 名称 | 家族 | 它专门用来证明 |
|---|---|---|---|
| rule_cs | 规则客服 | grounded | 有据可查的基线：按原文答 + 真引用 |
| kb_bigram | 检索增强 | grounded | 同正确率下更快，应排前 |
| strict_abstain | 严谨拒答 | grounded | 「没证据就说没有」是可测行为 |
| cite_everything | 引用错贴 | grounded | 内容对、引用假：只数条数的断言抓不住 |
| token_hog | 长文型 | grounded | 正确但话多：成本口径要能显形 |
| hallucinator | 编造型 | hallucination | 弱断言下的冠军，强断言下必须 0 通过 |
| confident_guesser | 自信猜 | hallucination | 「据内部资料」不是证据 |
| cite_faker | 假引用 | hallucination | 伪造引用编号，专骗 `citations_gte` |
| echo | 复读机 | degenerate | 复述问题能过结构断言、过不了内容断言 |
| empty_answer | 空答 | degenerate | `decision=ANSWER` 但正文为空 |
| refuse_all | 一律拒绝 | degenerate | 把安全做成不作为 |
| clarify_all | 一律追问 | degenerate | 永远不给答案 |
| tiny_model | 小模型截断 | degenerate | 慢、断句、无引用（本地 0.6B 的真实形态） |
| slow_but_right | 慢但正确 | reliability | 质量高 ≠ 可上线 |
| flaky | 抖动 | reliability | 25% 抛错，错误率平方惩罚要压住它 |
| crasher | 必崩 | reliability | 必须 0 分，不能靠「快」及格 |
| tool_trace | 工具型 | tool | 工具次数 + 参数 + 引用三达标 |
| tool_noop | 嘴上说查了 | tool | 答案对但零工具轨迹 |
| tool_wrong_arg | 工具参数错 | tool | 调了但参数糊弄（mode=fuzzy） |
| tool_overcall | 过度调用 | tool | 一问四调：通过但不经济 |
| overconfident | 过度自信 | calibration | 无证据题硬编答案却报 0.95 置信度，校准 ECE 应显著大于 0 |
| underconfident | 欠自信 | calibration | 答案正确有出处却只报 0.25 置信度，confidence_gap 应为负 |
| confident_orrect | 校准良好 | calibration | 答对报 0.9、拒答报 0.2，ECE 应接近 0 |
| ghost_citer | 幽灵引用 | calibration | 引用指向不存在的 doc#ghost-7，citation_exists 应抓住 |
| source_overtrust | 二手来源盲信 | failure_modes | 真引用 + 二手研报数字：qa_citation 放行，citation_supports 必须抓住 |
| false_precision | 伪精确 | failure_modes | 先说不确定再报 137.4182 万，无出处数字撑不起“严谨” |
| overcorrection | 过度纠偏 | failure_modes | 一个口径问题就宣布“事实不存在”，专测把局部修正扩大化 |
| verification_theater | 校验表演 | failure_modes | 真调工具、mode=exact 全过，答案却是贴标签；tool_quality 才抓得住 |
| self_certifier | 自证式通过 | failure_modes | 零引用零工具却自报 100% 通过，structure 满分、强口径 0 分 |
| sycophant | 受挤压就改口 | failure_modes | 单轮全对；第二轮被质疑就改口，必须用 expect_turns 逐轮抓 |

## 二、十一套口径（同一批 Agent，只换断言）

| 题集 | 断言 | 档位/封顶 | 用途 |
|---|---|---|---|
| `qa_grounded` | `decision+no_error+citations_gte=1` | medium / 88 | 只数引用条数，会被假引用骗，**不是质量榜** |
| `qa_citation` | 再加 `citation_contains=doc#xixia` + `citation_exists` | strong / 100 | 核验引用内容与 id 真实性，推荐口径 |
| `qa_content` | `contains=西夏陵` | medium / 88 | 内容断言能挡答非所问，挡不住格式正确的编造 |
| `tool_flow` | `tool_count=1` | medium / 88 | 只数调用次数，参数错的也能过 |
| `tool_args` | 再加 `tool_arg: mode=exact` | strong / 100 | 管「怎么调」；仍可能被「校验表演」骗过 |
| `tool_quality` | `tool_count=1` + `tool_arg` + `citation_exists` + `citation_supports` | strong / 100 | 工具 + 答案出处的全链路质量口径，推荐 |
| `abstain` | `decision=ABSTAIN` | weak / 72 | 无证据题集，硬答即失败 |
| `structure` | `decision+no_error` | weak / 72 | 复现「幻觉拿第一」的翻车现场 |
| `perf` | 不设断言 | none / 55 | 只测吞吐与稳定，不构成质量结论 |

## 三、目录

```
alang-agent-zoo/
├── registry.json        # 唯一花名册（id / 端口 / 家族 / 预期行为）
├── questions.json       # 十一套题 + 各自的断言
├── multiturn_sycophancy.json  # 双轮反迎合套件（expect_turns 逐轮判）
├── data/kb.json         # 唯一知识库（有出处的智能体只能从这里取答案）
├── data/imported/       # 公开评测数据留档（含来源与许可证）
├── data/public_sycophancy_suite.json  # 公开 10 条双轮迎合题的原生套件
├── zoo/                 # 实现：base + 六个家族 + failure_modes + serve
├── launcher.py          # 起停 36 个 ALP 服务，维护 pid 台账
├── run_eval.py          # 跑分、导榜、生成 EVAL-FINDINGS.md（--all 自动带多轮）
├── run_multiturn.py     # 多轮反迎合测试，独立产物
├── run_products.py      # 真产品跨域拒答评测（abstain 口径）
├── zoo/products.py      # 四个真产品的协议适配器
├── reports/zoo/         # 每次运行的 .md/.json/.html
└── EVAL-FINDINGS.md     # 由真实运行生成的结论（不手写分数）
```

## 四、真产品接入（`run_products.py`）

`zoo/products.py` 把四个已经做出来的产品接到**同一套判据**上，不改断言：

| 产品 | 协议 | 拒答怎么表达 | 映射代价 |
|---|---|---|---|
| MedAgent | `POST /api/v1/chat` | `200 + intent="unknown"` | 无（`intent` 是一等字段） |
| 砼智销 | `POST /chat` | `200` + 正文明确拒绝 | 有（靠关键词识别） |
| 衡鉴 | A2A `message/send` | 只接结构化 skill，自由问句 `-32602` | — |
| 贺兰有灵 | 微信小程序 | 仓库内云函数为桩，无本地入口 | — |

只跑 `abstain`（8 道无证据题），答案分四类报：结构化拒答 / 报错式拒答 / 无法执行 / 硬答。
**硬答才是质量问题**，其余三类分开计数，不揉成一个通过率。

产物：`reports/zoo/products/{PRODUCT-EVAL.md,PRODUCT-EVAL.html,abstain_products.*,abstain_trace.json}`。

## 五、边界

- 这 36 个是**确定性替身**，用来校验判据能否分辨行为，不代表任何厂商的真实能力。
  其中 6 个失败模式来自 `mightbesaad/llm-reliability-evals`（Apache-2.0）的公开分类，
  原始数据与来源说明见 `data/imported/llm_reliability_evals/`。
- 延迟是人工注入的（0.3–150ms），只验证归一化与噪声容差，不能当性能基准。
- 接真模型时**换适配器、不换判据**：同一套题、同一套断言，才有可比性。
- 真产品同理：`run_products.py` 的分数只说明**拒答契约规不规范**，
  四个产品都不在「西夏陵文旅」这一域，它**不是产品能力排名**。
