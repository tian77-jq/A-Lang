"""A-Lang 本地工作台后端 —— 纯标准库 http.server 起的 JSON API。

`python -m alang serve` 启动后浏览器打开即用（A-Lang Studio 本地版）：
- 配置自己的大模型 API（DeepSeek / 千问 / OpenAI / Moonshot …）
- 载入数据集、选评测范式（压测 / 框架对比 / 切片 / 知识库 / 检索加速）、点运行、看报告
- 浏览检索加速算法（降维 / 聚类 / IVF / PQ）与「应用型介绍」

设计：零第三方依赖；ThreadingHTTPServer 每请求一线程，可并发；后端复用内核，
个人本地部署或企业私有化都可直接起。
"""
from __future__ import annotations

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import __version__
from .agent import api_agent, load
from .config import BUILTIN_ENDPOINTS, configure_diagnose, resolve_diagnose
from .webui import INDEX_HTML


# --------------------------------------------------------------------------
# 报告序列化（dataclass → JSON 友好的 dict）
# --------------------------------------------------------------------------
def _press_dict(rep: Any) -> dict[str, Any]:
    return {
        "agent": rep.agent, "total": rep.total, "duration_s": rep.duration_s,
        "actual_qps": rep.actual_qps, "errors": rep.errors,
        "error_rate": rep.error_rate, "mean_ms": rep.mean_ms,
        "p50_ms": rep.p50_ms, "p95_ms": rep.p95_ms, "max_ms": rep.max_ms,
        "pass_rate": rep.pass_rate, "passed": rep.passed,
        "total_tokens": rep.total_tokens, "total_cost": rep.total_cost,
        "avg_ttft_ms": rep.avg_ttft_ms, "notes": rep.notes,
    }


def _compare_dict(rep: Any) -> dict[str, Any]:
    rows = []
    for r in rep.rows:
        rows.append({
            "name": r.name, "version": r.version, "total": r.total,
            "passed": r.passed, "errors": r.errors,
            "pass_rate": round(r.pass_rate, 4), "error_rate": round(r.error_rate, 4),
            "mean_ms": r.mean_ms, "p50_ms": r.p50_ms, "p95_ms": r.p95_ms,
            "total_tokens": r.total_tokens, "cost": r.cost,
            "actual_qps": r.actual_qps, "asserted": r.asserted,
        })
    w = rep.winner
    return {
        "mode": rep.mode, "n_questions": rep.n_questions, "repeat": rep.repeat,
        "rows": rows,
        "winner": ({"name": w.name, "pass_rate": round(w.pass_rate, 4),
                    "actual_qps": w.actual_qps, "mean_ms": w.mean_ms} if w else None),
    }


def _leaderboard_dict(board: Any) -> dict[str, Any]:
    rows = []
    for r in board.rows:
        rows.append({
            "rank": r.rank, "name": r.name, "version": r.version,
            "score": r.score,
            "pass_rate": (round(r.pass_rate, 4) if r.asserted else None),
            "error_rate": round(r.error_rate, 4),
            "mean_ms": r.mean_ms, "p50_ms": r.p50_ms, "p95_ms": r.p95_ms,
            "actual_qps": r.actual_qps, "total": r.total, "passed": r.passed,
            "errors": r.errors, "asserted": r.asserted,
        })
    w = board.winner
    return {
        "questions": board.questions, "qps": board.qps, "duration": board.duration,
        "rows": rows,
        "winner": ({"name": w.name, "score": w.score} if w else None),
    }


def _diagnose_dict(d: Any) -> dict[str, Any]:
    data = d.to_dict()
    return {k: data.get(k) for k in (
        "category", "taxonomy", "span_id", "confidence", "root_cause",
        "fix", "source", "affected", "raw",
    )}


def _resolve_agent(spec: Any) -> Any:
    """把前端传来的 agent spec 解析成 Agent。

    - "mock" / {"type":"mock"} → 内置演示
    - {"type":"api", base_url?, api_key?, model?, provider?, name?} → API 驱动（DeepSeek/千问…）
    - {"type":"mcp", url} → MCP 后端
    """
    if spec == "mock" or (isinstance(spec, dict) and spec.get("type") == "mock"):
        return load("mock")
    if isinstance(spec, dict) and spec.get("type") == "api":
        b, k, m, _src = resolve_diagnose(
            base_url=spec.get("base_url"), api_key=spec.get("api_key"),
            model=spec.get("model"), provider=spec.get("provider"))
        if not k:
            raise ValueError("未配置 API key，请先在「模型配置」里填 key")
        return api_agent(base_url=b or "", api_key=k, model=m,
                         name=str(spec.get("name") or m))
    if isinstance(spec, dict) and spec.get("type") == "mcp":
        from .mcp_client import mcp_agent
        return mcp_agent(spec.get("url") or "")
    return load(spec)


