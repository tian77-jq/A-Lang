"""smoke_v64 —— api_agent 从 ```json 围栏回复中解析 raw 对象。

来源：CrewAI #11527 的记忆分析 helper 只接受裸 JSON，遇到模型常见的
```json 围栏或结构化路径返回 JSON 字符串时静默降级为默认值。A-Lang
的 api_agent 也有同类边界：此前仅当正文以 `{` 开头才解析 raw，导致
json_field 断言在 fenced 回复上误报。这里只接受裸 JSON 或显式围栏
内的 JSON 对象，不抓取普通散文里的花括号，避免过拟合。
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.agent import _parse_json_object, api_agent  # noqa: E402

PASS = 0


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


class _Resp:
    def __init__(self, content: str):
        self._body = json.dumps({
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4},
        }, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _call_with_content(content: str):
    old = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout=0: _Resp(content)  # type: ignore[assignment]
    try:
        return api_agent(base_url="http://offline.invalid/v1", api_key="test",
                         model="deepseek-chat")("q")
    finally:
        urllib.request.urlopen = old  # type: ignore[assignment]


def main() -> int:
    ok("裸 JSON 对象解析", _parse_json_object('{"a": 1}') == {"a": 1})
    ok("```json 围栏解析",
       _parse_json_object('```json\n{"scope": "/company", "n": 2}\n```')
       == {"scope": "/company", "n": 2})
    ok("散文包裹的围栏仍可解析",
       _parse_json_object('Here is the result:\n```JSON\n{"ok": true}\n```\nDone.')
       == {"ok": True})
    ok("无语言标记围栏解析",
       _parse_json_object('```\n{"x": [1, 2]}\n```') == {"x": [1, 2]})
    ok("多个围栏时跳过坏块取首个合法对象",
       _parse_json_object('```json\n{broken}\n```\n```json\n{"good": 1}\n```')
       == {"good": 1})
    ok("坏 JSON 返回空字典不抛异常",
       _parse_json_object('{"broken": ') == {})
    ok("围栏数组不当成对象",
       _parse_json_object("```json\n[1, 2]\n```") == {})
    ok("普通散文花括号不被贪婪抓取",
       _parse_json_object('Note {draft} then {"a": 1}') == {})
    ok("空输入/None 安全返回",
       _parse_json_object("") == {} and _parse_json_object(None) == {})

    ans = _call_with_content('```json\n{"scope": "/company/decisions", "n": 3}\n```')
    ok("api_agent 从 fenced 回复解析 raw 且保留原文",
       ans.raw == {"scope": "/company/decisions", "n": 3}
       and ans.text.startswith("```json"), str(ans.raw))
    ok("fenced raw 可直接通过 json_field 断言",
       ans.verify(json_field={"path": "scope", "equals": "/company/decisions"})["passed"])
    ans_plain = _call_with_content('{"scope": "/plain"}')
    ok("裸 JSON 行为不回归", ans_plain.raw == {"scope": "/plain"})
    ans_prose = _call_with_content("plain text answer")
    ok("普通文本 raw 保持空字典", ans_prose.raw == {})

    print(f"smoke_v64: {PASS} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())