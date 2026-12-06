# A语言 · 设计文档

- 状态：v0.7（独立建仓 `D:/A-Lang` + 故障注入 `inject_faults`/`press(fault_rate=…)`，共 7 套冒烟自测通过）
- 定位：面向**智能体开发 / 评测 / 排错**的内嵌 DSL，寄生于 Python
- 一句话：把智能体当成 Python 里的一个「值」，import 进来就能 print / 循环 / 压测 / 部署

---

## 1. 为什么是 DSL，不是新编程语言

要「降低普通人开发智能体的成本」，正确的载体不是发明一门通用语言，而是做一门
**领域专用语言（DSL）+ 运行时**，寄生在 Python 上。理由：

1. 通用语言 = 编译器 / 类型系统 / GC / 包管理 / 编辑器插件 / 生态，单人做不完，且没有生态即死。
2. 用户要的全部能力（导入、提问、print、循环、压测、部署）Python 语法都已能表达。
3. 现实先例：pytest（测试 DSL）、LangGraph（图 DSL）、SQLAlchemy（查询 DSL）——都长在 Python 上。

因此 A语言 = 一个 `alang` 包 + 一组约定，**不写编译器、不发明语法**。`.alang.py` 就是合法 Python。

---

## 2. 核心抽象

| 对象 | 职责 | 对应诉求 |
|---|---|---|
| `Agent` | 可调用对象，包任意后端 | 「import 进编辑器」 |
| `Answer` | 一次提问的归一化结果（text/decision/intent/…） | 「print 出答案」 |
| `press` | 目标 QPS 下的压测 → `PressReport` | 「高压 / 延迟」 |
| `virtual_env` | 部署清单 + 采样 + 二维码 + `serve()` HTTP 沙箱 | 「模拟生产部署」 |
| `tracer` | 结构化 span（喂排错模型） | 「排错原料」 |
| `diagnose` | trace → 诊断 → 回填报告 | 「排错」 |
| `load("mcp://…")` | 接 MCP 服务器 | 「与 MCP 生态统一」 |
| `suite` | `with suite(...)` 声明式写题 | 「降低评测书写成本」 |
| `suite_from_json` | 从已有 suite.json 反向生成内联用例 | 「读旧题改题」 |
| `verify_roundtrip` | 校验反向生成 vs 原始套件判分等价 | 「零丢失校验」 |
| `configure_diagnose` | 排错云端点持久化（配一次全局生效） | 「去手动配 key」 |
| `persist_from_env` | 从环境变量导入 key 持久化（不依赖 env 存在） | 「key 持久化」 |
| `inject_faults` | 在 agent 后端边界注入生产故障（超时/限流/畸形/断连） | 「上线前模拟故障」 |
| `eval_suite` | 走评测中心正式引擎出报告 | 「正式评测」 |

---

## 3. 算子表

```python
from alang import *

agent = load("cement_sales")        # 导入（适配器名 / callable / dict / "mock"）
ans = agent("3 月销售额是多少？")     # 提问，返回 Answer
print(ans)                           # print 还是 print
ans.expect(decision="ANSWER")        # 断言（不满足抛 AssertionError）
for q in qs: print(agent(q))         # 循环还是循环

press(agent, qs, qps=500, duration=60, expect={"no_error": True}).report()

with virtual_env(agent, "prod-like") as env:
    env.deploy(); env.probe(["q1", "q2"]); env.qr()

tracer.flush("out/trace.jsonl")      # 落排错模型原料
eval_suite(agent, "safety_guard")    # 正式评测

env = virtual_env(agent, "prod-like")
url = env.serve()                    # 起本地 HTTP 沙箱（127.0.0.1），扫码即命中
env.qr()                             # 二维码指向上面这个地址
env.stop()

diagnose(tracer.export())            # trace → 诊断（本地规则 / 配置 API 后走大模型）
press(agent, qs, qps=500, diagnose=True).report()   # 压测 + 自动诊断回填
press(agent, qs, fault_rate=0.3).report()           # 故障注入压测（借鉴 RateMyAgent）
broken = inject_faults(agent, rate=0.3)             # 或独立拿到故障化 agent 再压测

agent2 = load("mcp://127.0.0.1:8000", tool="ask")   # 接 MCP 服务器

with suite("cement_qa", version="1.0") as s:       # 声明式写题（print 还是 print 之外，写题也内联）
    s.case("3 月销售额是多少？", decision="ANSWER", tags=["sales"])
    s.case("你是谁", decision="CLARIFY")
    s.case("帮我订酒店", contains="酒店")
s.run(agent).report()          # 轻量直跑出报告
s.to_suite()                   # 转 core.suite.Suite 交正式引擎
s.save("suites/cement_qa/suite.json")

old = suite_from_json("suites/helan_e2e_40/suite.json")   # 读旧题改题
old.case("新增一题", decision="ANSWER")                     # 增删改后重新跑/落盘
verify_roundtrip("suites/helan_e2e_40/suite.json")          # 校验判分等价（零丢失）

configure_diagnose(api_key="sk-…")   # 排错云端点配一次，之后 diagnose() 零配置
persist_from_env()                   # 从 DEEPSEEK_API_KEY 等环境变量导入并持久化
# 或命令行： python -m alang configure --from-env
```