# --------------------------------------------------------------------------
# 范式执行器
# --------------------------------------------------------------------------
def _run_press(p: dict[str, Any]) -> dict[str, Any]:
    from .press import press
    agent = _resolve_agent(p.get("agent", "mock"))
    questions = [str(q) for q in (p.get("questions") or [])]
    if not questions:
        raise ValueError("压测需要 questions（至少 1 条）")
    rep = press(agent, questions, qps=float(p.get("qps", 10)),
                duration=p.get("duration"), concurrency=int(p.get("concurrency", 1)),
                fault_rate=float(p.get("fault_rate", 0)), expect=p.get("expect"))
    return {"report": _press_dict(rep), "markdown": rep.to_markdown()}


def _run_compare(p: dict[str, Any]) -> dict[str, Any]:
    from .compare import compare
    specs = [str(s) for s in (p.get("agents") or [])]
    if not specs:
        # 默认拿 mock 比 mock 是无意义的「自己比自己」，宁可报清楚要传什么
        raise ValueError("框架对比需要 agents（至少 2 个不同后端），例如 "
                         "{\"agents\": [\"mock\", \"echo\"]}")
    if len(set(specs)) < 2:
        raise ValueError("框架对比需要至少 2 个不同后端，收到 %r" % specs)
    agents = [_resolve_agent(s) for s in specs]
    questions = list(p.get("questions") or [])
    if not questions:
        raise ValueError("框架对比需要 questions")
    mode = p.get("mode", "serial")
    kw: dict[str, Any] = {}
    if mode == "press":
        kw.update(qps=float(p.get("qps", 10)), duration=p.get("duration"),
                  concurrency=int(p.get("concurrency", 1)))
    rep = compare(*agents, questions=questions, mode=mode, **kw)
    return {"report": _compare_dict(rep), "markdown": rep.to_markdown()}


def _run_chunking(p: dict[str, Any]) -> dict[str, Any]:
    from .rag import eval_chunking
    docs = p.get("docs")
    queries = [(str(q), str(g)) for q, g in (p.get("queries") or [])]
    if not docs or not queries:
        raise ValueError("切片评测需要 docs 与 queries[(q, gold)]")
    chunkers = p.get("chunkers") or ["fixed", "sentence"]
    terms = p.get("ontology_terms") or p.get("ontology")
    reports = eval_chunking(docs, queries, chunkers=chunkers, k=int(p.get("k", 3)),
                            ontology_terms=terms)
    return {"report": [r.to_dict() for r in reports],
            "markdown": "\n\n".join(r.to_markdown() for r in reports)}


def _run_kb(p: dict[str, Any]) -> dict[str, Any]:
    from .rag import eval_knowledge_base
    docs = p.get("docs")
    if not docs:
        raise ValueError("知识库评测需要 docs")
    queries = [(str(q), str(g)) for q, g in (p.get("queries") or [])] or None
    rep = eval_knowledge_base(
        docs, name=str(p.get("name", "kb")),
        ontology=p.get("ontology"), domain=str(p.get("domain", "")),
        domain_terms=p.get("domain_terms"), queries=queries,
        chunker=p.get("chunker", "ontology"), k=int(p.get("k", 3)))
    return {"report": {
        "name": rep.name, "n_docs": rep.n_docs, "n_chunks": rep.n_chunks,
        "ontology_coverage": rep.ontology_coverage, "vector_recall": rep.vector_recall,
        "graph_triples": len(rep.graph_triples), "graph_coverage": rep.graph_coverage,
        "domain": rep.domain, "domain_coverage": rep.domain_coverage,
    }, "markdown": rep.to_markdown()}


def _run_intent(p: dict[str, Any]) -> dict[str, Any]:
    """自然语言意图识别：可选用本地微调小模型，展示三级后端识别结果。"""
    from .nl import parse_intent
    text = str(p.get("text") or "").strip()
    if not text:
        raise ValueError("意图识别需要 text（一句评测指令）")
    local_model = p.get("local_model") or None
    local_adapter = p.get("local_adapter") or None
    it = parse_intent(text, local_model=local_model, local_adapter=local_adapter)
    return {"report": {
        "text": text, "action": it.action, "targets": it.targets,
        "params": it.params, "confidence": it.confidence,
        "source": it.source, "raw": it.raw,
    }, "markdown": ("**输入**：%s\n\n**识别动作**：`%s`\n\n**目标**：%s\n\n"
                    "**后端**：%s" % (text, it.action,
                                     ", ".join(it.targets) or "（无）", it.source))}


