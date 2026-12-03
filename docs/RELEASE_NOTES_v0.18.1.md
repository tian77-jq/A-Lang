# A-Lang v0.18.1 — 评不出幻觉的榜单，等于没有榜单

v0.18.0 把「装完能不能自洽地从头测到尾」补上了。这一版修的是**测出来的结论可不可信**。

起因是一次对照实验：20 个智能体、4 种协议、8 种架构一起跑分，用最常见的断言
`decision=ANSWER + no_error`，一个满口编造「1374 年、准确率 98.6%」的幻觉型智能体
拿到 **100.00 分排第一**；老老实实按合同条款回答的规则客服只排第四。换成知识库题集、
加上「必须带引用」之后排名立刻翻正：带引用的 80% 通过率并列第一，幻觉型 0% 掉到第三。

同一批智能体、同一台机器，结论完全相反——**问题不在被测者，在评分口径**。

## 一、评分体系加「证据强度」维度（最重要）

原来的公式只惩罚错误率，不检查「通过」是靠什么通过的。结构断言（答了、没报错）
下，胡说八道和真知灼见得分一模一样。

现在断言按证据强度分四档，分数按档位封顶：

| 档位 | 判定依据 | 封顶 | 榜面结论 |
|---|---|---|---|
| strong | 引用（`has_citation` / `citations_gte`）或工具轨迹（`tool_called` / `tool_arg`…） | 100 | 质量榜：答案可反查 |
| medium | 内容断言（`contains` / `text` / `regex`） | 88 | 正确性榜：无出处证据，排除不了编造 |
| weak | 只检查结构（`decision` / `no_error` / `latency_lt`） | 72 | 性能榜：幻觉型同样满分 |
| none | 没有任何断言 | 55 | 性能榜：只有吞吐与稳定性 |

封顶限制的是**结论强度**，不是惩罚被测者。榜面会直接写清楚：

```
> ⚠ 弱断言（结构） —— 性能榜：断言只看「答了没、错没错」，幻觉型同样满分，不能当质量榜
🏆 性能榜首：xxx          ← 不是「质量榜首」
```

JSON 里同步给出 `assertions.tier`、`assertions.quality_claimed`、每行的 `score_raw` /
`score_cap`，CI 可以直接拿 `quality_claimed` 卡门禁。

内置强断言预设，一条参数就能换口径：

```bash
alang leaderboard --target http://a --target http://b --preset qa_grounded
alang assertions                              # 看四档与全部预设
alang assertions --expect '{"no_error":true}'  # 评估现有断言够不够支撑质量结论（弱则退出码 1）
```

```python
from alang import Leaderboard, ASSERTION_PRESETS
Leaderboard(qs, expect=ASSERTION_PRESETS["qa_grounded"]).add(a).add(b).run()
```

## 二、三个接入缺陷（都会让「最短路径」走不通）

| 问题 | 现象 | 根因 | 修法 |
|---|---|---|---|
| `load("http://host:port")` 崩溃 | 拿远端 ALP 服务压测，只能绕 `Leaderboard`；直接 `load(url)` 报类型错误 | `load()` 只认 `mock` / `mcp://` / 适配器名，HTTP 端点掉进适配器分支 | HTTP(S) 直接路由到 `protocol.load_agent`，与 `board.add(url)` 同一条路径 |
| MCP 通知被当 JSON 解析 | 连合规 MCP 服务器报 `Expecting value: line 1 column 1`，看起来像「HTTP 连不上」 | `notifications/initialized` 按规范回 **202 + 空正文**，客户端无条件 `json.loads("")` | 空正文返回 `{}`；非 JSON 响应给出可读错误而不是裸 `JSONDecodeError` |
| MCP 工具参数写死 `question` | `query` / `expression` / `prompt` 类工具全部报「缺少必填参数」 | `call_tool(name, {"question": q})` 硬编码 | 按工具 `inputSchema` 推断：常见命名 → 唯一 required → 唯一 property → 首个 property；`arg="..."` 可显式覆盖 |

## 三、验证（真实执行，不是声称）

| 项 | 结果 |
|---|---|
| 新增回归 `tests/smoke_v24.py` | 4 组全过 |
| 幻觉对照实验 | 弱断言：两者均封顶 72，榜面标「性能榜首」、`quality_claimed=false`；强断言：有引用 100 / 幻觉 0 通过率、排第 2 |
| `load(url)` | 对本地 ALP 参考服务 `ask()` 正常返回 |
| MCP 202 空正文 | 最小服务器（通知回 202 空正文、工具参数叫 `query`）连接与调用均通过，`describe()["arg"] == "query"` |
| 全量回归 | **25/25 通过**（v0.18.0 为 24/24） |
| 代码质量 | 39 文件 / 12,350 行，**0 error**，正确性 100 |

## 四、已知边界

- 封顶只保证「不会把弱证据当成强结论」，**不能替代强断言**：要判断幻觉，仍需引用或工具轨迹这类可反查证据。
- `expect` 是全局的，同一套断言套用到所有题；需要逐题 gold 的场景请用 `Suite`（`alang eval`）。
- 引用断言成立的前提是被测方真的产出 `citations`；不产引用的闲聊型智能体不该套 `qa_grounded`，那是选错口径，不是被测者的问题。
