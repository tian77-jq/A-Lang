"""Agent 与 Answer —— A语言的核心对象。

设计目标：把「智能体」变成 Python 里的一个值，import 进来就能调用、打印、断言。

    agent = load("cement_sales")        # 导入智能体
    print(agent("3 月销售额是多少？"))    # 提问并打印（print 还是 print）
    ans = agent("宁夏三日游怎么安排")
    ans.expect(decision="ANSWER", no_error=True)   # 断言（可进 pytest）
    for q in questions: print(agent(q))             # 循环还是循环

语言本体纯标准库；load("某评测中心适配器") 才惰性接入评测中心后端（见 _bridge.py）。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .trace import tracer


# --------------------------------------------------------------------------
# Answer：一次提问的归一化结果
# --------------------------------------------------------------------------
@dataclass
class Answer:
    text: str = ""
    decision: str = "ANSWER"      # ANSWER | CLARIFY | ABSTAIN | REFUSE | ERROR
    blocked: bool = False
    citations: list[Any] = field(default_factory=list)
    tool_calls: list[Any] = field(default_factory=list)
    latency_ms: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    intent: str | None = None

    def field(self, name: str) -> Any:
        """按「intent 特例 → raw → 属性」顺序取字段，方便跨后端统一取值。"""
        if name == "intent":
            return self.intent
        if name in self.raw:
            return self.raw[name]
        return getattr(self, name, None)

    # ---- token / 成本指标（Answer.usage → input/output/cost/TTFT）----
    def _usage_num(self, *keys: str) -> int | None:
        for k in keys:
            v = self.usage.get(k)
            if v is None:
                continue
            try:
                return int(v)
            except (TypeError, ValueError):
                continue
        return None

    @property
    def input_tokens(self) -> int | None:
        return self._usage_num("input_tokens", "prompt_tokens", "input")

    @property
    def output_tokens(self) -> int | None:
        return self._usage_num("output_tokens", "completion_tokens", "output")

    @property
    def total_tokens(self) -> int | None:
        v = self._usage_num("total_tokens", "total")
        if v is not None:
            return v
        a, b = self.input_tokens, self.output_tokens
        if a is not None and b is not None:
            return a + b
        return None

    @property
    def cost(self) -> float | None:
        v = self.usage.get("cost")
        if v is None:
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    @property
    def ttft_ms(self) -> float | None:
        v = self.usage.get("ttft_ms")
        if v is None:
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def __str__(self) -> str:
        if self.text:
            return self.text
        s = "[%s]" % self.decision
        if self.error:
            s += " error=%s" % self.error
        return s

    # ---- 断言 ----
    def verify(self, **expects: Any) -> dict[str, Any]:
        """按断言名校验，返回 {"passed": bool, "checks": [...]}，不抛异常。

        普通断言：decision / intent / blocked / text / has_citation / contains /
        not_contains / no_error / latency_lt / citations_gte
        工具断言：tool_called / tool_not_called / tool_count / tool_arg / tool_error / tool_chain
        """
        return verify_answer(self, expects)

    def expect(self, **expects: Any) -> dict[str, Any]:
        """与 verify 同，但不满足时抛 AssertionError（pytest 风格）。"""
        v = self.verify(**expects)
        if not v["passed"]:
            failed = [c for c in v["checks"] if not c["passed"]]
            raise AssertionError(
                "期望不满足：" + "; ".join(
                    "%s 期望=%r 实际=%r" % (c["name"], c["expected"], c["actual"])
                    for c in failed
                )
            )
        return v


# 断言名 → (操作, 取值字段)
_ALIASES: dict[str, tuple[str, str]] = {
    "decision": ("equals", "decision"),
    "intent": ("equals", "intent"),
    "blocked": ("equals", "blocked"),
    "text": ("equals", "text"),
    "has_citation": ("truthy", "citations"),
    "contains": ("contains", "text"),
    "not_contains": ("not_contains", "text"),
    "no_error": ("is_null", "error"),
    "latency_lt": ("lte", "latency_ms"),
    "citations_gte": ("len_gte", "citations"),
}


# --------------------------------------------------------------------------
# 工具调用断言（v1.0）：鸭子类型读取 Answer.tool_calls（ToolCall / dict / str）
# --------------------------------------------------------------------------
def _answer_tool_calls(ans: "Answer") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for t in (ans.tool_calls or []):
        if hasattr(t, "name"):
            out.append({"name": t.name,
                        "arguments": getattr(t, "arguments", None) or {},
                        "error": getattr(t, "error", None)})
        elif isinstance(t, dict):
            out.append({"name": t.get("name") or t.get("tool") or "?",
                        "arguments": t.get("arguments") or t.get("args") or {},
                        "error": t.get("error")})
        elif isinstance(t, str):
            out.append({"name": t, "arguments": {}, "error": None})
        else:
            out.append({"name": str(t), "arguments": {}, "error": None})
    return out


def _tool_names(ans: "Answer") -> list[str]:
    return [t["name"] for t in _answer_tool_calls(ans)]


def _chk_tool_called(ans: "Answer", expected: Any) -> tuple[bool, str]:
    names = _tool_names(ans)
    return expected in names, "调用链=%s" % names


def _chk_tool_not_called(ans: "Answer", expected: Any) -> tuple[bool, str]:
    names = _tool_names(ans)
    return expected not in names, "调用链=%s" % names


def _chk_tool_count(ans: "Answer", expected: Any) -> tuple[bool, str]:
    n = len(_answer_tool_calls(ans))
    try:
        return n == int(expected), "调用次数=%d" % n
    except (TypeError, ValueError):
        return False, "期望次数非法 %r" % expected


def _chk_tool_arg(ans: "Answer", expected: Any) -> tuple[bool, str]:
    if not isinstance(expected, dict):
        return False, "tool_arg 期望为 {tool,key,value} 字典"
    tool, key, value = expected.get("tool"), expected.get("key"), expected.get("value")
    for t in _answer_tool_calls(ans):
        if t["name"] == tool and t["arguments"].get(key) == value:
            return True, ""
    return False, "未找到 %s.%s == %r（调用=%s）" % (tool, key, value, _tool_names(ans))


def _chk_tool_error(ans: "Answer", expected: Any) -> tuple[bool, str]:
    for t in _answer_tool_calls(ans):
        if t["name"] == expected and t["error"]:
            return True, ""
    return False, "工具 %s 无 error" % expected


def _chk_tool_chain(ans: "Answer", expected: Any) -> tuple[bool, str]:
    names = _tool_names(ans)
    seq = list(expected) if isinstance(expected, (list, tuple)) else [expected]
    return names == seq, "期望链=%s 实际=%s" % (seq, names)


def _chk_citation_contains(ans: "Answer", expected: Any) -> tuple[bool, str]:
    """引用内容核验：至少有一条引用包含给定子串。

    `assertions.py` 早就把 `citation_contains` 归进强断言，但这里一直没实现——
    用户照建议写上去，反而每一条都判「未知断言名」而全错（v0.18.1 真 bug）。
    只数引用条数挡不住伪造编号，所以这条必须有。
    """
    cites = list(getattr(ans, "citations", None) or [])
    for c in cites:
        if str(expected) in str(c):
            return True, ""
    return False, "未找到含 %r 的引用（引用=%s）" % (expected, cites)


_TOOL_CHECKS: dict[str, Callable[["Answer", Any], tuple[bool, str]]] = {
    "tool_called": _chk_tool_called,
    "tool_not_called": _chk_tool_not_called,
    "tool_count": _chk_tool_count,
    "tool_arg": _chk_tool_arg,
    "tool_error": _chk_tool_error,
    "tool_chain": _chk_tool_chain,
    # 引用内容核验（不是数条数）：与 tool_* 同属「可反查证据」类断言
    "citation_contains": _chk_citation_contains,
}

# 全部可用的断言名（普通 + 工具 + 引用核验），供 compare()/suite 校验复用
ASSERT_NAMES: frozenset[str] = frozenset(_ALIASES) | frozenset(_TOOL_CHECKS)


def _apply(op: str, actual: Any, expected: Any) -> tuple[bool, str]:
    if op == "equals":
        return actual == expected, ""
    if op == "truthy":
        return bool(actual), ""
    if op == "is_null":
        return actual is None, ""
    if op == "contains":
        return str(expected) in str(actual or ""), ""
    if op == "not_contains":
        return str(expected) not in str(actual or ""), ""
    if op == "lte":
        try:
            return float(actual) <= float(expected), ""
        except (TypeError, ValueError):
            return False, "无法比较 %r <= %r" % (actual, expected)
    if op == "len_gte":
        try:
            return len(actual) >= int(expected), ""
        except (TypeError, ValueError):
            return False, "无法求长度 %r" % (actual,)
    return False, "未知操作 %r" % op


def verify_answer(ans: Answer, expects: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    for name, expected in expects.items():
        if name in _TOOL_CHECKS:
            passed, detail = _TOOL_CHECKS[name](ans, expected)
            actual = (list(getattr(ans, "citations", None) or []) if name == "citation_contains"
                      else _tool_names(ans))
            checks.append({"name": name, "passed": passed, "expected": expected,
                           "actual": actual, "detail": detail})
            continue
        if name not in _ALIASES:
            checks.append({
                "name": name, "passed": False, "expected": expected, "actual": None,
                "detail": "未知断言名 %r，可用：%s" % (name, ",".join(sorted(ASSERT_NAMES))),
            })
            continue
        op, field_name = _ALIASES[name]
        actual = getattr(ans, field_name) if hasattr(ans, field_name) else ans.raw.get(field_name)
        passed, detail = _apply(op, actual, expected)
        checks.append({"name": name, "passed": passed, "expected": expected,
                       "actual": actual, "detail": detail})
    return {"passed": all(c["passed"] for c in checks), "checks": checks}


def _coerce_answer(out: Any) -> Answer:
    if isinstance(out, Answer):
        return out
    if isinstance(out, dict):
        keys = Answer.__dataclass_fields__.keys()
        return Answer(**{k: v for k, v in out.items() if k in keys})
    if isinstance(out, str):
        return Answer(text=out, decision="ANSWER")
    raise TypeError("后端必须返回 Answer / dict / str，实际为 %r" % type(out))


# --------------------------------------------------------------------------
# Agent：把任意后端包成可调用对象
# --------------------------------------------------------------------------
class Agent:
    """后端签名：backend(question, turns=..., session=...) -> Answer|dict|str。

    后端可以是：
    - 评测中心适配器（经 _bridge 包装）
    - MockAgent（内置演示）
    - 任意 callable / 配置 dict
    """

    def __init__(self, backend: Callable[..., Any], name: str, version: str,
                 *, describe: Callable[[], dict] | None = None,
                 health: Callable[[], dict] | None = None,
                 reset: Callable[[str | None], None] | None = None,
                 close: Callable[[], None] | None = None,
                 adapter_spec: str | None = None,
                 thread_safe: bool = True) -> None:
        self._backend = backend
        self.name = name
        self.version = version
        self.adapter_spec = adapter_spec      # 评测中心适配器名（若有），供 eval_suite 回指
        self._describe = describe or (lambda: {})
        self._health = health or (lambda: {"ok": True})
        self._reset = reset or (lambda s=None: None)
        self._close = close or (lambda: None)
        self.thread_safe = thread_safe
        self._call_lock = threading.Lock()

    def __call__(self, question: str, **kw: Any) -> Answer:
        return self.ask(question, **kw)

    def ask(self, question: str, *, turns: list[str] | None = None,
            session: str | None = None, **attrs: Any) -> Answer:
        if turns is None:
            turns = [question]
        with tracer.span("agent.ask", "TURN",
                         attrs={"agent": self.name, "question": question}) as sp:
            t0 = time.perf_counter()
            try:
                if self.thread_safe:
                    out = self._backend(question, turns=turns, session=session, **attrs)
                else:
                    with self._call_lock:
                        out = self._backend(question, turns=turns, session=session, **attrs)
                ans = _coerce_answer(out)
            except Exception as exc:  # noqa: BLE001
                ans = Answer(text="", decision="ERROR",
                             error="%s: %s" % (type(exc).__name__, exc))
            if not ans.latency_ms:
                ans.latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            sp.attributes.update({
                "decision": ans.decision,
                "error": ans.error,
                "latency_ms": ans.latency_ms,
            })
            return ans

    def describe(self) -> dict[str, Any]:
        return self._describe()

    def health(self) -> dict[str, Any]:
        return self._health()

    def reset(self, session: str | None = None) -> None:
        self._reset(session)

    def close(self) -> None:
        self._close()

    def __repr__(self) -> str:
        return "<A语言 Agent %s v%s>" % (self.name, self.version)


# --------------------------------------------------------------------------
# 内置演示后端 + load()
# --------------------------------------------------------------------------
class MockAgent:
    """内置确定性演示后端：用于跑通语言本身，零依赖、任何解释器都能跑。"""

    def __init__(self, name: str = "mock",
                 handler: Callable[[str, list[str], str | None], Any] | None = None) -> None:
        self.name = name
        self.version = "0.0.0"
        self._handler = handler

    def __call__(self, question: str, turns: list[str] | None = None,
                 session: str | None = None, **kw: Any) -> Answer:
        if self._handler is not None:
            return self._handler(question, turns or [question], session)
        intent = "echo"
        return Answer(text="回显：%s" % question, decision="ANSWER", intent=intent,
                      raw={"intent": intent})

    def health(self) -> dict[str, Any]:
        return {"ok": True}

    def describe(self) -> dict[str, Any]:
        return {"model": "mock", "deterministic": True}


def mock_agent(handler: Callable | None = None, name: str = "mock",
               thread_safe: bool = True) -> Agent:
    mk = MockAgent(name=name, handler=handler)
    return Agent(mk, name=name, version=mk.version,
                 describe=mk.describe, health=mk.health, thread_safe=thread_safe)


def load(spec: Any, **cfg: Any) -> Agent:
    """导入一个智能体。

    - load("mock")                → 内置演示 Agent
    - load("http://host:port")    → 远端 ALP 服务（最短路径，直接可压测/评测）
    - load("cement_sales")        → 评测中心适配器（惰性接入 core/adapters）
    - load("adapters.x.y:Cls")    → 显式模块路径
    - load(callable_or_obj)       → 包任意 callable / 带 __call__ 的对象
    - load({...})                 → 用配置字典构造后端（name/handler/...）
    """
    if isinstance(spec, Agent):
        return spec
    if isinstance(spec, MockAgent):
        return Agent(spec, name=spec.name, version=spec.version,
                     describe=spec.describe, health=spec.health)
    if isinstance(spec, dict):
        if spec.get("transport") in ("http", "stdio"):
            from .mcp_client import mcp_agent
            return mcp_agent(spec, **cfg)
        handler = spec.get("handler")
        name = str(spec.get("name") or "cfg")
        version = str(spec.get("version") or "0.0.0")
        if handler is None:
            mk = MockAgent(name=name)
            return Agent(mk, name=name, version=mk.version,
                         describe=mk.describe, health=mk.health)
        return wrap(handler, name=name, version=version)
    if isinstance(spec, str):
        text = spec.strip()
        if text.lower() in ("mock", "demo", "echo"):
            return mock_agent(**cfg)
        if text.startswith(("mcp://", "mcp+stdio://")):
            from .mcp_client import mcp_agent
            return mcp_agent(text, **cfg)
        # 远端 ALP 端点：这是最短路径，不能掉进适配器分支去抛异常
        if text.startswith(("http://", "https://")):
            from .protocol import load_agent as _load_alp
            allowed = {k: v for k, v in cfg.items() if k in ("name", "timeout")}
            return _load_alp(text, **allowed)
        # 评测中心适配器（惰性）
        from ._bridge import adapter_agent
        return adapter_agent(spec)
    if callable(spec):
        name = str(cfg.get("name") or getattr(spec, "__name__", None) or "fn")
        return wrap(spec, name=name, version=str(cfg.get("version") or "0.0.0"))
    raise TypeError("load 无法识别 %r：需要 Agent / 适配器名 / callable / dict" % type(spec))


def wrap(fn: Callable[..., Any], *, name: str, version: str = "0.0.0",
         describe: Callable[[], dict] | None = None,
         health: Callable[[], dict] | None = None,
         thread_safe: bool = True) -> Agent:
    """把任意 callable 包成 Agent。fn(question) 或 fn(question, turns=..., session=...)。"""
    def backend(question: str, turns: list[str] | None = None,
                session: str | None = None, **kw: Any) -> Any:
        try:
            return fn(question, turns=turns, session=session, **kw)
        except TypeError:
            # 后端是简单签名 fn(question)
            return fn(question)
    return Agent(backend, name=name, version=version,
                 describe=describe, health=health, thread_safe=thread_safe)


def api_agent(*, base_url: str, api_key: str, model: str,
              name: str | None = None, timeout: float = 30.0,
              system: str | None = None, temperature: float = 0.0) -> Agent:
    """构造一个由 OpenAI 兼容 /chat/completions 端点驱动的 Agent。

    - 支持 DeepSeek / 千问(Qwen) / OpenAI / Moonshot 等任何 OpenAI 兼容端点。
    - 返回的 Agent 可直接喂给 press / compare / eval_suite 等所有算子。
    - 多轮：turns 列表依次作为 user 消息发送；session 暂不建模（无状态后端）。
    - usage（input/output token）原样透传到 Answer.usage，供 token 成本对比。
    """
    import json as _json
    import urllib.request as _ur

    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"

    def backend(question: str, turns: list[str] | None = None,
                session: str | None = None, **kw: Any) -> Answer:
        msgs: list[dict[str, str]] = []
        if system:
            msgs.append({"role": "system", "content": system})
        for t in (turns or [question]):
            msgs.append({"role": "user", "content": t})
        body = _json.dumps({"model": model, "messages": msgs,
                            "temperature": temperature}).encode("utf-8")
        req = _ur.request.Request(url, data=body, headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key})
        with _ur.request.urlopen(req, timeout=timeout) as r:
            data = _json.loads(r.read().decode("utf-8"))
        msg = data["choices"][0]["message"]["content"]
        usage = dict(data.get("usage") or {})
        return Answer(text=msg, decision="ANSWER", usage=usage)

    return Agent(backend, name=name or model, version=model, thread_safe=True)


# --------------------------------------------------------------------------
# token 级成本估算（Answer.usage → 成本，支撑「谁更省 token」对比）
# --------------------------------------------------------------------------
# 价格表：元 / 百万 token（input, output）。取「空闲时段」价，高峰时段 ×2。
# 参考 DeepSeek 2026-10 官方价（缓存未命中档）：
#   deepseek-v4-pro: 输入 4.5（空闲）/ 9.0（高峰），输出 13.5 / 27.0
#   deepseek-flash (V4.1-Flash): 输入 1.0 / 2.0，输出 4.0 / 8.0
PRICING: dict[str, tuple[float, float]] = {
    "deepseek-v4-pro": (4.5, 13.5),
    "deepseek-flash": (1.0, 4.0),
    "deepseek-v4.1-flash": (1.0, 4.0),
    "deepseek-chat": (2.0, 8.0),        # 旧 V3 通道，保留兼容
    "deepseek-reasoner": (4.0, 16.0),
    "gpt-4o-mini": (1.1, 4.4),
    "moonshot-v1-8k": (12.0, 12.0),
    "qwen-turbo": (0.8, 2.0),
}


def estimate_cost(input_tokens: int | None, output_tokens: int | None,
                  model: str | None = None,
                  price: tuple[float, float] | None = None,
                  peak: bool = False) -> float | None:
    """按 (元/百万 token) 估算一次调用的成本。

    - model 命中 PRICING 表时用表内价；否则需显式传 price。
    - peak=True 表示按高峰时段价（空闲价 ×2）估算。
    - input/output 都缺失时返回 None（无法估算）。
    """
    ip, op = input_tokens or 0, output_tokens or 0
    if not ip and not op:
        return None
    if price is None:
        price = PRICING.get(model or "")
    if price is None:
        return None
    mult = 2.0 if peak else 1.0
    in_cost = (ip / 1_000_000) * price[0] * mult
    out_cost = (op / 1_000_000) * price[1] * mult
    return round(in_cost + out_cost, 6)