def _run_benchmark(p: dict[str, Any]) -> dict[str, Any]:
    from .algos import benchmark_search, reduce_dims
    from .embedding import bag_of_ngrams
    docs = [str(d) for d in (p.get("docs") or [])]
    if not docs:
        raise ValueError("检索加速基准需要 docs 列表")
    dim = int(p.get("embed_dim", 128))
    vecs = [bag_of_ngrams(d, dim=dim) for d in docs]
    reduce_dim = p.get("reduce_dim")
    if reduce_dim and int(reduce_dim) < dim:
        vecs = reduce_dims(vecs, int(reduce_dim), method=p.get("reduce_method", "rp"),
                           seed=1)
    nq = min(int(p.get("n_queries", 10)), len(vecs))
    queries = vecs[:nq]
    b = benchmark_search(
        vecs, queries, k=int(p.get("k", 5)),
        methods=p.get("methods") or ["flat", "ivf", "pq"],
        n_clusters=p.get("n_clusters"), m=int(p.get("m", 4)),
        ksub=int(p.get("ksub", 256)), nprobe=int(p.get("nprobe", 2)), seed=1)
    return {"report": [x.to_dict() for x in b],
            "meta": {"n_vectors": len(vecs), "dim": len(vecs[0]) if vecs else 0,
                     "reduce_dim": reduce_dim}}


def _text_lines(value: Any) -> list[str]:
    """兼容前端传来的数组与 textarea 字符串（按行切分）。"""
    raw = value.splitlines() if isinstance(value, str) else (value or [])
    return [str(s).strip() for s in raw if str(s).strip()]


