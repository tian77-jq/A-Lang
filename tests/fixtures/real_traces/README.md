# Real trace fixtures (2026-12-22)

These are real, sanitized trace captures produced by `scripts/verify_real_trace.py` on 2026-12-22.
Both runs used the same task and model (`qwen-plus` via DashScope) and include no API keys.

| Fixture | Framework | Version | Spans | `observe --trace-format auto` |
|---|---|---:|---:|---|
| `openai-agents_raw.json` | OpenAI Agents SDK | 0.29.0 | 7 | 96.0 / A |
| `langgraph_raw.json` | LangGraph | 1.3.5 | 9 | 96.0 / A |

Regression coverage lives in `tests/smoke_v54.py` (format detection, adapter output,
auto-vs-explicit parity, input immutability, and malformed-input handling).