# 智能体评测：外部研究与 A-Lang 赋能落地（2026-12-22）

> 目标：从微信/技术社区与 GitHub 公开资料中提炼「智能体评测」正在形成的共识，
> 对照 A-Lang 已有能力找缺口，并落成一个可离线实测的框架增强。
>
> **采集说明（诚实披露）**：微信搜狗入口直接抓取返回空（反爬/验证），本轮未能稳定批量抓取公众号原文；
> 可检索到的公众号内容多为新智元等经智源社区/腾讯新闻等转载的副本。因此本报告以公开可核验的
> 美团技术团队、阿里云、腾讯云、51CTO、arXiv/ACL、GitHub/项目文档为主，**不冒充微信原文数据**。

## 1. 一句话结论

外部共识已经从「给最终答案打一个分」转向 **「任务系统 + 完整轨迹 + 可核验证据 + 判官自身可靠性」**。
A-Lang 在「断言强度、版本谱系、统计检验、全链路体检、协议层」上已经走在前面，
但缺一块和外部趋势直接对齐的拼图：**LLM-as-Judge 的判官可靠性审计**（位置偏见、自我偏好、判官间一致性、重复稳定性）。
本轮已补成 `alang judge-audit`，并加了 19 项离线断言。

## 2. 外部关键知识与框架（2026-12 可核对）

| 来源 | 核心思想 | 对评测体系的启示 |
|---|---|---|
| 美团技术团队《Agent 评测漫谈》（2026-08-07） | 评测对象从「回答」变成「任务系统」；从 `Query→Answer` 变成 `Prompt→Expected Behavior→Trace` 三元组；环境/轨迹/判卷分层 | 只看最终答案会漏掉过程失败；需要轨迹与期望行为 |
| AgentLens（arXiv 2607.06624 / EMNLP 2026 Industry） | 完整轨迹评审五维：ENDRESULT、INSTRUCTION COMPLIANCE、PITFALLS、PLEASANTNESS、TOOLCALLS；形式化验证 + LLM 评审 + 证据指针；顺序交换测位置偏见、同模型偏好、重复方差 | 判官也要做可靠性实验；单个总分不够，要分维度与证据 |
| IBM Agentic CLEAR | system / node / trace 三级粒度；LLM judge + Key Point Analysis 自动聚类重复故障 | 失败不是只列单点，要能聚成系统级/节点级问题 |
| AgentCompass（arXiv 2607.13705） | Benchmark / Harness / Environment 三组件解耦；容错异步运行时；轨迹分析防 reward hacking | 评测基础设施要可替换、可复现；防「只满足表面判据」 |
| EverydayBench（36氪报道，2026-12） | 固定「完成标准」而不是固定答案；日常数字工作要验证交付物与真实约束 | 判据应围绕可验证的完成标准，而非唯一答案 |
| Claw-Eval-Live（智源社区，2026） | 「活的 benchmark」：任务要持续跟上真实 workflow；同时看结果与过程 | 题库会过期，套件健康度/新鲜度要单独评估 |
| Agent-as-a-Judge（CS329Z 讲义，ICML 2025） | 判官本身可以是 agent，主动检查工作区/环境；与专家一致率约 90% vs 普通 LLM judge 约 70% | 判官接工具、看环境证据，比只读文本更可信（但成本更高） |
| 51CTO / 腾讯云 / 阿里云工程文（2026） | 维度拆分：任务达成、轨迹效率、工具使用、安全合规、用户体验；keyword/trajectory/judge 三路互证；LLM 裁判有噪声与偏差 | 工程上要「规则/代码 + 轨迹 + LLM 裁判」组合，不迷信单一路径 |

## 3. 对照 A-Lang：已有什么、缺什么

| 外部能力 | A-Lang 现状 | 判断 |
|---|---|---|
| 最终结果 + 断言强度 | `assertions` L0–L5、`verify` 变异审计、`suite` 原生套件、`diff` | **已覆盖，且更严格** |
| 轨迹可观测性 | `observe` 七维成熟度、延迟/错误/成本/循环告警；OTLP/OpenAI Agents/LangGraph 适配 | **已覆盖** |
| 统计不确定性与版本比较 | `fit` 的 pass^k、`lineage` 的 Wilson/McNemar、`diff` | **已覆盖** |
| 全链路/放行门禁 | `pulse` 六维放行单、`horizon` 长程可靠性 | **已覆盖** |
| 选型与成本 | `fit` 够用线、`cascade` 级联 | **已覆盖** |
| 架构与知识库调参 | `review`、`tune` | **已覆盖** |
| 协议/DSL 层 | ALP / A2P / AER、JSON Schema、conformance | **已覆盖，是差异化护城河** |
| **判官可靠性** | 之前没有独立命令；本次新增 `judge-audit` | **本轮补齐** |
| 轨迹行为 rubric（instruction compliance / pitfalls / tool calls） | `observe` 有循环/错误/成本，但没有「指令遵循/工具选择质量/验证纪律」的轨迹 rubric | 下一阶段候选 |
| 多级失败聚类 | `observe` 有失败聚类（span 名+签名）；无 system/node/trace 三级 LLM 聚类 | 可借鉴 CLEAR，但需要 LLM 预算 |
| 活的 benchmark / 套件新鲜度 | `lineage` 有 suite_health（题面点名工具、负向/边界题） | 部分覆盖；可补「任务新鲜度」指标 |

