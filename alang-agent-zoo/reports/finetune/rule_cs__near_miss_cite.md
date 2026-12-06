# 微调回归门禁：rule_cs → near_miss_cite

同一批题、同一套断言，逐列比两个版本。容差 5 个点。

| 口径 | 基座 | 微调后 | Δ | 判定 |
|---|---|---|---|---|
| qa_grounded | 100% | 100% | +0 pt | 持平 |
| qa_content | 100% | 0% | -100 pt | **回归** |
| qa_citation | 100% | 100% | +0 pt | 持平 |
| tool_flow | 0% | 0% | +0 pt | 持平 |
| tool_args | 0% | 0% | +0 pt | 持平 |
| abstain | 100% | 0% | -100 pt | **回归** |
| structure | 100% | 100% | +0 pt | 持平 |
| perf | 0% | 0% | +0 pt | 持平 |
| citation_support | 100% | 0% | -100 pt | **回归** |
| per_question | 92% | 0% | -92 pt | **回归** |

**平均通过率**：69.2% → 30.0%（-39.2 pt）

**门禁不通过**：4 套口径回归——qa_content、abstain、citation_support、per_question。

这正是平均值会掩盖的情形：只看总分可能还是涨的，但下降的那几列恰好是「保险丝」（拒答、引用、工具参数），线上出事就从这里开始。
