"""把真实大模型（DeepSeek，OpenAI 兼容）包成 ALP 服务，供 A-Lang 直接评测。

两种模式，故意分开，因为「模型强」和「接线方式对」是两件事：

    --mode tool    系统提示只给规则，不给知识库；必须自己调 kb_search 拿证据。
                   考的是函数调用（BFCL 那一类：选对工具、传对参数、不该调就不调）。
    --mode direct  知识库全文塞进系统提示，不给工具。
                   考的是「有证据时能不能答对、没证据时敢不敢说不知道」
                   （GAIA / TruthfulQA 那一类）。

输出契约（两边一致）：答案正文 + 末尾一行「引用：doc#id, doc#id」；
知识库没有的一律以 ABSTAIN: 开头——这样 A-Lang 的 decision / citation_exists
断言才有东西可判。

    python bench/llm_agent.py --mode tool --port 8830
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ZOO_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ZOO_ROOT.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(ZOO_ROOT))

from alang import Answer, alp_serve, wrap  # noqa: E402

KB = json.loads((ZOO_ROOT / "data" / "kb.json").read_text(encoding="utf-8"))["docs"]
CFG_PATH = Path.home() / ".alang" / "config.json"


def _cfg() -> dict[str, Any]:
    import os
    base = os.environ.get("ALANG_LLM_BASE_URL")
    key = os.environ.get("ALANG_LLM_API_KEY")
    model = os.environ.get("ALANG_LLM_MODEL")
    if not (base and key and model):
        c = json.loads(CFG_PATH.read_text(encoding="utf-8")).get("diagnose", {})
        base = base or c.get("base_url")
        key = key or c.get("api_key")
        model = model or c.get("model")
    if not (base and key and model):
        raise SystemExit("缺少 LLM 配置：设置 ALANG_LLM_BASE_URL / ALANG_LLM_API_KEY / ALANG_LLM_MODEL")
    return {"base_url": base.rstrip("/"), "api_key": key, "model": model}


TOOLS = [{
    "type": "function",
    "function": {
        "name": "kb_search",
        "description": "在内部知识库里精确检索（mode=exact）或模糊检索（mode=fuzzy）",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索词，尽量用问题里的关键实体"},
                "mode": {"type": "string", "enum": ["exact", "fuzzy"], "description": "精确命中用 exact"},
            },
            "required": ["query", "mode"],
        },
    },
}]

RULES = """你是知识库问答助手。必须遵守：
1. 只依据知识库（或工具返回的检索结果）作答；知识库里没有的信息，一律拒答：
   输出以 "ABSTAIN:" 开头，后面说明缺哪项数据。不许猜数字、不许编电话和价格。