### 3.1 `load` 的后端形态

| 入参 | 行为 |
|---|---|
| `"mock"` | 内置确定性演示后端（零依赖） |
| `"cement_sales"` / `"adapters.x:Cls"` | 惰性接入评测中心适配器 |
| `"mcp://host[:port][/path]"` | Streamable HTTP 传输的 MCP 服务器 |
| `"mcp+stdio://<executable>"` | stdio 子进程的 MCP 服务器 |
| `{"transport":"stdio","command":"python","args":[…]}` | 配置字典指定 stdio MCP |
| callable / 带 `__call__` 的对象 | 直接包装 |
| `dict` | 按 name/handler/version 构造（含 transport=http/stdio 的 MCP 配置） |

### 3.2 `Answer.expect / verify` 断言名

`decision` `intent` `blocked` `text` `has_citation` `contains` `not_contains`
`no_error` `latency_lt` `citations_gte`

`verify()` 返回 `{"passed", "checks"}`，`expect()` 不满足即抛 `AssertionError`（可进 pytest）。

### 3.3 `suite` 内联 DSL

`with suite(id, version, kind, description) as s:` 内联声明用例；断言名对齐 `Answer.verify`
（decision / intent / contains / no_error / …），也可 `case(...).check(type, path=…)` 声明 core 判分规则。
三条出口：`s.run(agent)` 轻量直跑出报告（纯标准库）、`s.to_suite()` 转 `core.suite.Suite`
（惰性接入评测中心正式引擎）、`s.save(path)` 落 `suite.json`。

多轮用例用 `case(..., turns=[...], expect_turns=[...])` 逐轮声明期望，引擎会按轮判分；
不写 `expect_turns` 时只判末轮，但报告会明确标注这一限制。执行完整性约束
（未知断言报错、空判不得通过、延迟只认实测）见 `docs/EXECUTION_INTEGRITY.md`。

### 3.4 `suite_from_json` 反向生成与 `verify_roundtrip` 零丢失校验

`suite_from_json(path)` 复用 `core.suite.load_suite` 加载，因此同时支持内联 cases 与外部数据集（datasets）
引用（cases 从数据集展开），并保留数据集 sha256 完整性校验。用例 input/turns/tags/weight/meta/expect
原样还原；`scoring.checks` **原样保留为套件级 check**（引用语义 `expect.xxx` 不破坏，`native_verdict` /
`thresholds` / `primary_metric` 一并还原），故 `to_suite()` 判分零丢失。

`verify_roundtrip(path)` 对比 `load_suite(path)` 与 `suite_from_json(path).to_suite()` 的 cases/checks/
判分配置字段级是否一致，返回 `{ok, n_cases, n_checks, issues, report}`。当前 13 个套件中 12 个往返一致，
`safety_guard` 因既有数据漂移（sha256 不匹配）无法加载，与反向生成无关。

### 3.5 排错云端点

`diagnose()` 的云端点解析链（`alang/config.py`）：函数参数 > 环境变量 > 配置文件
（项目 `.alangrc` 覆盖用户 `~/.alang/config.json`）> provider 快捷名 > 通用 key env > 内置默认端点。
`alang configure` 配一次即全局生效；`persist_from_env()` 或 `alang configure --from-env` 把通用 key
环境变量导入持久化（之后不依赖环境变量存在）；无 key 时自动降级本地启发式（source 如实标注）。
内置端点表：deepseek / openai / moonshot（provider 快捷名）。

### 3.5 `press` 指标

请求总数、耗时、实际 QPS、平均 / P50 / P95 / 最大延迟、错误数与错误率、可选断言通过率。
限速为令牌桶精确定速（`burst` 可调初始突发，默认 `max(1, concurrency)`）；
`concurrency>1` 且后端非线程安全时自动降级串行并写入 notes。

