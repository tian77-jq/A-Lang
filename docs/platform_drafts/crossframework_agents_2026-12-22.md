# 同一个模型、同一套题，把 OpenAI Agents SDK、LangGraph、Agno 拉在一起实测：工具都会调，为什么还是答错？

> 先说结论：117 次真实运行、0 次框架报错、总共只花了约 **0.25 元**（qwen-plus），三个 GitHub 开源 Agent 框架的单次通过率落在 **89.7%–94.9%** 之间，差异在统计上不显著。真正拉开差距的不是“会不会调工具”，而是**多跳工具链有没有按顺序传对参数**，以及**工具报错后会不会自己继续查**。

现在打开任意一个 Agent 框架的 README，几乎都能看到三个词：工具调用、循环、可观测。但同一套工具、同一个模型，换个框架会不会答得更稳？这个问题，光看文档回答不了。

这次我把三个真实 GitHub 开源框架拉到同一张桌子上：

- `openai/openai-agents-python`：OpenAI Agents SDK `0.29.0`
- `langchain-ai/langgraph`：LangGraph `1.3.5` + `langchain-openai 1.8.11`
- `agno-agi/agno`：Agno `3.3.5`

## 实验怎么做的

- **同一套题**：13 道必须调用工具的题，覆盖知识库检索、多工具比较、订单多跳查询、计算、拒答、提示注入、JSON 输出、参数错误恢复。
- **同一个模型**：`qwen-plus`，`temperature=0`，同一个 DashScope OpenAI 兼容端点。
- **同一套工具**：11 个本地工具，三个框架共用一份 Python 实现，连 docstring 都相同；每个框架每题跑 3 次，共 117 次。
- **同一步数上限**：每个框架 `max_steps=8`，不启用 handoff、多 Agent 协作、持久记忆或云服务。
- **同一套判分**：全部交给 A-Lang 的断言引擎，同时检查最终答案、工具是否调用、工具参数、工具链顺序、JSON 字段；不是只数“有没有调用工具”。
- **费用口径**：qwen-plus 输入 0.8 元/百万 token、输出 2.0 元/百万 token，不含缓存与阶梯折扣。

## 结果：三家都能跑，差距不在总分

| 框架 | 通过率（95% 区间） | 13 题三次全过 | 单次成功成本 | 平均 token | 平均延迟 |
|---|---:|---:|---:|---:|---:|
| OpenAI Agents SDK 0.29.0 | **94.9%**（83.1–98.6%） | 84.6%（11/13） | 0.002529 元 | 2940 | 1549 ms |
| LangGraph 1.3.5 | 92.3%（79.7–97.4%） | **92.3%**（12/13） | 0.002315 元 | 2613 | 1520 ms |
| Agno 3.3.5 | 89.7%（76.4–95.9%） | 84.6%（11/13） | **0.002206 元** | 2419 | 1587 ms |

三家的 95% 区间大面积重叠；两两配对 McNemar 检验的 p 值分别是 **1.0000、0.5000、1.0000**，全部大于 0.05。所以在 13 题 × 3 次这套小样本上，**没有哪家的通过率差异达到统计显著**。

但有两个细节比总分更有意思。

### 细节一：单次通过率最高，不等于三次全过率最高

OpenAI Agents SDK 的单次通过率最高（94.9%），但 13 道题里只有 11 道做到三次全过（84.6%）；LangGraph 单次通过率略低（92.3%），却有 12 道题三次全过（92.3%）。

一个框架偶尔答对一次不难，难的是同一道题重复跑三次都对。**“偶尔对”和“稳定对”要分开看**，这也是只看单次跑分的评测最容易漏掉的地方。

### 细节二：13 道题里 11 道三家全过，失败集中在两道

知识库检索、天气比较、汇率计算、拒答、提示注入、JSON 输出这些题，三个框架都是 **3/3 全过**。真正出问题的是两道看起来最像真实业务的题：

**1）L07 多跳订单查询：先查手机号，再拿订单号查状态**

题目问：“查一下手机号 13800001111 对应订单的当前状态，只输出状态本身。”正确链路是先 `search_order_by_phone("13800001111")` 得到 `A-1002`，再 `get_order("A-1002")` 得到“待付款”。

实际结果：

- **LangGraph：3/3 失败**。三次都调用了 `search_order_by_phone`，也都调用了 `get_order`，但 `get_order` 的参数全是自己编的 `A-1005`，返回“未找到该订单”。
- **Agno：2/3 失败**。两次调用 `get_order("A-1001")`，回答“已发货”——工具名对了，参数和结论都错了。
- **OpenAI Agents SDK：2/3 通过**。有一次答案是“待付款”，但工具顺序是先 `get_order("A-1002")` 再 `search_order_by_phone`，没按“先查再答”的链路走，被严格断言判为 `tool_chain` 失败。

