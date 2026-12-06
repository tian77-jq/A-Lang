"""真实云端意图识别验收（显式 --live 才联网，默认离线打印跳过说明）。

    python tests/acceptance_intent_live.py --live

不用 monkeypatch：直接调 nl.parse_intent(use_cloud=True) 走完整云端链路，
验证 DeepSeek 配置能否真的完成意图识别，而不是只看 key 是否存在。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CASES = [
    ("比较 langgraph 和 llamaindex", "compare"),
    ("帮我压测这个 agent 20 并发", "press"),
    ("列出有哪些可用的评测套件", "list"),
]


def main() -> int:
    live = "--live" in sys.argv
    if not live:
        print("[SKIP] 未传 --live，不做真实云端调用（避免 CI 产生费用）")
        return 0

    import os
    os.environ.pop("ALANG_LOCAL_ONLY", None)
    os.environ.pop("ALANG_DIAGNOSE_LOCAL_ONLY", None)
    from alang.config import resolve_diagnose
    from alang.nl import parse_intent

    base, key, model, source = resolve_diagnose()
    if not key:
        print("[FAIL] 无 API key，无法做真实云端验收")
        return 1
    print("接入配置：model=%s source=%s base=%s" % (model, source, base))

    results = []
    for text, want in CASES:
        try:
            intent = parse_intent(text, use_cloud=True)
            hit = intent.action == want and intent.source == "api"
            results.append({"text": text, "want": want, "got": intent.action,
                            "source": intent.source, "confidence": intent.confidence,
                            "ok": hit})
            print("  %s -> action=%s source=%s conf=%s"
                  % ("OK " if hit else "BAD", intent.action,
                     intent.source, intent.confidence))
        except Exception as e:
            results.append({"text": text, "want": want, "error": str(e), "ok": False})
            print("  ERR %s -> %s" % (text, e))

    out = ROOT / "reports" / "v0.18.4" / "intent-live.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"model": model, "source": source,
                               "results": results}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    passed = sum(1 for r in results if r["ok"])
    print("\n真实云端意图识别：%d/%d 通过；证据已写入 %s" % (passed, len(CASES), out))
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