def _opt_float(value: Any, label: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError("%s 必须是数字（收到 %r）" % (label, value))


def _run_leaderboard(p: dict[str, Any]) -> dict[str, Any]:
    from .leaderboard import DEFAULT_QUESTIONS, Leaderboard

    questions = _text_lines(p.get("questions")) or list(DEFAULT_QUESTIONS)
    qps = _opt_float(p.get("qps"), "qps")
    qps = 20.0 if qps is None else qps
    if qps <= 0:
        raise ValueError("qps 必须 > 0")
    duration = _opt_float(p.get("duration"), "时长")
    specs = p.get("agents") or ["mock-A", "mock-B"]
    if isinstance(specs, str):
        specs = [s.strip() for s in specs.split(",") if s.strip()]
    board = Leaderboard(questions, qps=qps, duration=duration)
    for spec in specs:
        if isinstance(spec, str) and spec.startswith(("http://", "https://")):
            board.add(spec)  # 第三方 ALP 服务，名字从 /manifest 自动取
            continue
        # "mock-A" 这类演示别名：内置 mock + 自定义名字（不是适配器名）
        if isinstance(spec, str) and any(
                k in spec.lower() for k in ("mock", "demo", "echo")):
            board.add(load("mock", name=spec))
            continue
        agent = _resolve_agent(spec)
        if isinstance(spec, dict) and spec.get("name"):
            agent.name = str(spec["name"])
        board.add(agent)
    board.run()
    return {"report": _leaderboard_dict(board), "markdown": board.to_markdown()}


def _run_diagnose(p: dict[str, Any]) -> dict[str, Any]:
    from .diagnose import diagnose

    spans = None
    raw = p.get("spans_json")
    if raw is not None and str(raw).strip():
        try:
            data = json.loads(str(raw))
        except (ValueError, TypeError) as exc:
            raise ValueError("spans_json 不是合法 JSON：%s" % exc)
        if isinstance(data, dict):
            data = data.get("spans")
        if not isinstance(data, list) or any(not isinstance(s, dict) for s in data):
            raise ValueError("spans_json 需要是 span 对象数组（或含 spans 数组的对象）")
        spans = data
    kw: dict[str, Any] = {}
    if p.get("use_cloud") not in (None, ""):
        kw["use_cloud"] = str(p["use_cloud"]).lower() in ("1", "true", "yes", "on")
    d = diagnose(spans, **kw)
    r = _diagnose_dict(d)
    md = ("**类别**：%s（%s）\n\n**定位 span**：%s\n\n**根因**：%s\n\n"
          "**修复建议**：%s\n\n**来源**：%s"
          % (r["category"], r.get("taxonomy") or "-", r.get("span_id") or "-",
             r["root_cause"], r["fix"], r["source"]))
    return {"report": r, "markdown": md}


RUNNERS: dict[str, Any] = {
    "press": _run_press,
    "compare": _run_compare,
    "chunking": _run_chunking,
    "kb": _run_kb,
    "benchmark": _run_benchmark,
    "intent": _run_intent,
    "leaderboard": _run_leaderboard,
    "diagnose": _run_diagnose,
}


# --------------------------------------------------------------------------
# HTTP 处理器
# --------------------------------------------------------------------------
def _json_bytes(obj: Any, status: int = 200) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8"), status


def _masked(key: str | None) -> str:
    if not key:
        return ""
    return (key[:6] + "…" + key[-4:]) if len(key) > 12 else "***"


class _Handler(BaseHTTPRequestHandler):
    server_version = "A-LangStudio/0.1"

    def _send(self, obj: Any, status: int = 200) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _send_html(self, html: str) -> None:
        data = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self._send_html(INDEX_HTML)
        if path == "/api/health":
            return self._send({"ok": True, "name": "A-Lang Studio",
                               "version": __version__})
        if path == "/api/algorithms":
            from .algos import list_algorithms
            return self._send({"algorithms": list_algorithms()})
        if path.startswith("/api/algorithm/"):
            from .algos import describe_algorithm
            name = path.rsplit("/", 1)[-1]
            try:
                return self._send({"name": name, "markdown": describe_algorithm(name)})
            except ValueError as e:
                return self._send({"error": str(e)}, 404)
        if path == "/api/config":
            b, k, m, src = resolve_diagnose()
            return self._send({"base_url": b, "model": m, "api_key_masked": _masked(k),
                               "has_key": bool(k), "source": src,
                               "providers": list(BUILTIN_ENDPOINTS)})
        return self._send({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        body = self._read_body()
        if path == "/api/config":
            result = configure_diagnose(
                base_url=body.get("base_url"), api_key=body.get("api_key"),
                model=body.get("model"), provider=body.get("provider"))
            b, k, m, _src = resolve_diagnose()
            return self._send({"saved": True, "base_url": b, "model": m,
                               "api_key_masked": _masked(k), "has_key": bool(k)})
        if path == "/api/run":
            paradigm = body.get("paradigm")
            runner = RUNNERS.get(paradigm)
            if runner is None:
                return self._send({"error": "未知范式 %r，可用：%s" % (
                    paradigm, ",".join(RUNNERS))}, 400)
            try:
                result = runner(body.get("params") or {})
                return self._send({"ok": True, "paradigm": paradigm, **result})
            except ValueError as exc:
                # 入参问题属于调用方的错，用 400；否则前端只能看到笼统的 500
                return self._send({"ok": False, "error": "%s: %s" % (
                    type(exc).__name__, exc)}, 400)
            except Exception as exc:  # noqa: BLE001
                return self._send({"ok": False, "error": "%s: %s" % (
                    type(exc).__name__, exc)}, 500)
        return self._send({"error": "not found"}, 404)

    def log_message(self, fmt: str, *args: Any) -> None:
        pass  # 静默，避免刷屏


def serve(host: str = "127.0.0.1", port: int = 8000, *,
          open_browser: bool = True) -> ThreadingHTTPServer:
    """启动本地工作台 HTTP 服务，返回 server 对象（可 serve_forever()）。

    - 绑定 127.0.0.1（仅本机，安全默认），端口默认 8000。
    - open_browser=True 时自动打开系统默认浏览器。
    """
    srv = ThreadingHTTPServer((host, port), _Handler)
    url = "http://%s:%d/" % (host, port)
    print("A-Lang Studio 已启动 → %s" % url)
    print("按 Ctrl+C 停止。")
    if open_browser:
        threading.Thread(target=_open, args=(url,), daemon=True).start()
    return srv


def _open(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001  # 刻意忽略：无图形环境打不开浏览器属正常
        pass


def main(host: str = "127.0.0.1", port: int = 8000,
         open_browser: bool = True) -> None:
    srv = serve(host, port, open_browser=open_browser)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:  # 刻意忽略：Ctrl+C 是正常退出方式
        pass
    finally:
        srv.server_close()
