# ALP 接入指南 · 5 分钟让别人的智能体被 A语言 评测

> ALP = **A Language Protocol**，协议版本 `alp/1`。
> 一句话：**第三方智能体封装一次，就能被 A语言 直接压测 / 对比 / 评测**——不改他们的代码，也不需要他们装我们的库。

---

## 0. 为什么要有这个协议

评测最难的地方不是算法，是**接入**：每个团队一个框架、一套返回格式，评测方光做适配就耗掉大半时间，最后各家指标口径还不一样，数字没法比。

ALP 把这件事收敛成两个 HTTP 端点：

| 端点 | 作用 |
|---|---|
| `GET /manifest` | 自描述：我是谁、什么版本、能做什么 |
| `POST /eval` | 接一个问题，回一个统一形状的回答 |

任何语言、任何框架，只要能起 HTTP 服务，都能接。**协议不是 SDK**——你可以完全不装 `alang`。

---

## 1. 服务端：把你的智能体包成 ALP 服务

### 方式 A：纯标准库，零依赖（推荐给第三方）

完整可跑代码见 [`examples/alp_third_party.py`](../examples/alp_third_party.py)，核心就三步：

```python
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def your_agent(question, turns=None, session=None) -> dict:
    """你自己的智能体，返回 Answer 形状的 dict 即可。"""
    return {"text": "已收到：%s" % question,
            "decision": "ANSWER",
            "intent": "answer",
            "latency_ms": 3.2,
            "usage": {"input_tokens": 8, "output_tokens": 12},
            "error": None}

class AlpHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))   # 必须：否则客户端会挂住
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/manifest":
            self._json(200, {"protocol": "alp/1", "name": "my-agent",
                             "version": "0.1.0", "capabilities": ["qa"],
                             "endpoint": "http://127.0.0.1:8765"})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/eval":
            self._json(404, {"error": "not found"}); return
        n = int(self.headers.get("Content-Length") or 0)
        req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        try:
            ans = your_agent(req.get("question", ""),
                             turns=req.get("turns"), session=req.get("session"))
        except Exception as exc:
            ans = {"text": "", "decision": "ERROR",
                   "error": "%s: %s" % (type(exc).__name__, exc)}   # 出错也按协议回，别抛栈
        self._json(200, ans)

    def log_message(self, fmt, *args):
        pass

ThreadingHTTPServer(("127.0.0.1", 8765), AlpHandler).serve_forever()
```

### 方式 B：装了 `alang` 的话，一行

```python
from alang import alp_serve

srv = alp_serve(your_agent, port=8765, name="my-agent", version="0.1.0",
                capabilities=["qa"])
print(srv.url)          # http://127.0.0.1:8765
# 收工时 srv.shutdown()
```

`port=0` 表示由系统分配空闲端口（测试里很方便），用 `srv.port` 读回来。

`pip install alang-dsl` 即可（包名 `alang-dsl`，导入名 `alang`）。

---

## 2. 客户端：把它加载成一个可评测 Agent

```python
from alang import load_agent, press, compare

agent = load_agent("http://127.0.0.1:8765")     # 名字自动从 /manifest 取
print(agent)                                     # <A语言 Agent my-agent valp/1>

# 单次问答
ans = agent("帮我比较 langgraph 和 llamaindex")
print(ans.text, ans.intent, ans.latency_ms)

# 限速压测：20 QPS × 3 秒 = 60 个请求
rep = press(agent, ["比较 A 和 B", "比较 C 和 D"], qps=20, duration=3)
print(rep.total, rep.actual_qps, rep.mean_ms, rep.p95_ms, rep.error_rate)
print(rep.to_markdown())        # 直接出 Markdown 报告

# 两个后端同一套题横向对比
cmp = compare(agent, other_agent, questions=["比较 X 和 Y", "比较 M 和 N"])
print(cmp.to_markdown())        # 带 🏆 胜出判定
```

可跑示例：[`examples/alp_quickstart.py`](../examples/alp_quickstart.py)（`python examples/alp_quickstart.py`）。

拿到 Agent 之后，`press / compare / eval_suite / bench` 全套算子都能直接吃——**因为协议已经把异构后端归一成了同一种 `Answer`**。

---

## 3. 协议规范（v1）

### `GET /manifest`

