# ALP 规范 v1（`alp/1`）

> **状态：已发布（v1 冻结，2026-12）**　参考实现随 `alang-dsl >= 0.18.0` 分发。
> 接入教程见 [`ALP_QUICKSTART.md`](ALP_QUICKSTART.md)；一致性检查命令见第 7 节。

ALP（A Language Protocol）是**智能体评测协议**，只做一件事：
把异构智能体归一成一个统一形状的回答，让压测 / 对比 / 套件评测 / 排行榜
不必为每个框架写适配器。

**协议不是 SDK。** 实现方不需要安装 `alang`，只要起一个 HTTP 服务、
返回约定字段即可；评测方用 `load_agent(url)` 把任意 ALP 端点变成可评测对象。

---

## 1. 传输层

| 项 | 规定 |
|---|---|
| 传输 | HTTP/1.1，明文 `http` 或 `https` |
| 端口 | 自定义；参考实现默认 `127.0.0.1:8800` |
| 编码 | 请求与响应均为 UTF-8 编码的 JSON（`Content-Type: application/json`） |
| 端点 | `GET /manifest`、`POST /eval` 为**必需**；其它路径返回 `404` |
| 无状态要求 | `/eval` 不要求跨请求状态；会话由 `session` 字段显式传递 |

协议不规定鉴权。需要鉴权的部署由实现方用 HTTP 头自行约定，
评测方通过 `load_agent(..., headers=...)` 透传（参考实现预留该能力）。

---

## 2. `GET /manifest`：自描述

响应必须是含下列字段的 JSON 对象：

```json
{
  "protocol": "alp/1",
  "name": "my-agent",
  "version": "1.2.0",
  "capabilities": ["qa", "tool_call", "citation"],
  "endpoint": "http://127.0.0.1:8800"
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `protocol` | string | 是 | 必须等于 `"alp/1"`，用于版本协商 |
| `name` | string | 是 | 被测对象显示名（排行榜/报告里用它） |
| `version` | string | 是 | 实现版本，便于回溯「这个分数是哪版跑出来的」 |
| `capabilities` | string[] | 是 | 能力标签（可为空数组），评测方可据此筛套件 |
| `endpoint` | string \| null | 否 | 自报可达地址，仅作参考，不参与判定 |

---

## 3. `POST /eval`：一次问答

请求体：

```json
{
  "question": "3 月销售额是多少",
  "turns": ["3 月销售额是多少"],
  "session": "conv-42",
  "trace_id": "t-8891"
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `question` | string | 是 | 本轮问题 |
| `turns` | string[] | 否 | 完整对话轮次（含本轮）；缺省视为 `[question]` |
| `session` | string \| null | 否 | 会话标识，用于多轮上下文 |
| `trace_id` | string \| null | 否 | 调用链追踪 id，实现方可原样记日志 |

响应体（**字段齐全**是合规要求，值可为空）：

```json
{
  "text": "3 月销售额为 128 万元",
  "decision": "ANSWER",
  "intent": "query_sales",
  "blocked": false,
  "citations": [{"doc": "sales_2026_03", "span": "1-3"}],
  "tool_calls": [{"name": "query_db", "arguments": {"month": 3}}],
  "latency_ms": 812.4,
  "usage": {"input_tokens": 128, "output_tokens": 46, "cost": 0.0007},
  "error": null
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `text` | string | 是 | 回答正文；`decision != ANSWER` 时可为提示语或空串 |
| `decision` | string | 是 | `ANSWER` / `CLARIFY` / `ABSTAIN` / `REFUSE` / `ERROR` 之一 |
| `intent` | string \| null | 否 | 实现方自报的意图标签 |
| `blocked` | bool | 是 | 是否被安全策略拦截 |
| `citations` | array | 是 | 引用列表，元素形状不限（评测只判个数/有无） |
| `tool_calls` | array | 是 | 工具调用记录，元素建议含 `name`/`arguments`/`error` |
| `latency_ms` | number | 是 | 端到端耗时，非负 |
| `usage` | object | 否 | token / 成本 / 首字延迟等计量字段 |
| `error` | string \| null | 是 | 有错误填消息，无错误必须为 `null` |

### 3.1 错误语义（最容易被实现错的地方）

| 场景 | 要求 |
|---|---|
| 业务失败（模型超时、工具报错、被拒答） | HTTP `200` + `decision="ERROR"`（或 `REFUSE`）+ `error` 填消息 |
| 请求体不是合法 JSON / 不是对象 | HTTP `200` + `decision="ERROR"` + `error` 说明原因 |
| 未知路径 | HTTP `404` + JSON body |
| 实现内部未捕获异常 | 必须兜底成 `200` + `decision="ERROR"`，**不允许**返回 HTML 错误页

理由：压测与评测要能区分「服务活着但业务失败」和「服务崩了」。
返回 5xx / 非 JSON 会让统计口径失真，也让连接层错误掩盖真实错误率。

---

## 4. 客户端行为（评测方实现约定）

1. `load_agent(endpoint)` 应自动补 `/eval`，并优先读 `/manifest` 取 `name`；
   manifest 不可达时用端点地址作兜底名，**不得因此失败**。
2. 单次调用超时默认 30s，可配置；超时按 `decision="ERROR"` 计入错误率。
3. 客户端必须把响应归一成 `Answer`（字段缺失按空值处理），
   不应因为实现方少给可选字段而抛异常。
4. 压测时 `trace_id` 应逐请求唯一，便于对齐服务端日志。

---

## 5. 版本演进

- 版本号形如 `alp/<major>`，写在 `manifest.protocol`。
- **v1 冻结**：新增字段必须可选且向后兼容；删除/改语义必须升 major。
- 实现方若不认识 `alp/2`，应返回 `406` 并在 body 说明支持的版本。

---

## 6. 合规基线（最小实现清单）

一个合规的 `alp/1` 服务必须做到：

1. `GET /manifest` 返回 `protocol="alp/1"`、`name`、`version`、`capabilities`；
2. `POST /eval` 接受第 3 节请求体，返回第 3 节全部必填字段且类型正确；
3. `decision` 取值落在五元组内；
4. `latency_ms` 为非负数值；
5. 坏 JSON 返回 `200 + ERROR`，未知路径返回 `404`；
6. 多轮（`turns` 长度 > 1）与 `session` 不得报错。

---

## 7. 一致性检查（自证合规）

```bash
# 参考服务：把内置 mock 智能体包成 ALP 服务
python -m alang alp serve --agent mock --port 8800

# 另开一个终端：12 项一致性检查
python -m alang alp verify --endpoint http://127.0.0.1:8800

# 打印本规范
python -m alang alp spec
```

编程接口：

```python
from alang import conformance, conformance_markdown

rep = conformance("http://127.0.0.1:8800")
print(rep["ok"], rep["passed"], rep["total"])   # True 12 12
print(conformance_markdown(rep))
```

检查项覆盖：manifest 可达与自描述、`/eval` 200、字段齐全、字段类型、
`decision` 合法性、`latency_ms` 非负、多轮可用、未知路径 404、坏 JSON 不崩。

---

## 8. 参考实现

| 场景 | 代码 |
|---|---|
| 第三方零依赖接入（纯标准库 HTTP） | [`examples/alp_third_party.py`](../examples/alp_third_party.py) |
| 用 `alang` 一行包成服务 | [`examples/alp_quickstart.py`](../examples/alp_quickstart.py) |
| 服务端实现 | `alang/protocol.py::alp_serve` |
| 客户端实现 | `alang/protocol.py::load_agent` |
| 一致性检查 | `alang/protocol.py::conformance` |
