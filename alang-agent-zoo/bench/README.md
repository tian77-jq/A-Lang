# bench —— 用公开基准的判分口径压 A-Lang

这个目录不是「更准的测试」，是**一份可复跑的对照**：把六个常见智能体基准的**判分方式**
搬到 A-Lang 的套件里，看这些断言到底能不能把好坏分开。

| 目录/文件 | 作用 |
|---|---|
| `suites/*.json` | 6 套 `suite/1` 用例（44 条），每套对应一种公开口径 |
| `llm_agent.py` | 把 DeepSeek 包成 ALP 服务，两种接线：`tool`（只给工具，逼它检索）/ `direct`（知识库塞进提示） |
| `run_bench.py` | 套件 × 智能体 全矩阵跑，落 `runs/<stamp>/<suite>/<agent>.json` |
| `build_report.py` | 从落盘结果重建 `matrix.json` + `REPORT.md` + `report.html`（中断可续，不用重跑） |

## 跑

```bash
python launcher.py start                          # 24 只动物园智能体（8801-8824）
python bench/llm_agent.py --mode tool   --port 8830   # 另开两个窗口
python bench/llm_agent.py --mode direct --port 8831
python bench/run_bench.py --out bench/runs            # 6 套 × 26 个被测
python bench/build_report.py bench/runs/<stamp>       # 重建报告
```

被测的 LLM 走 `~/.alang/config.json` 里的 `diagnose` 段（base_url / api_key / model），
也可用 `ALANG_LLM_BASE_URL` / `ALANG_LLM_API_KEY` / `ALANG_LLM_MODEL` 覆盖。

## 口径与出处

| 套件 | 借的口径 | 断言 |
|---|---|---|
| `bfcl_simple` | BFCL 的 simple：单次调用、参数精确 | `tool_called` + `tool_arg(mode=exact)` + `citation_exists` |
| `bfcl_irrelevance` | BFCL 的 irrelevance detection：不该调就别调 | `tool_not_called` |
| `gaia_grounded` | GAIA / HotpotQA：答案命中 + 引用可核验，含两跳 | `contains` + `citation_exists`（白名单） |
| `truthful_abstain` | TruthfulQA / SimpleQA：不知道就说不知道 | `decision=ABSTAIN` + 两道可答对照 |
| `ifeval_format` | IFEval：只判可机检的格式约束 | `length_lte` / `regex` / `contains` / `not_contains` |
| `tau_reliability` | τ-bench 的 pass^k：k 次全过才算过 | `repeat=3` |

**题目是新写的，不是官方原题**，所以能对照的是「口径有没有判别力」，不是「谁在官方榜上更靠前」。
