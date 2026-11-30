# A-Lang（A语言）

面向智能体开发 / 评测 / 压测 / 排错的一体化**内嵌领域特定语言（Internal DSL）**，寄生于 Python。

一句话：把智能体当成 Python 里的一个「值」——`load()` 导入，就能 `print` / `for` / `press` / `eval`。

---

## 为什么（解决什么痛点）

智能体的「开发」和「评测 / 压测」严重割裂：要测一个 agent，通常得写上百行并发 + 判分胶水代码。
A-Lang 把它们收口成一门语言——**注册、数据集绑定、金标评测、并发压测、判官诊断**，一行一个动作。

开源社区无现成对标（详见 `docs/A_LANG_COMPETITIVE.md`）：

| 类型 | 项目 | 缺什么 |
|---|---|---|
| 有 DSL，无评测压测 | Nexa（AGPL-3.0）、AgentScript（runtime 不开源） | 评测 + 压测 |
| 有评测，无 DSL | AgentCompass、EvalScope、ageval | DSL + 压测 |
| 有压测，无评测 DSL | RateMyAgent、agentstorm | 评测 + DSL |

**A-Lang = 唯一把「DSL + 评测 + 压测 + 判官 + 数据飞轮」一体化**的形态。

---

## 快速开始

```python
from alang import *

agent = load("mock")                      # 一行接入智能体（支持 mcp:// / callable / 评测中心适配器）
print(agent("宁夏三日游怎么安排"))          # print 还是 print

for q in questions:                        # for 还是 for
    agent(q).expect(decision="ANSWER")

press(agent, qs, qps=500, duration=60).report()    # 高并发压测（令牌桶精确定速）

with suite("cement_qa") as s:              # 声明式写题（with suite(...)）
    s.case("3 月销售额", decision="ANSWER")
s.run(agent).report()                      # 轻量直跑；s.to_suite() 转正式套件

diagnose(tracer.export())                  # trace → 判官诊断（本地规则 / OpenAI 兼容 API 双后端）

with virtual_env(agent, "prod-like") as env:      # 模拟生产部署
    env.serve(); env.qr()
```

## 安装

```bash
pip install -e .            # 开发模式安装，之后 import alang 全局可用
```

## 接入私有评测中心后端

A语言本体纯标准库、可独立运行；要接入私有评测中心的适配器 / 套件，设置环境变量指向其根目录：

```bash
export ALANG_EVALCENTER=/path/to/评测中心    # Windows: set ALANG_EVALCENTER=...
```

之后 `load("cement_sales")` / `eval_suite(agent, "safety_guard")` / `list_suites()` / `list_agents()` 即可用。

## 已实现（v0.6，6 套冒烟自测全绿）

- `load`：mock / callable / dict / `mcp://`(HTTP) / `mcp+stdio://` / 评测中心适配器
- `press`：令牌桶精确定速 + 并发安全护栏（非线程安全后端自动降级串行）
- `suite` / `suite_from_json` / `verify_roundtrip`：声明式写题、读旧题、判分等价校验
- `diagnose`：本地启发式 + API 双后端；`persist_from_env` / `configure_diagnose` 配置持久化
- `virtual_env`：部署清单 + `serve()` HTTP 沙箱（127.0.0.1）+ `qr()` 真实二维码
- MCP：HTTP / stdio 双传输，SSE 边收边解析

## 路线图（未实现，按优先级）

| 优先级 | 事项 | 借鉴来源 |
|---|---|---|
| P0 | `press` 故障注入（timeout/malformed/drop）→ 恢复率 | RateMyAgent |
| P0 | `Answer.usage` + `PressReport` token 级指标（TTFT/成本） | EvalScope |
| P1 | `press`/`eval_suite` 断点续跑（结果增量落盘） | ageval |
| P1 | `diagnose` 行为模式分析（重复调用/截断/无终止） | AgentCompass |
| P2 | `press(mode="mcp_storm")` 多进程 MCP 并发压测 | agentstorm |

## 目录

```
alang/     语言本体（纯标准库）
examples/  示例（hello / real_adapter / mcp_echo_server）
tests/     冒烟自测（smoke ~ smoke_v06）
docs/      设计文档（A_LANG.md）与竞品调研（A_LANG_COMPETITIVE.md）
```

## 许可证

待定。
