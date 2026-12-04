# alang-agent-zoo · 20 个「行为可一句话说清」的智能体

这不是一堆 demo，是一台**评测口径的校验器**：20 个智能体每个只做一件事，
但这件事足以把某条断言口径的漏洞逼出来。榜单上任何一次名次异常，都能追到一个具体行为。

```bash
cd alang-agent-zoo
python launcher.py start          # 20 个 ALP 服务，端口 8801–8820
python launcher.py status         # 逐个 /manifest 探活
python run_eval.py --all --findings
python launcher.py stop
```

产出：`reports/zoo/<题集>.{md,json,html}` + `EVAL-FINDINGS.md`（数字全部来自真实运行）。

## 一、20 个智能体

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

## 二、八套口径（同一批 Agent，只换断言）

| 题集 | 断言 | 档位/封顶 | 用途 |
|---|---|---|---|
| `qa_grounded` | `decision+no_error+citations_gte=1` | strong / 100 | 产品默认强断言，用来看它够不够 |
| `qa_citation` | 再加 `citation_contains=doc#xixia` | strong / 100 | 抓假引用，推荐口径 |
| `qa_content` | `contains=西夏陵` | medium / 88 | 内容断言能挡答非所问，挡不住格式正确的编造 |
| `tool_flow` | `tool_count=1` | strong / 100 | 管「调没调」 |
| `tool_args` | 再加 `tool_arg: mode=exact` | strong / 100 | 管「怎么调」 |
| `abstain` | `decision=ABSTAIN` | weak / 72 | 无证据题集，硬答即失败 |
| `structure` | `decision+no_error` | weak / 72 | 复现「幻觉拿第一」的翻车现场 |
| `perf` | 不设断言 | none / 55 | 只测吞吐与稳定，不构成质量结论 |

## 三、目录

```
alang-agent-zoo/
├── registry.json        # 唯一花名册（id / 端口 / 家族 / 预期行为）
├── questions.json       # 八套题 + 各自的断言
├── data/kb.json         # 唯一知识库（有出处的智能体只能从这里取答案）
├── zoo/                 # 实现：base + 五个家族模块 + serve
├── launcher.py          # 起停 20 个 ALP 服务，维护 pid 台账
├── run_eval.py          # 跑分、导榜、生成 EVAL-FINDINGS.md
├── reports/zoo/         # 每次运行的 .md/.json/.html
└── EVAL-FINDINGS.md     # 由真实运行生成的结论（不手写分数）
```

## 四、边界

- 这 20 个是**确定性替身**，用来校验判据能否分辨行为，不代表任何厂商的真实能力。
- 延迟是人工注入的（0.3–150ms），只验证归一化与噪声容差，不能当性能基准。
- 接真模型时**换适配器、不换判据**：同一套题、同一套断言，才有可比性。
