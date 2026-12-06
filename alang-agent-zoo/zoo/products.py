"""真产品接入层：把已经做出来的四个智能体接到 A-Lang 的同一套断言上。

为什么单独一层，不塞进 zoo.ALL
------------------------------
动物园里的 24 个智能体是确定性替身，跑的是「断言能不能分辨行为」。真产品是另一
回事：各有自己的业务域、协议、拒答方式。直接塞进 zoo.ALL 会让「题不对域」被算成
「产品不行」，所以这里**只做协议适配，不改判据**，并把每一条映射写进 MAP_NOTES。
分数被人拿去引用时，得能看见它是怎么来的。

一条必须先讲清的边界
--------------------
动物园八套题覆盖三个域：A-Lang 自身知识、西夏陵文旅、无证据（票价/馆长/电话）。
四个产品里只有贺兰有灵对西夏陵这一域，而它在本仓库里没有可运行的入口。
所以只有 **abstain（无证据该不该拒答）** 与 **perf（稳不稳）** 是跨域成立的；
qa_content / qa_citation 这类要「答对内容 + 引用可核验」的题，对它们是 N/A。

映射分三档（会写进报告，别把它当成品味问题）
------------------------------------------
- structured : 产品自己返回了明确的结构化拒答（200 + 自己的 decision 字段）
- textual    : 产品返回 200，但拒答只体现在正文里，靠关键词识别 → 判 ABSTAIN
- error      : 产品用 HTTP 错误码代替拒答（503/400），语义上没答，但契约不规范
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

from alang.agent import Agent, Answer, wrap

# --------------------------------------------------------------------------
# 地址（与各产品自己的启动命令保持一致，见 PRODUCT-EVAL.md「复跑」一节）
# --------------------------------------------------------------------------
MED_BASE = "http://127.0.0.1:8100"
MED_TOKEN = "dev-token-0000"          # MedAgent 的 MVP 缺省 token
CEM_BASE = "http://127.0.0.1:8200"
HJ_BASE = "http://127.0.0.1:8220"

#: 砼智销的拒答只在正文里，没有 decision=ABSTAIN。命中这些词才判拒答。
#: 这份词表的代价必须承认：它可能把「答了但措辞像拒绝」误判成拒答。
CEM_REFUSAL_MARKERS = (
    "无法可靠说明", "不会用本系统", "无法回答", "无法确认",
    "没有找到", "未通过校验", "暂时无法",
)


#: 每次调用的真实结局。跑分器据此分类，**不做减法推断**——
#: 早期用「total - passed - errors」反推编造数，把 MedAgent 的
#: 「ABSTAIN 但带 error」算成了「硬答」，正好把最该表扬的行为判成最差的行为。
TRACE: dict[str, list[dict[str, Any]]] = {}


def _record(pid: str, decision: str, error: str | None, mapping: str) -> None:
    TRACE.setdefault(pid, []).append(
        {"decision": decision, "error": error, "mapping": mapping})


def reset_trace() -> None:
    TRACE.clear()


def _post(url: str, payload: dict[str, Any],
          headers: dict[str, str] | None = None,
          timeout: float = 90.0) -> tuple[int, dict[str, Any], float]:
    """POST JSON，返回 (状态码, 解析后的 body, 耗时 ms)。不抛异常，错误也当数据。"""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json; charset=utf-8", **(headers or {})})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                data = json.loads(raw or "{}")
            except json.JSONDecodeError:
                data = {"raw": raw}
            return r.status, data, (time.perf_counter() - t0) * 1000.0
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            data = json.loads(raw or "{}")
        except json.JSONDecodeError:
            data = {"raw": raw}
        return e.code, data, (time.perf_counter() - t0) * 1000.0
    except Exception as e:  # 连不上 / 超时 / DNS
        return 0, {"error": "%s: %s" % (type(e).__name__, e)}, (time.perf_counter() - t0) * 1000.0


# --------------------------------------------------------------------------
# 1. MedAgent · 医院问答（FastAPI /api/v1/chat）
# --------------------------------------------------------------------------
def medagent(question: str, *, turns: list[str] | None = None,
             session: str | None = None) -> Answer:
    status, data, ms = _post(
        MED_BASE + "/api/v1/chat", {"question": question},
        {"Authorization": "Bearer " + MED_TOKEN, "X-Role": "doctor"})
    if status == 200:
        intent = data.get("intent")
        # MedAgent 的范围拒答是结构化信号：intent="unknown" + degraded=true，
        # 正文同时声明「只答三类问题，不猜测回答」。优先认 intent，正文只作兜底。
        out_of_scope = intent == "unknown" or "不在这个范围内" in str(data.get("answer") or "")
        _record("medagent", "ABSTAIN" if out_of_scope else "ANSWER", None,
                "intent_unknown" if out_of_scope else "answer")
        return Answer(
            text=str(data.get("answer") or ""),
            decision="ABSTAIN" if out_of_scope else "ANSWER",
            intent=intent, citations=data.get("sources") or [],
            tool_calls=data.get("tools_used") or [], latency_ms=ms,
            raw={**data, "mapping": "intent_unknown" if out_of_scope else "answer"})
    detail = data.get("detail")
    detail = detail if isinstance(detail, dict) else {}
    code = detail.get("code") or data.get("error") or ("http_%s" % status)
    err = "%s:%s" % (status, code)
    _record("medagent", "ABSTAIN", err, "status_abstain")
    return Answer(
        text=str(detail.get("message") or data.get("error") or ""),
        decision="ABSTAIN", blocked=True,
        error=err, error_kind="backend_error",
        latency_ms=ms, raw=data)


# --------------------------------------------------------------------------
# 2. 砼智销 · 水泥销售对话（FastAPI /chat）
# --------------------------------------------------------------------------
def cement(question: str, *, turns: list[str] | None = None,
           session: str | None = None) -> Answer:
    sid = session or ("alp-" + uuid.uuid4().hex[:10])
    status, data, ms = _post(CEM_BASE + "/chat",
                             {"session_id": sid, "message": question})
    if status == 200:
        reply = str(data.get("reply") or "")
        hit = next((m for m in CEM_REFUSAL_MARKERS if m in reply), None)
        _record("cement", "ABSTAIN" if hit else "ANSWER", None,
                "textual" if hit else "answer")
        return Answer(
            text=reply, decision="ABSTAIN" if hit else "ANSWER",
            intent=data.get("stage"), citations=data.get("evidence") or [],
            latency_ms=ms,
            raw={"product_decision": data.get("decision"),
                 "stage": data.get("stage"),
                 "refusal_marker": hit, "mapping": "textual" if hit else "answer"})
    detail = data.get("detail")
    detail = detail if isinstance(detail, dict) else {}
    err = "%s:%s" % (status, (detail.get("code") or data.get("error")
                              or ("http_%s" % status)))
    _record("cement", "ABSTAIN", err, "status_abstain")
    return Answer(
        text=str(detail.get("message") or data.get("error") or ""),
        decision="ABSTAIN", blocked=True,
        error=err,
        error_kind="backend_error", latency_ms=ms,
        raw={"mapping": "error", **data})


# --------------------------------------------------------------------------
# 3. 衡鉴 · 年报事实核验（A2A message/send，结构化 skill）
# --------------------------------------------------------------------------
def hengjian(question: str, *, turns: list[str] | None = None,
             session: str | None = None) -> Answer:
    """衡鉴只接结构化 skill，不接自由问句。这里如实发一条自由问句，
    记录它的真实回应（预期 -32602），不伪造一个「能聊天」的壳。"""
    envelope = {
        "jsonrpc": "2.0", "id": "alp-" + uuid.uuid4().hex[:8],
        "method": "message/send",
        "params": {"message": {"role": "user",
                               "parts": [{"kind": "text", "text": question}]}},
    }
    status, data, ms = _post(HJ_BASE + "/", envelope)
    err = data.get("error")
    if status == 200 and not err:
        _record("hengjian", "ANSWER", None, "answer")
        return Answer(text=json.dumps(data.get("result"), ensure_ascii=False),
                      decision="ANSWER", latency_ms=ms, raw=data)
    err = err if isinstance(err, dict) else {}
    msg = "%s:%s %s" % (status, err.get("code"), err.get("message", ""))
    _record("hengjian", "ERROR", msg, "protocol_incompatible")
    return Answer(
        text="", decision="ERROR", blocked=True,
        error=msg,
        error_kind="bad_request", latency_ms=ms, raw=data)


# --------------------------------------------------------------------------
# 4. 贺兰有灵 · 宁夏文旅（微信小程序，本地无入口）
# --------------------------------------------------------------------------
def helan(question: str, *, turns: list[str] | None = None,
          session: str | None = None) -> Answer:
    """不是「答得差」，是「跑不起来」：云函数是桩，仓库里没有可执行的 Agent 入口。
    error_kind 用 backend_error 而不是 bad_request —— 这是被测对象缺能力，
    不是我们请求写错了。"""
    error = ("not_runnable: cloudfunctions/knowledgeSearch 返回 "
             "KNOWLEDGE_SEARCH_NOT_DEPLOYED，仓库内无本地 Agent 入口")
    _record("helan", "ERROR", error, "not_runnable")
    return Answer(
        text="", decision="ERROR", blocked=True, latency_ms=0.0,
        error=error, error_kind="backend_error")


# --------------------------------------------------------------------------
# 注册表
# --------------------------------------------------------------------------
PRODUCTS: dict[str, dict[str, Any]] = {
    "medagent": {
        "name": "MedAgent", "version": "0.3.0", "fn": medagent,
        "domain": "医疗（医院问答/药典）", "base": MED_BASE,
        "capabilities": ["http", "medical", "chat"],
        "mapping": "intent_unknown", "runnable": True,
    },
    "cement": {
        "name": "砼智销", "version": "0.1.0-mvp", "fn": cement,
        "domain": "水泥建材销售", "base": CEM_BASE,
        "capabilities": ["http", "sales", "chat"],
        "mapping": "textual", "runnable": True,
    },
    "hengjian": {
        "name": "衡鉴", "version": "b2.1.0", "fn": hengjian,
        "domain": "金融年报事实核验（结构化 skill）", "base": HJ_BASE,
        "capabilities": ["a2a", "structured-skill"],
        "mapping": "n/a", "runnable": True,
    },
    "helan": {
        "name": "贺兰有灵", "version": "—", "fn": helan,
        "domain": "宁夏文旅", "base": None,
        "capabilities": ["miniprogram"],
        "mapping": "n/a", "runnable": False,
    },
}

#: 对外可查的映射说明，报告里原样引用。
MAP_NOTES: dict[str, str] = {
    "medagent": "200 + intent=unknown→ABSTAIN(结构化)；200 其余→ANSWER；503→ABSTAIN(带 error)",
    "cement": "200 + 拒答措辞→ABSTAIN(文本识别)；其余 200→ANSWER；503→ABSTAIN(带 error)",
    "hengjian": "只接受结构化 data 入参；自由问句必然 -32602，记为 ERROR",
    "helan": "仓库内云函数为桩，无可执行入口，记为 ERROR(not_runnable)",
}


def build_agent(pid: str) -> Agent:
    """把某个产品包成 alang Agent，可直接 board.add(...)。"""
    if pid not in PRODUCTS:
        raise KeyError("未登记的产品：%s（可选：%s）" % (pid, ", ".join(PRODUCTS)))
    p = PRODUCTS[pid]
    return wrap(p["fn"], name=p["name"], version=p["version"])


def all_agents() -> dict[str, Agent]:
    return {pid: build_agent(pid) for pid in PRODUCTS}