## 4. 本轮落地：`alang judge-audit`

### 4.1 为什么补这一块

AgentLens 论文直接给出可复用的审计量：同题正反顺序判两次，拆成
`effect = (s(A,B) - s(B,A)) / 2`（真实差异）与 `residual = (s(A,B) + s(B,A)) / 2`（位置残差）；
另有 judge 自我偏好、重复运行均值/方差、side-by-side 位置偏差。
A-Lang 的主线是「判据先要被判」：断言要被判、分数要被判、trace 要被判；
**判官本身也必须被判**，否则「轨迹评估」只是把偏差从模型转移到裁判。

### 4.2 输入与指标

输入是 JSON 数组（或 `{"cases": [...]}`），每条：
`item_id, dimension, judge, judge_model, left, right, winner`（`winner` 支持 `left/right/tie` 或 `A/B/TIE`）。

四类证据：

1. **位置偏见**：同题正反顺序各判一次，输出 `effect`、`residual`、`max_abs_residual`；正残差表示偏爱第二位。
2. **自我偏好**：`judge_model` 等于被测模型之一时，统计自己赢/对方赢/平局与 `excess_over_chance`。
3. **判官一致性**：多个判官对同一题同一展示顺序的一致率与平均 Cohen's kappa。
4. **重复稳定性**：同题同判官同顺序重复多次的 winner 翻转率。

### 4.3 实测（离线、合成边界样例）

```bash
python -m alang judge-audit --demo
# demo: 20 条记录、10 组顺序配对 → FAIL（位置残差 0.800），并提示缺多判官/重复数据
python -m alang judge-audit --input cases.json --json out.json --md out.md --strict
```

测试 `tests/smoke_v55.py`：19 项全过，覆盖：
- demo 位置偏见检出（残差 0.8、effect 0）且自我偏好平衡；
- 干净数据（双判官 × 重复 3 次 × 顺序交换 × 自我偏好平衡）→ PASS；
- 重复摇摆 → FAIL；两判官全反着判 → FAIL `low_agreement`；
- 空输入 `insufficient`；坏 winner 明确报错；`--strict` 返回码正确。

### 4.4 边界

- 只审计判官行为统计，不判断答案对错本身；没有配对/重复/多判官记录时只给 WARN/不足，不假装有结论。
- 位置残差基于 ±1 方向，平局记 0；样本少时只提示，不冒充统计显著。
- 模型名匿名化或 judge_model 与模型名不一致时，自我偏好测不到。
- demo 是合成数据，仅展示格式，不是真实榜单结论。

## 5. 下一步（按收益排序）

1. **轨迹行为 rubric**：在 `observe` 旁加可插拔的规则/LLM 评审层，对齐 AgentLens 五维，保留证据指针；先做离线规则版（循环、未验证收尾、工具错误后是否恢复、重复调用）。
2. **多级失败聚类**：把 `observe` 的失败聚类按 trace/node/system 三级汇总，接 `pulse` P0/P1 建议。
3. **套件新鲜度**：给 `lineage` 的 `suite_health` 加时间戳/来源/最近复核时间，避免「活的 benchmark」变死。
4. **真实判官数据回收**：把已有 `observe`/AER 评审结果转成 `judge-audit` 输入，形成第一份真实判官可靠性报告。

## 6. 来源

- 美团技术团队：<https://tech.meituan.com/2026/08/07/Agent-Evaluation.html>
- AgentLens：<https://arxiv.org/pdf/2607.06624> · <https://aclanthology.org/2026.emnlp-industry.94.pdf> · <https://github.com/agent-lens/agent-lens-bench>
- Agentic CLEAR：<https://ibm.github.io/CLEAR/>
- AgentCompass：<https://arxiv.org/html/2607.13705v1>
- EverydayBench 报道：<https://36kr.com/p/4102039238050816>
- Claw-Eval-Live：<https://hub.baai.ac.cn/view/54613>
- CS329Z 第 15 讲（LLM 判卷）：<https://hub.baai.ac.cn/view/60335>
- 腾讯云工程实践：<https://cloud.tencent.cn/developer/article/2813969>
- 阿里云 AgentLoop / Trajectory 评估：<https://developer.aliyun.com/article/1758156>
- 51CTO LLM-as-Judge 偏差：<https://www.51cto.com/article/855883.html>
- 安全/负向任务设计参考：<https://safeguard.sh/resources/blog/ai-agent-evaluation-explained-task-suites-trajectory-grading-llm-judges-and-safety-tests>