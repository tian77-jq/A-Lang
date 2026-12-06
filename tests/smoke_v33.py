"""引用核验回归（抓的是 v0.19.9 的一个真实缺陷）。

## 缺陷

ALP 规范（`docs/ALP_SPEC.md`）里引用的标准形状是：

```json
"citations": [{"doc": "sales_2026_03", "span": "1-3"}]
```

但 `agent._citation_ids()` 只认 `id` / `doc_id` / `eid` / `evidence_id` 四个键，**不认 `doc`**。
后果：一份"照着规范写"的引用，`citation_exists` 判成"没有 id，无法核验"而失败；
同一份数据 `citation_contains` 却通过（它比的是 `str(c)` 子串）。两条同属"可核验证据"的
断言对同一份输入给出相反结论——用户会以为自己写错了。

发现方式：给第一个真实用户写文档示例时，8 条用例 7 过 1 假失败（Q2）。
修法：把 `doc` / `docid` 补进 id 键列表。

跑法：python tests/smoke_v33.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alang.agent import _chk_citation_contains, _chk_citation_exists, _citation_ids  # noqa: E402
from alang import Answer, mock_agent  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def ans_with(citations: list) -> Answer:
    return Answer(text="西夏陵位于宁夏银川市。", decision="ANSWER", citations=citations)


def main() -> int:
    print("==== 引用核验回归（ALP 规范的 doc 字段）====")

    # 1. 规范形状：{"doc": ...} 必须能抽出 id
    ids = _citation_ids(ans_with([{"doc": "kb#13", "span": "1-2"}]))
    check("doc 字段能抽出 id", ids == ["kb#13"], repr(ids))

    # 2. 白名单里能通过（原来这里假失败）
    ok, why = _chk_citation_exists(
        ans_with([{"doc": "kb#13", "span": "1-2"}]), ["kb#12", "kb#13"])
    check("规范形状 + 白名单命中 → 通过", ok, why)

    # 3. 白名单外要判失败（不能因为放宽键名就失去抓伪造的能力）
    ok, why = _chk_citation_exists(
        ans_with([{"doc": "ghost-1998", "span": "1"}]), ["kb#12", "kb#13"])
    check("doc 指向白名单外 → 失败", not ok, why)

    # 4. 完全没有 id 的引用仍判"无法核验"
    ok, why = _chk_citation_exists(ans_with([{"span": "1-2"}]), ["kb#12"])
    check("没有 id 字段 → 判无法核验", not ok and "无法核验" in why, why)

    # 5. 其余 id 键不能因为新增 doc 而失效
    ok1, _ = _chk_citation_exists(ans_with([{"id": "kb#12"}]), ["kb#12"])
    ok2, _ = _chk_citation_exists(ans_with([{"doc_id": "kb#12"}]), ["kb#12"])
    ok3, _ = _chk_citation_exists(ans_with([{"eid": "kb#12"}]), ["kb#12"])
    check("id / doc_id / eid 仍然可用", ok1 and ok2 and ok3, "%s %s %s" % (ok1, ok2, ok3))

    # 6. dict 形式的白名单
    ok, why = _chk_citation_exists(ans_with([{"doc": "kb#12"}]), {"valid_ids": ["kb#12"]})
    check('{"valid_ids": [...]} 形式可用', ok, why)

    # 7. 两条断言对同一份输入不再打架
    a = ans_with([{"doc": "kb#12", "span": "3-5"}])
    c_ok, _ = _chk_citation_contains(a, "kb#12")
    e_ok, _ = _chk_citation_exists(a, ["kb#12"])
    check("citation_contains 与 citation_exists 结论一致", c_ok and e_ok,
          "contains=%s exists=%s" % (c_ok, e_ok))

    # 8. 端到端：mock agent 返回规范引用 → 一条套件能过
    from alang.suite import Case, Suite

    def handler(question, turns=None, session=None):
        return {"text": "西夏陵于 2025 年列入世界遗产名录。", "decision": "ANSWER",
                "citations": [{"doc": "kb#13", "span": "1-2"}]}

    suite = Suite(id="ref_probe", version="1.0", kind="agent",
                  cases=[Case(id="R1", input="西夏陵什么时候列入世界遗产名录？",
                              expect={"contains": "2025",
                                      "citation_exists": ["kb#13"]})])
    from alang.suite import run_suite
    rep = run_suite(suite, mock_agent(handler), quiet=True)
    check("端到端套件 1/1 通过", rep.metrics.get("pass_rate") == 1.0,
          str(rep.metrics))

    if FAILS:
        print("\n==== 失败：%d 项 ====" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("\n==== 全部通过（8 项）====")
    return 0


if __name__ == "__main__":
    sys.exit(main())