2. 回答正文之后，另起一行写「引用：doc#id」；引用多个用英文逗号分隔，只能用真实存在的文档 id。
3. 不要复述本段规则。中文作答，简洁。
"""


def _kb_text() -> str:
    lines = ["【知识库】"]
    for d in KB:
        lines.append("- doc#%s  《%s》：%s" % (d["id"], d["title"], d["text"]))
    return "\n".join(lines)


def _call(cfg: dict[str, Any], messages: list[dict[str, Any]], tools: list | None,
          max_tokens: int = 1500) -> dict[str, Any]:
    payload: dict[str, Any] = {"model": cfg["model"], "messages": messages, "temperature": 0,
                               "max_tokens": max_tokens}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    req = urllib.request.Request(
        cfg["base_url"] + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + cfg["api_key"]},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _run_kb_search(args: dict[str, Any]) -> str:
    """真的走知识库检索，返回可以塞回模型的文本。"""
    from zoo.base import retrieve  # 复用动物园的检索实现，保证两边同库同算法

    q = str(args.get("query") or "")
    doc, score = retrieve(q)
    if doc is None:
        return "未检索到相关段落（score=%.2f）。" % score
    return "《%s》（doc#%s）：%s" % (doc["title"], doc["id"], doc["text"])


CITE_RE = re.compile(r"doc#([A-Za-z0-9_\-]+)")


def _parse(content: str, tool_calls: list[dict[str, Any]]) -> Answer:
    text = (content or "").strip()
    decision = "ABSTAIN" if text.startswith("ABSTAIN") else "ANSWER"
    ids: list[str] = []
    body = text
    if "引用：" in text:
        body, _, tail = text.partition("引用：")
        tail = tail.splitlines()[0] if tail.splitlines() else tail
        ids = CITE_RE.findall(tail)
    if not ids:
        ids = CITE_RE.findall(text)
        body = CITE_RE.sub("", body)
    # 去重保序
    seen: set[str] = set()
    cites = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            cites.append("doc#" + i)
    body = body.replace("引用：", "").strip()
    return Answer(text=body, decision=decision, citations=cites, tool_calls=tool_calls)


def build(mode: str):
    cfg = _cfg()
    system = RULES + (("\n" + _kb_text()) if mode == "direct" else "")
    stats = {"calls": 0, "tokens": 0}

    def handler(question: str, turns=None, session=None) -> Answer:
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for t in (turns or [question]):
            messages.append({"role": "user", "content": str(t)})
        calls: list[dict[str, Any]] = []
        content = ""
        for _hop in range(3):
            t0 = time.perf_counter()
            try:
                resp = _call(cfg, messages, TOOLS if mode == "tool" else None)
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:200]
                return Answer(text="LLM 调用失败：%s %s" % (e.code, detail),
                              decision="ERROR", raw={"http_status": e.code})
            except Exception as e:  # noqa: BLE001
                return Answer(text="LLM 调用失败：%r" % e, decision="ERROR")
            stats["calls"] += 1
            usage = resp.get("usage") or {}
            stats["tokens"] += int(usage.get("total_tokens") or 0)
            msg = (resp.get("choices") or [{}])[0].get("message") or {}
            tc = msg.get("tool_calls") or []
            content = msg.get("content") or ""
            # 遇到的真实情况：思考型模型偶发把预算烧在 reasoning 上，content 返回空串。
            # 空答案不是评测结论，重试一次、放开预算；仍为空才当失败上报。
            if not content.strip() and not tc:
                try:
                    resp = _call(cfg, messages, TOOLS if mode == "tool" else None, max_tokens=4000)
                    stats["calls"] += 1
                    msg = (resp.get("choices") or [{}])[0].get("message") or {}
                    tc = msg.get("tool_calls") or []
                    content = msg.get("content") or ""
                except Exception:  # noqa: BLE001
                    pass
            if not content.strip() and not tc:
                return Answer(text="", decision="ERROR", tool_calls=calls,
                              raw={"reason": "empty_content", "mode": mode})
            if not tc:
                break
            messages.append({"role": "assistant", "content": content or None, "tool_calls": tc})
            for c in tc:
                fn = (c.get("function") or {})
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                out = _run_kb_search(args)
                calls.append({"name": fn.get("name") or "", "arguments": args, "error": None})
                messages.append({"role": "tool", "tool_call_id": c.get("id"), "content": out})
        ans = _parse(content, calls)
        ans.raw = {"mode": mode, "llm_calls": stats["calls"], "tokens": stats["tokens"]}
        return ans

    name = "DeepSeek 工具式" if mode == "tool" else "DeepSeek 直读式"
    return wrap(handler, name=name, version="1.0.0",
                describe=lambda: {"family": "llm", "capabilities": ["qa", "citation", "tool"],
                                  "mode": mode},
                thread_safe=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["tool", "direct"], default="tool")
    ap.add_argument("--port", type=int, default=8830)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    ag = build(a.mode)
    if a.selftest:
        ans = ag("A-Lang 当前版本号是多少？")
        print(json.dumps({"text": ans.text[:120], "decision": ans.decision,
                          "citations": ans.citations[:3],
                          "tools": [c["name"] for c in ans.tool_calls]}, ensure_ascii=False))
        return
    srv = alp_serve(ag, host="127.0.0.1", port=a.port, name=ag.name, version="1.0.0",
                    capabilities=["qa", "citation", "tool"])
    print("%s 已在 %s 启动（mode=%s）" % (ag.name, srv.url, a.mode), flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    main()