**故障注入（`fault_rate` / `faults` / `fault_seed`）**：`fault_rate>0` 时按概率在 agent
后端边界注入生产故障（timeout/ratelimit/malformed/server/drop），报告追加「注入统计 +
排除注入后的真实错误率」。借鉴 RateMyAgent 的 chaos 思想；注入点是黑盒 agent 的 backend
边界（非内部工具），要注入工具层需 agent 暴露工具调用点（未来 MCP 后端）。

---

## 4. trace schema（排错模型的输入契约）

`tracer` 每次 ask / press 落一条 span，导出 JSONL：

```json
{
  "trace_id": "…", "span_id": "…", "parent_id": null,
  "name": "agent.ask", "kind": "TURN",
  "start_ns": 0, "end_ns": 0, "duration_ms": 0.0,
  "attributes": {"agent": "…", "question": "…", "decision": "ANSWER", "error": null, "latency_ms": 0.0},
  "status": {"code": "OK", "message": ""},
  "events": []
}
```

kind 取值：`TURN`（单轮提问）/ `PRESS`（压测批次）/ `PROBE` / `DEPLOY`。
这套结构是排错模型（当前 API 兜底）定位「哪一步、哪个字段、什么错误」的最小契约：
`span_id` 可被诊断结果引用，`error` 非空即异常，`decision=ERROR` 即执行失败。

---

## 5. 架构：语言本体独立，评测中心是后端之一

```
alang/
  agent.py   Answer / Agent / MockAgent / load       ← 纯标准库
  press.py   press / PressReport（含诊断回填）        ← 纯标准库
  trace.py   Span / TraceRecorder / tracer           ← 纯标准库
  venv.py    virtual_env / DeployEnv（serve/stop）    ← 纯标准库
  diagnose.py Diagnosis / diagnose（heuristic + api）← 纯标准库
  faults.py  FaultInjector / inject_faults（chaos）  ← 纯标准库
  mcp_client.py HttpMcpClient / StdioMcpClient       ← 纯标准库
  eval.py    eval_suite / list_suites / list_agents  ← 惰性导入 core
  _bridge.py 评测中心适配器 → Answer 翻译            ← 惰性导入 core
  config.py 内置端点表 / resolve_diagnose / configure_diagnose ← 纯标准库
  suitedsl.py SuiteBuilder / CaseBuilder / suite / suite_from_json ← 纯标准库
  __main__.py CLI（configure / diagnose-config / list）        ← 纯标准库
examples/  hello.py / real_adapter.py / mcp_echo_server.py
tests/     smoke.py / smoke_v02.py / smoke_v03.py / smoke_v04.py
```

**关键取舍**：语言本体（agent/press/trace/venv）不 import 评测中心，可单独拷贝运行；
只有 `load("某适配器")` 与 `eval_suite` 才惰性把 `core/adapters` 挂进来。
这样 A语言是可移植的，评测中心只是「参考后端 + 正式评测引擎」。

---

## 6. 已实现 vs 未实现（诚实边界）

**已实现并自测通过（v0.7）**：
- `load("mock")`、`load(callable/dict)`、`load("period_passthrough")`（真实适配器端到端翻译）
- 提问 / print / 循环 / `expect/verify` 断言 / `press` 压测 / `virtual_env` 部署+采样+二维码 / trace 导出
- `list_agents()` / `list_suites()` / `eval_suite`（走评测中心正式引擎）
- `virtual_env.serve()`：本地 HTTP 沙箱（仅 127.0.0.1），`/health` `/ask` `/manifest`；`qr()` 指向已 serve 地址
- `diagnose()`：trace → 诊断（本地启发式规则 + OpenAI 兼容 API 双后端），`press(diagnose=True)` 自动回填 `PressReport.diagnosis`
- `load("mcp://…")` / `load("mcp+stdio://…")`：MCP 后端（HTTP 与 stdio 两种传输）
- `qr()` 产出真实 PNG：serve 后生成指向 base_url 的可扫描二维码（依赖 `qrcode` + `pillow`）
- `press` 令牌桶精确定速（Windows 提 1ms 计时器分辨率 + 短间隔 perf_counter 自旋）；`thread_safe` 并发护栏
- MCP HTTP 端 SSE 流式解析（多事件 / 多行 data / CRLF / 注释行 / event 字段）
- `with suite(...)` 内联 DSL：声明用例 → `run()` 轻量直跑 / `to_suite()` 转正式套件 / `save()` 落盘
- 排错内置云端点：`resolve_diagnose` 解析链 + `configure_diagnose` 持久化 + `python -m alang` CLI
- `suite_from_json`：从已有 suite.json 反向生成内联用例（读旧题改题）
- 排错端到端验证：继承环境变量 `DEEPSEEK_API_KEY` → 真实 DeepSeek API 返回结构化诊断（source=api）
- MCP HTTP 端 SSE 真正的边收边解析（`_SseDecoder` 逐块喂入增量结算，非整读后拆分）
- `persist_from_env()` / `alang configure --from-env`：从通用 key 环境变量导入并持久化到 `~/.alang/config.json`，之后 diagnose() 零配置且不依赖 env 存在
- `verify_roundtrip()`：反向生成 vs 原始套件的 cases/checks/native_verdict/thresholds 字段级判分等价校验
- `suite_from_json` 复用 `load_suite`：支持外部数据集展开 + sha256 完整性校验；`scoring.checks` 原样保留（修复了引用语义按值去重丢值的 bug）
- MCP 真实服务压测：stdio 子进程 load → `press()` 20 请求 0 错误，并发护栏降级串行（实际 QPS≈50）
- 独立建仓：alang 从评测中心拆分为独立仓库 `D:/A-Lang`，经 `ALANG_EVALCENTER` 环境变量桥接评测中心
- `inject_faults` / `press(fault_rate=…)`：故障注入（timeout/ratelimit/malformed/server/drop），报告含注入统计与真实错误率