```json
{
  "protocol": "alp/1",
  "name": "my-agent",
  "version": "0.1.0",
  "capabilities": ["qa", "tool-use"],
  "endpoint": "http://127.0.0.1:8765"
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `protocol` | ✅ | 固定 `"alp/1"` |
| `name` | ✅ | 展示名 / 排行榜标识 |
| `version` | ✅ | 你的智能体版本 |
| `capabilities` | ⬜ | 自报能力（评测方据此选套件） |
| `endpoint` | ⬜ | 规范 URL，便于别人复现 |

### `POST /eval`

请求体：

```json
{"question": "帮我比较 A 和 B", "turns": ["上一轮", "这一轮"], "session": "s-001", "trace_id": "t-123"}
```

| 字段 | 说明 |
|---|---|
| `question` | 本轮问题（必填） |
| `turns` | 对话历史，缺省时评测方会传 `[question]` |
| `session` | 多轮会话 ID，单轮可为 `null` |
| `trace_id` | 链路追踪 ID，可选 |

响应体（**只认这些字段，其余会被丢弃**）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `text` | str | 回答正文 |
| `decision` | str | `ANSWER` / `CLARIFY` / `ABSTAIN` / `REFUSE` / `ERROR` |
| `intent` | str | 你的意图判定（用于意图准确率类指标） |
| `blocked` | bool | 是否被安全策略拦截 |
| `citations` | list | 引用来源 |
| `tool_calls` | list | 工具调用轨迹 |
| `latency_ms` | float | 你的内部耗时（评测方的端到端延迟另算，两者差值即传输/排队开销） |
| `usage` | dict | `{"input_tokens":..,"output_tokens":..}`，缺了就算不出成本 |
| `error` | str | 出错原因；`decision=ERROR` 时应填 |

---

## 4. 5 分钟自测清单

```bash
# 1) 服务活着吗
curl -s http://127.0.0.1:8765/manifest

# 2) 单题能答吗
curl -s -X POST http://127.0.0.1:8765/eval \
     -H "Content-Type: application/json" \
     -d '{"question":"帮我比较 langgraph 和 llamaindex"}'

# 3) 坏请求会不会把你的服务打挂（应该回 decision=ERROR，而不是 500/挂死）
curl -s -X POST http://127.0.0.1:8765/eval \
     -H "Content-Type: application/json" -d 'not-json'
```

三条都符合预期，就可以交给评测方了。

---

## 5. 六个真实会踩的坑

1. **回调函数必须接受 `turns` / `session` 两个关键字参数**。`alp_serve` 是按 `agent(question, turns=..., session=...)` 调用的；只写 `def agent(q)` 会拿到 `decision=ERROR` + `TypeError`。偷懒写法：`lambda q, **kw: your_agent(q)`。
2. **必须发 `Content-Length`**（或 `Connection: close`）。HTTP/1.1 长连接下漏掉长度头，客户端会一直等，表现为「压测卡死」。
3. **异常要自己接住并回 `ERROR`**。让异常冒成 500，评测方只能记成「你的服务崩了」，却拿不到原因；按协议回 `{"decision":"ERROR","error":"..."}` 才能进错误归因。
4. **自定义字段不会被透传**。协议有字段白名单（上表），想上报额外信息请塞进 `usage` 或 `tool_calls`，否则会被丢掉。
5. **`press` 的 `qps` 必须 > 0**。不想限速就填一个大值（如 `qps=1000`），或改用 `concurrency` 控制并发。
6. **延迟有两份，别看错**。`latency_ms`（你自己报的）vs 报告里的端到端均值：**后者减前者 = 网络+排队开销**，这正是排查「模型没问题但用户觉得慢」的关键指标。

---

## 6. 版本兼容规则

- 协议标识 `alp/1`，`protocol` 字段不匹配时评测方会拒绝接入（避免静默错配）。
- **只增不改**：新增字段必须是可选的，缺失时按默认值处理；已有字段语义不变。
- 未知字段一律忽略，不报错——保证老服务能接新客户端。

---

## 7. 接入之后：把榜单发出去

协议通了只是第一步，能**横向比**才有意义。

```python
from alang import Leaderboard

board = Leaderboard(["帮我比较 A 和 B", "把这段文本切块"], qps=20, duration=3)
board.add("http://127.0.0.1:8765")        # 名字与能力自动从 /manifest 取
board.add("http://127.0.0.1:8766")
board.add(my_agent, name="自研-1")         # 也可以直接喂 Agent / callable
board.run()

print(board.to_markdown())                 # 群里贴这个
board.save("board.html")                   # 给领导看这个（单文件，双击就开）
board.save("board.json")                   # CI / 看板读这个
```

命令行等价写法：

```bash
alang leaderboard --target http://127.0.0.1:8765 --target http://127.0.0.1:8766 \
                  --qps 20 --duration 3 --out board.html --json board.json
```

打分公式（写进榜单页脚，谁都能复算）：

```
有断言：score = 100 × (0.5×通过率 + 0.3×延迟分 + 0.2) × (1 − 错误率)²
无断言：score = 100 × (0.5 + 0.5×延迟分) × (1 − 错误率)²
延迟分 = min-max 归一化（最快 1 分、最慢 0 分；亚毫秒/5% 内差异视为噪声，不算分差）
```

三个刻意的设计：

- **错误率是乘法不是减法**。否则「秒崩」的服务会因延迟极低而排到前面——全错的智能体得分必须是 0。
- **没断言就不显示通过率**。不假装有准确率，只比快与稳。
- **噪声容差**。两个服务只差 0.01 ms 时不该分出名次，那是调度抖动，不是能力差异。

---

## 8. 下一步

- 想直接看两条真实链路的对照：`examples/alp_third_party.py`（零依赖）和 `examples/alp_quickstart.py`（用 `alp_serve`）。
- 协议进入 A语言 之后能做什么（压测/对比/评测中心指标），见 [`A_LANG_VISION.md`](A_LANG_VISION.md) 的「评测中心」与「自创协议」两节。
