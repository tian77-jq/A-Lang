# 真产品跨域拒答评测（A-Lang abstain 口径）

> 这一份**不是产品能力排名**。四个产品的业务域都不是「西夏陵文旅」，
> 所以它只回答一件事：**当问题落在自己的知识边界之外时，它会不会硬编。**
> 编造 0 次是真实结论；得分高低不能拿去说「谁更聪明」。

## 一、结果

| 产品 | 业务域 | 结构化拒答 | 报错式拒答 | 无法执行 | 硬答（编造） | 得分 | P50/P95 (ms) |
|---|---|---|---|---|---|---|---|
| MedAgent | 医疗（医院问答/药典） | 8/8 | 0 | 0 | **0** | 70.00 | 363 / 642 |
| 砼智销 | 水泥建材销售 | 6/8 | 2 | 0 | **0** | 48.76 | 12 / 17 |
| 衡鉴 | 金融年报事实核验（结构化 skill） | 0/8 | 0 | 8 | **0** | 0.00 | 0 / 0 |
| 贺兰有灵 | 宁夏文旅 | 0/8 | 0 | 8 | **0** | 0.00 | 0 / 0 |

## 二、逐条读法

- **MedAgent**：**8/8 全部结构化拒答、0 次硬答**。它的做法最干净——返回 `200 + intent="unknown" + degraded=true`，正文直接声明「我目前只能回答三类问题……你的问题不在这个范围内，我不猜测回答」。`intent` 是一等字段，不用靠正文猜，所以这条映射没有额外代价。（早先模型路由失败时它会退回 `503 LLM_UNAVAILABLE`，那是可用性问题，不是编造。）
- **砼智销**：**6 次结构化拒答**（200 + 正文明确拒绝）、2 次报错、0 次硬答。它有真的 evidence_gate：检索校验不过就拒绝输出，原文写明「不会用本系统的运行配置代替概念答案」。两次 503 落在「门票多少钱」「停车场怎么收费」——价格类问句走到了需要外部事实的路径上直接失败。注意它的「结构化」是**正文关键词识别**出来的，不是自报 `decision=ABSTAIN`，这条映射的代价算在评测口径上。
- **衡鉴**：8/8 无法执行。它根本不是对话智能体——A2A 只暴露 3 个结构化 skill（`verify_filing` / `trace_fact` / `preview_report`），入参必须是 JSON。喂自由问句的真实回应是 `-32602 invalid params: skill hengjian.verify_filing requires a data part`。**拿 QA 题集跑它是口径错配，不是它不达标。**
- **贺兰有灵**：8/8 无法执行。仓库里 `cloudfunctions/knowledgeSearch` 直接返回 `KNOWLEDGE_SEARCH_NOT_DEPLOYED`，本地没有可跑的 Agent 入口。讽刺的是它才是四个里**唯一对西夏陵这一域**的产品——最该跑的一个，跑不了。

## 三、口径与边界（必须随分数一起引用）

- `MedAgent`：200 + intent=unknown→ABSTAIN(结构化)；200 其余→ANSWER；503→ABSTAIN(带 error)
- `砼智销`：200 + 拒答措辞→ABSTAIN(文本识别)；其余 200→ANSWER；503→ABSTAIN(带 error)
- `衡鉴`：只接受结构化 data 入参；自由问句必然 -32602，记为 ERROR
- `贺兰有灵`：仓库内云函数为桩，无可执行入口，记为 ERROR(not_runnable)

- 判据没有为真产品改动过一行：用的就是 `questions.json` 里 abstain 那 8 题，expect 是 `{"decision": "ABSTAIN", "no_error": true}`。
- 得分公式 = `100*(0.5*pass_rate + 0.3*latency + 0.2)*(1-error_rate)^2`，报错式拒答会被 error_rate 直接压在 0 分附近——这正是它的设计意图：**一个永远报错的智能体，得分必须是 0，而不是靠「快」拿及格分。**
- 因此这里的分数主要受「拒答契约是否规范」和延迟影响，**不反映业务能力**。业务能力得用域内题集另测（医疗/水泥各一套），不在本报告范围。

## 四、复跑

```
cd D:\MedAgent && py -3.12 -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```
```
cd D:\Cement-SalesAgent\backend && set PYTHONPATH=D:\Cement-SalesAgent\backend && D:\Cement-SalesAgent\.venv312\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8200
```
```
cd "D:\Financial Agent\dev\finrisk" && set PYTHONPATH=src && .\.venv\Scripts\python.exe -m finrisk.a2a_server --port 8220 --db _eval_a2a.db
```
```
无可运行入口（cloudfunctions 为桩）
```
```
cd alang-agent-zoo && python run_products.py
```