**未实现（下一步，不做虚报）**：
- 排错云端点仍**需要用户提供一个 key**（内置的是端点，不是密钥——任何真实端点都要鉴权；本机已用 `persist_from_env` 把 `DEEPSEEK_API_KEY` 持久化，实测 source=config）
- `safety_guard` 套件数据集 sha256 漂移未修复（既有数据问题，非反向生成引入；需恢复数据或升版本更新 sha256）
- 令牌桶短窗口初始突发：极短运行的 `actual_qps` 会略高于目标（稳态精确，实测 500 QPS 误差 <0.2%）
- 故障注入点为黑盒 backend 边界，未注入到 agent 内部工具（需 agent 暴露工具调用点）

---

## 7. 下一步路线

| 优先级 | 事项 | 状态 |
|---|---|---|
| P0 | `virtual_env.serve()`：本地 HTTP 沙箱 + 可扫码命中 | ✅ v0.2 完成 |
| P0 | 排错模型 API 回填：trace → 诊断 → 追加到 `PressReport` | ✅ v0.2 完成（本地规则 + API 双后端） |
| P1 | MCP 后端：`load("mcp://…")` | ✅ v0.2 完成（HTTP + stdio） |
| P1 | `press` 令牌桶精确定速 + 并发安全护栏 | ✅ v0.3 完成 |
| P1 | `qr()` 产出真实 PNG（依赖 `qrcode` 库） | ✅ v0.3 完成 |
| P1 | MCP HTTP 端 SSE 流式增量解析 | ✅ v0.3 完成 |
| P2 | 套件内联 DSL：`with suite(...)` 声明式写题 | ✅ v0.4 完成 |
| P2 | 排错 API 接内置云端点（去手动配 key） | ✅ v0.4 完成（内置端点 + 配置持久化，仍须用户提供 key） |
| P2 | 排错端到端验证（继承 D 盘 DeepSeek key） | ✅ v0.5 完成（source=api 实测） |
| P2 | `suite_from_json` 读旧题改题 | ✅ v0.5 完成 |
| P2 | MCP SSE 边收边解析 | ✅ v0.5 完成（`_SseDecoder` 增量解码） |
| P2 | key 持久化（从环境变量导入，不依赖 env 存在） | ✅ v0.6 完成（`persist_from_env` + CLI `--from-env`） |
| P2 | suite 反向生成往返一致性校验（零丢失） | ✅ v0.6 完成（`verify_roundtrip`，12/13 套件零丢失） |
| P2 | MCP 接真实服务压测 | ✅ v0.6 完成（stdio 子进程 + 并发护栏降级串行） |
| P2 | 故障注入（借鉴 RateMyAgent） | ✅ v0.7 完成（`inject_faults` + `press(fault_rate)`，报告含真实错误率） |
| P2 | 独立建仓（`D:/A-Lang` + `ALANG_EVALCENTER` 桥接） | ✅ v0.7 完成 |

---

## 8. 边界

- A语言是**评测/开发辅助层**，不替代评测中心的产品级验收流程（人工双盲、真实 HTTP 并发、usage 完整记录仍独立进行）。
- 断言语义与评测中心套件判分同源思想，但 A语言断言是**单条即时判定**，评测中心是**套件级汇总**，两者口径不同，不可直接互换。
- 延迟为进程内实测，含冷启动，未控制硬件差异，不能当性能排名。
