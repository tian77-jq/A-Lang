# 🚀 A-Lang — One internal DSL for Agent Dev, Eval, Chaos & Diagnosis

> **"Write agents like Python. Test them like a production system."**
>
> A-Lang is a **Python-embedded Domain-Specific Language (Internal DSL)** that collapses
> **agent registration · dataset binding · evaluation · fault-injection stress testing · diagnosis**
> into one minimal, composable workflow — **no compiler, no new syntax, just Python.**

<p align="center">
  <img src="https://img.shields.io/badge/version-0.7.0-blue" alt="version">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="license">
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="python">
  <img src="https://img.shields.io/badge/dependencies-zero_(stdlib)-brightgreen" alt="dependencies">
</p>

---

## 💡 The gap A-Lang fills

The agent ecosystem is fragmented: you *build* an agent in one framework, then hand-roll
hundreds of lines of concurrency + scoring glue just to *test* it.

| Category | Example projects | What's missing |
|---|---|---|
| DSL, no eval/stress | Nexa (AGPL-3.0), AgentScript (closed runtime) | evaluation + stress |
| Eval, no DSL | AgentCompass, EvalScope, ageval | DSL + stress |
| Stress, no eval-DSL | RateMyAgent, agentstorm | eval + DSL |

**A-Lang is the one form that unifies `DSL + evaluation + stress + judge + data flywheel`.**
A full competitive mapping lives in [`docs/A_LANG_COMPETITIVE.md`](docs/A_LANG_COMPETITIVE.md).

---

## ✨ Core features (v0.7)

- **Minimalist DSL** — `load()` an agent and you can `print` / `for` / `press` / `eval` it like a native Python value.
- **Fault injection (chaos engineering)** — simulate real-world production failures
  (`timeout` / `ratelimit` / `malformed` / `server` / `drop`) with a single `fault_rate=0.3`.
- **Precise token-bucket rate limiting** — high-resolution pacing for stress runs (Windows high-res timer aware).
- **Hybrid judge system** — local heuristic rules **or** any OpenAI-compatible API (DeepSeek, Moonshot, OpenAI…)
  with key persistence (`~/.alang/config.json`) and source tracing.
- **MCP client** — `mcp://` (HTTP) and `mcp+stdio://` transports with **SSE streaming, decode-as-you-receive**.
- **Declarative suites** — `with suite("name")` for writing cases; `suite_from_json()` to import legacy suites;
  `verify_roundtrip()` to prove the round-trip is lossless.
- **Zero required dependencies** — pure Python standard library; only the optional `qr()` PNG needs `qrcode`.

---

## 📦 Quick start

```bash
pip install -e .        # then `import alang` works globally
```

```python
from alang import *

# 1. Register / load an agent (mock | callable | dict | mcp:// | mcp+stdio:// | eval-center adapter)
agent = load("mock")
print(agent("Plan a 3-day trip to Ningxia"))      # print is still print

# 2. Declaratively author cases
with suite("travel_qa") as s:
    s.case("Where to stay in Yinchuan?", decision="ANSWER")
    s.case("Budget for 2 people", decision="ANSWER")
s.run(agent).report()

# 3. One-line high-concurrency stress test + 30% fault injection
press(agent, questions, qps=500, duration=60, fault_rate=0.3).report()

# 4. Trace → diagnose (local heuristics or a remote judge API)
diagnose(tracer.export())

# 5. Simulate a production deployment
with virtual_env(agent, "prod-like") as env:
    env.serve()
    env.qr()
```

> To attach your private eval-center backends / suites, point `ALANG_EVALCENTER` at its root —
> then `load("cement_sales")`, `eval_suite(agent, "safety_guard")`, `list_suites()`, `list_agents()` light up.

---

## 🧰 API surface

| Area | Exports |
|---|---|
| Agent | `Agent`, `Answer`, `MockAgent`, `load`, `mock_agent`, `wrap` |
| Stress | `press`, `PressReport` |
| Compare | `compare`, `CompareReport` |
| Tracing | `tracer`, `TraceRecorder`, `Span` |
| Deploy | `virtual_env`, `DeployEnv` |
| Diagnosis | `diagnose`, `Diagnosis`, `TAXONOMY` |
| Fault injection | `inject_faults`, `FaultInjector`, `FAULT_TYPES` |
| Judge config | `configure_diagnose`, `resolve_diagnose`, `persist_from_env` |
| MCP | `mcp_agent` |
| Suites | `suite`, `SuiteBuilder`, `CaseBuilder`, `suite_from_json`, `verify_roundtrip` |
| Eval center | `eval_suite`, `list_suites`, `list_agents` |

CLI: `python -m alang configure --from-env` · `diagnose-config` · `list suites|agents`

---

## 🗺️ Roadmap

- [x] **v0.7** — Fault injection, independent repository, MCP SSE streaming, round-trip verification
- [x] **v0.8 (partial)** — Framework comparison (`compare()`: run N backends over one question set, ranked by pass-rate / latency / error-rate)
- [ ] **v0.8** — Token-level cost metrics (`Answer.usage` → TTFT / cost per run)
- [ ] **v0.9** — Checkpoint & resume for long-running evals (incremental results to disk)
- [ ] **v1.0** — Release to PyPI

---

## 🛡️ License & architecture

- **License:** [MIT](LICENSE) — deliberately avoiding the AGPL-3.0 copyleft contamination carried by Nexa.
- **Architecture:** Internal DSL. We lean on Python decorators + context managers, so native `print`/`for`/control flow just work.

---

## 📁 Layout

```
alang/      the language itself (pure stdlib)
examples/   hello · real_adapter · mcp_echo_server
tests/      9 suites green: smoke → smoke_v08 + acceptance.py
            smoke / v02 / v07 run zero-dep out of the box;
            v03 needs the optional `qrcode` extra;
            v04–v06 attach your private eval center via ALANG_EVALCENTER.
docs/       A_LANG.md (design) · A_LANG_COMPETITIVE.md (competitive survey)
```

---

## 🇨🇳 一句话简介

A-Lang 是一门寄生在 Python 上的内嵌 DSL：把智能体当成一个「值」`load()` 进来，
就能 `print` / `for` / `press` / `eval` —— 注册、数据集绑定、金标评测、并发压测、故障注入、判官诊断，一行一个动作。
核心零依赖、纯标准库，MIT 开源。