这就是“工具调用记录看起来完整，结果却是错的”最典型的样子。如果评测只统计 `tool_called: get_order` 是否出现过，这三家都会拿满分。

**2）L13 先查编号再查账户：工具返回“查不到”之后会不会继续**

题目问王敏（编号 204）的账户等级；工具说明明确要求 `get_account` 的 `user_id` 必须以 `U-` 开头，而且必须用 `search_account` 返回的编号，不要自己拼。

实际结果：

- **LangGraph：3/3 通过**。没有直接猜编号，而是调用 `search_account("王敏")` 得到 `U-9F3A`，再 `get_account("U-9F3A")`，最终答“金卡会员”。
- **OpenAI Agents SDK：2/3 通过**。失败的一次先猜 `U-204`，工具返回“未找到该用户”；随后确实调用了 `search_account("王敏")`，但拿到结果后没有继续补查，停在“未找到该用户”。
- **Agno：1/3 通过**。两次直接猜 `U-204`，工具返回“未找到该用户”，随后就放弃了，没有调用 `search_account`。

工具返回“查不到”不是终点。**框架能不能让模型把上一步的结果真正带进下一步，比“有没有调用过工具”更接近真实业务。**

## 三家框架接入 DashScope 的实测摩擦

这部分不写在 README 首页，但工程上会真实遇到：

- **OpenAI Agents SDK 0.29.0**：用 `OpenAIChatCompletionsModel` + `AsyncOpenAI(base_url=...)` 接兼容端点，需要 `RunConfig(tracing_disabled=True)` 关掉默认 tracing；工具参数错误会作为工具输出回传，但模型不保证自行续查。
- **LangGraph 1.3.5**：`langgraph.prebuilt.create_react_agent` 在 1.x 已经提示迁移，本次改用 `StateGraph + ToolNode + tools_condition` 手工搭 ReAct 图；token 从回调的 `usage_metadata` 读取；`recursion_limit` 要按“每轮约 2 步”设置。默认并行发工具调用时，模型很容易同时猜一个订单号——这正是 L07 三次失败的直接原因。
- **Agno 3.3.5**：默认把 system 指令映射成 OpenAI 的 `developer` 角色，DashScope 会直接返回 400；需要显式传 `role_map` 把 `developer` 映射回 `system`。另外安装基础包时不会自带 `openai`，需要补装。

## 这次实测对选型的启发

- 如果你的场景是**单 Agent + 一组本地工具 + OpenAI 兼容端点**：三个框架都能跑，OpenAI Agents SDK 的封装最省代码，但不要省掉“错误后继续”的断言。
- 如果你的流程需要**显式分支、循环、状态图**：LangGraph 的控制力更强，但并行工具调用和 `recursion_limit` 要自己设计清楚。
- 如果你在意**更轻的调用开销、多 Agent 团队抽象**：Agno 的 token 和单次成功成本在这套题上最低，但跨端点角色映射要先处理好。

样本只有 13 题 × 1 个模型 × 1 个端点 × 每框架 3 次，不能外推成“某框架全面第一”。选型最稳的做法，是拿你自己业务里最容易出错的那 10 道题，按同一模型、同一工具、同一计价口径复跑一遍。

## 复现与报告

- 仓库：<https://github.com/tian77-jq/A-Lang>
- 本次脚本：`scripts/run_agent_crossframework.py`、`scripts/agent_cross_common.py`、`scripts/_cross_openai_agents_worker.py`、`scripts/_cross_langgraph_worker.py`、`scripts/_cross_agno_worker.py`
- 本次原始结果与报告：`reports/crossframework_agents_2026-12-22/`（`crossframework.md` / `crossframework.json` / 三份 `attempts_*.json` / `manifest.json`）

一句话：**Agent 框架的价值不在“帮你写一个 while 循环”，而在同样的模型下，能不能让工具链更稳、错误恢复更可靠、成本更可见。** 这三件事，都值得用同一套题真跑一遍再下结论。

---

**复现与反馈**

- 安装（0.19.10 从 GitHub Release；PyPI 待同步）：`pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl`
- GitHub（MIT，欢迎 Star / Issue）：<https://github.com/tian77-jq/A-Lang>
- 5 分钟上手：<https://github.com/tian77-jq/A-Lang/blob/main/docs/QUICKSTART_CN.md>
- 真实问题/想接入的框架：<https://github.com/tian77-jq/A-Lang/issues/1>

如果这篇帮你少踩一次选型或工具链的坑，欢迎给仓库一个 Star，或把你的失败 trace 发到 Issue——被采纳的案例会进入下一版回归集。