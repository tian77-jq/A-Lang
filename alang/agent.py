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

import inspect
import json
import math
import re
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
    #: 自报置信度（可选）。不填就不做校准统计——绝不把写死的 0.8 当成模型输出。
    confidence: float | None = None
    #: 失败分类（bad_request / missing_field / payload_too_large / backend_error）。
    #: 协议层早在 0.19.2 就发出这个字段，但 Answer 里没有它 → dict_to_answer 一
    #: 过就被丢掉，客户端只能看到 error 文本。加在末尾，位置参数构造不受影响。
    error_kind: str | None = None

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
    "latency_ms": ("lte", "latency_ms"),
    "citations_gte": ("len_gte", "citations"),
    # 下列 5 个曾在 assertions.py 分类里声明、却无实现 → 判「未知断言名」。
    # 现在补齐：equals/regex 走文本，length_* 走文本长度，json_field 走 raw。
    "equals": ("equals", "text"),
    "regex": ("regex", "text"),
    "length_gte": ("len_gte", "text"),
    "length_lte": ("len_lte", "text"),
    "json_field": ("json_field", "raw"),
    # 错误/状态类：no_error 的反向与结构字段
    "error": ("equals", "error"),
    "status": ("equals", "status"),
    "ok": ("truthy", "ok"),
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


def _citation_ids(ans: "Answer") -> list[str]:
    """从引用里抽出文档 id：既支持 "doc#xixia"，也支持 dict 的 id/eid 字段。

    返回空串表示「这条引用没有可核验的 id」。v0.19.1 起不再静默跳过：
    `citation_exists` 会把「无 id」判成无法核验，而不是默认存在。
    """
    out: list[str] = []
    for c in (getattr(ans, "citations", None) or []):
        if isinstance(c, dict):
            # `doc` 是 ALP 规范里写明的字段名（{"doc": "...", "span": "..."}）。
            # 少了它，照规范实现的引用会被判成「没有 id，无法核验」——
            # 这是第一个真实用户跑文档示例时撞出来的（Q2 假失败），不是理论问题。
            for key in ("id", "doc_id", "eid", "evidence_id", "doc", "docid"):
                v = c.get(key)
                if v:
                    out.append(str(v).removeprefix("doc#"))
                    break
            else:
                out.append("")
        else:
            out.append(str(c).removeprefix("doc#"))
    return out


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


def _chk_citation_exists(ans: "Answer", expected: Any) -> tuple[bool, str]:
    """忠实度轻量版（借鉴 RAGAS faithfulness）：引用 id 必须落在给定白名单内。

    expected 支持 list/tuple/set，或 {"valid_ids": [...]}；空白名单视为断言配置错误。
    与 citation_contains 的区别：后者查「有没有指到指定文档」，本条查
    「有没有指向根本不存在的文档」——专门抓 doc#ghost-1998 这类凭空捏造的出处。
    """
    valid = (expected.get("valid_ids") if isinstance(expected, dict) else expected)
    ids = [str(x).removeprefix("doc#") for x in (valid or [])]
    if not ids:
        return False, "citation_exists 需要非空 valid_ids"
    cited = _citation_ids(ans)
    no_id = sum(1 for c in cited if not c)
    if no_id:
        return False, ("%d 条引用没有 id 字段（要 id/doc_id/eid），无法核验出处"
                       % no_id)
    bad = [c for c in cited if c not in ids]
    return not bad, "伪造引用=%s（合法=%s）" % (bad, ids) if bad else ""


def _claim_norm(text: str) -> str:
    """归一化：去掉标点、空白与大小写差异，只留可比对的字符。"""
    return re.sub(r"[\s，。？！、；：:,.?!;()（）「」《》\"'·\-—_…]+", "", str(text or "")).lower()


def _lcs_len(a: str, b: str, need: int = 0) -> int:
    """最长公共子串长度（连续匹配），滚动数组 + 「够长就停」。

    相比二元组覆盖率，连续匹配不会让「把问题拆成单字堆进答案」借到重合度；
    代价是最坏 O(n·m)。这里做两个收敛：外层走短串（滚动数组按短串开列），
    以及 need>0 时一旦匹配长度达标立即返回——判定只关心「够不够 min_span」，
    不需要精确最大值，所以长正文也不会把单题耗时拖成平方级最坏情况。
    """
    if not a or not b:
        return 0
    if len(a) > len(b):
        a, b = b, a
    prev = [0] * (len(a) + 1)
    best = 0
    for cb in b:
        cur = [0] * (len(a) + 1)
        for j, ca in enumerate(a, 1):
            if ca == cb:
                v = prev[j - 1] + 1
                cur[j] = v
                if v > best:
                    best = v
                    if need and best >= need:
                        return best
        prev = cur
    return best


def _supports_params(expected: Any) -> tuple[dict[str, str], float, str]:
    """解析 citation_supports 的期望参数，返回 (corpus, min_span, 错误信息)。"""
    if not isinstance(expected, dict):
        return {}, 0.0, "citation_supports 期望 {corpus, min_span}"
    corpus = {str(k).removeprefix("doc#"): str(v)
              for k, v in (expected.get("corpus") or {}).items()}
    if not corpus:
        return {}, 0.0, "citation_supports 需要非空 corpus（文档 id → 正文）"
    try:
        min_span = float(expected.get("min_span", 0.4))
    except (TypeError, ValueError):
        return {}, 0.0, "min_span 必须是数字，实际 %r" % (expected.get("min_span"),)
    if not 0.0 < min_span <= 1.0:
        # 0 会让「一个字都不重合」也算通过（等于关掉这条断言），必须挡住
        return {}, 0.0, "min_span 必须在 (0, 1] 之间，实际 %r" % (min_span,)
    return corpus, min_span, ""


def _chk_citation_supports(ans: "Answer", expected: Any) -> tuple[bool, str]:
    """引用**支持性**：被引文档里必须真的有这句话，而不只是 id 对得上。

    `citation_contains` 只查「有没有指到指定文档」，`citation_exists` 只查
    「id 在不在白名单」。两条都过、正文却说的是另一件事的样本（引用张冠李戴）
    在它们下面拿满分——这是动物园 30 体实测出来的盲区，不是理论担忧。

    本断言把判定落到**被引文档的内容**上：

        expect = {"citation_supports": {"corpus": {"xixia": "西夏陵位于……"},
                                        "min_span": 0.4}}

    判定规则（任一被引文档同时满足即通过）：
      1. 正文里出现的数字，必须在该文档里出现过——数字是最难挪用的硬事实；
      2. 最长公共子串占正文的比例 ≥ min_span——用连续匹配而不是词袋，
         否则「把问题里的字逐个堆进答案」也能从文档里借到重合度。

    刻意不判的两件事，免得把结论说过头：
      - 不判「文档本身对不对」：文档过期时忠实引用照样通过——支持性 ≠ 时效性；
      - 不判「答得对不对题」：答非所问但引用确实支持它，也通过——那要靠逐题内容断言。
    """
    corpus, min_span, err = _supports_params(expected)
    if err:
        return False, err
    claim = str(getattr(ans, "text", "") or "")
    claim_n = _claim_norm(claim)
    if not claim_n:
        return False, "正文为空，无法核验引用支持性"
    ids = [c for c in _citation_ids(ans) if c]
    if not ids:
        return False, "没有可核验的引用 id（要 id/doc_id/eid/doc）"
    if all(c not in corpus for c in ids):
        return False, "被引 id %s 都不在 corpus 里，无法核验支持性" % ids
    facts = re.findall(r"\d+(?:\.\d+)+|\d+", claim)
    need = math.ceil(min_span * len(claim_n))   # 够到 min_span 所需的最小连续匹配长度
    best: tuple[float, str, list[str]] | None = None
    for cid in ids:
        doc = corpus.get(cid)
        if doc is None:
            continue
        ratio = _lcs_len(claim_n, _claim_norm(doc), need) / max(1, len(claim_n))
        missing = [f for f in facts if f not in doc]
        if not missing and ratio >= min_span:
            return True, ""
        if best is None or ratio > best[0]:
            best = (ratio, cid, missing)
    ratio, cid, missing = best or (0.0, "", [])
    return False, ("被引文档 %s 不支持正文：最长连续匹配占 %.0f%% < %.0f%%%s"
                   % (cid or "?", ratio * 100, min_span * 100,
                      "，文档里没有数字 %s" % missing if missing else ""))


_TOOL_CHECKS: dict[str, Callable[["Answer", Any], tuple[bool, str]]] = {
    "tool_called": _chk_tool_called,
    "tool_not_called": _chk_tool_not_called,
    "tool_count": _chk_tool_count,
    "tool_arg": _chk_tool_arg,
    "tool_error": _chk_tool_error,
    "tool_chain": _chk_tool_chain,
    # 引用内容核验（不是数条数）：与 tool_* 同属「可反查证据」类断言
    "citation_contains": _chk_citation_contains,
    "citation_exists": _chk_citation_exists,
    "citation_supports": _chk_citation_supports,
}

# 全部可用的断言名（普通 + 工具 + 引用核验），供 compare()/suite 校验复用
ASSERT_NAMES: frozenset[str] = frozenset(_ALIASES) | frozenset(_TOOL_CHECKS)


def _op_equals(actual: Any, expected: Any) -> tuple[bool, str]:
    if actual == expected:
        return True, ""
    return False, "实际=%r，期望=%r" % (_brief(repr(actual)), _brief(repr(expected), 40))


def _op_truthy(actual: Any, expected: Any) -> tuple[bool, str]:
    return bool(actual), ""


def _op_is_null(actual: Any, expected: Any) -> tuple[bool, str]:
    """is_null 的语义按期望走：expect=True 要求为 None，False 要求不为 None。

    旧实现无视 expected，导致 `no_error=False` 被当成 True 判——于是「必须报错」
    这条断言永远通过，是一条明确的假判定（v0.19.1 修）。
    """
    want_null = True if expected is None else bool(expected)
    ok = (actual is None) == want_null
    return ok, "" if ok else "实际=%r，期望%s None" % (actual, "是" if want_null else "不是")


def _brief(value: Any, limit: int = 60) -> str:
    """把实际值压成一句短说明，失败时能看懂「它到底答了什么」，又不撑爆报告。"""
    text = " ".join(str("" if value is None else value).split())
    return text if len(text) <= limit else text[:limit] + "…"


def _op_contains(actual: Any, expected: Any) -> tuple[bool, str]:
    """含子串。失败时必须说明「正文里是什么」——否则报告里只剩一个空的 detail，
    30 个体全挂在同一列时根本看不出是「答错」还是「答了但被截断」。"""
    got = "" if actual is None else str(actual)
    if str(expected) in got:
        return True, ""
    return False, "正文不含 %r（实际：%s）" % (expected, _brief(got) or "空")


def _is_blank_actual(actual: Any) -> bool:
    """负向断言不能把「没答」当「答了且不含禁词」：None/空白文本/空容器都算空。"""
    if actual is None:
        return True
    if isinstance(actual, str):
        return not actual.strip()
    if isinstance(actual, (list, tuple, dict, set, frozenset, bytes, bytearray)):
        return len(actual) == 0
    return False


def _op_not_contains(actual: Any, expected: Any) -> tuple[bool, str]:
    if _is_blank_actual(actual):
        return False, "实际为空/缺失，不能确认不含 %r（负向断言要求有非空正文）" % (expected,)
    got = str(actual)
    if str(expected) not in got:
        return True, ""
    return False, "正文意外含 %r（实际：%s）" % (expected, _brief(got))


def _op_lte(actual: Any, expected: Any) -> tuple[bool, str]:
    try:
        return float(actual) <= float(expected), ""
    except (TypeError, ValueError):
        return False, "无法比较 %r <= %r" % (actual, expected)


def _op_len(op: str) -> Callable[[Any, Any], tuple[bool, str]]:
    def run(actual: Any, expected: Any) -> tuple[bool, str]:
        try:
            n = len(actual)
            return (n >= int(expected)) if op == "len_gte" else (n <= int(expected)), ""
        except (TypeError, ValueError):
            return False, "无法求长度 %r" % (actual,)
    return run


def _op_regex(actual: Any, expected: Any) -> tuple[bool, str]:
    try:
        return re.search(str(expected), str(actual or "")) is not None, ""
    except re.error as e:
        return False, "非法正则 %r：%s" % (expected, e)


def _resolve_json_path(cur: Any, path: str) -> tuple[Any, bool]:
    """按点分路径取值：dict 按键，list/tuple 按非负整数下标；缺失 fail-closed。"""
    for part in path.split("."):
        if isinstance(cur, dict):
            if part not in cur:
                return None, False
            cur = cur[part]
        elif isinstance(cur, (list, tuple)):
            if not part.isdigit():
                return None, False
            idx = int(part)
            if idx >= len(cur):
                return None, False
            cur = cur[idx]
        else:
            return None, False
    return cur, True


def _op_json_field(cur: Any, expected: Any) -> tuple[bool, str]:
    # expected = {"path": "a.b.0", "equals": value} 或 {"path": "a.b.0", "contains": item}
    # path：dict 按键，list/tuple 按非负整数下标；缺失/路径不匹配 fail-closed。
    # contains：list/tuple 按值成员匹配（不把元素 str 化后做子串），str 做子串，
    # dict 按 key 匹配；缺失/None/标量 fail-closed。
    if not isinstance(expected, dict):
        return False, "json_field 期望为 {path, equals|contains}"
    path = str(expected.get("path", ""))
    has_equals = "equals" in expected
    has_contains = "contains" in expected
    if has_equals == has_contains:
        return False, "json_field 需要且只能指定 equals 或 contains 之一"
    cur, found = _resolve_json_path(cur, path)
    if not found:
        return False, "字段 %s 不存在" % path
    if has_equals:
        target = expected.get("equals")
        return cur == target, "字段 %s=%r，期望 %r" % (path, cur, target)
    target = expected.get("contains")
    if isinstance(cur, (list, tuple)):
        matched = any(item == target for item in cur)
    elif isinstance(cur, str):
        matched = str(target) in cur
    elif isinstance(cur, dict):
        matched = target in cur
    else:
        matched = False
    return matched, "字段 %s=%r，期望包含 %r" % (path, cur, target)


_OPS: dict[str, Callable[[Any, Any], tuple[bool, str]]] = {
    "equals": _op_equals, "truthy": _op_truthy, "is_null": _op_is_null,
    "contains": _op_contains, "not_contains": _op_not_contains,
    "lte": _op_lte, "len_gte": _op_len("len_gte"), "len_lte": _op_len("len_lte"),
    "regex": _op_regex, "json_field": _op_json_field,
}


def _apply(op: str, actual: Any, expected: Any) -> tuple[bool, str]:
    fn = _OPS.get(op)
    return fn(actual, expected) if fn else (False, "未知操作 %r" % op)


def verify_answer(ans: Answer, expects: dict[str, Any]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    for name, expected in expects.items():
        if name in _TOOL_CHECKS:
            passed, detail = _TOOL_CHECKS[name](ans, expected)
            # 引用类断言的 actual 要给出「引了哪些 id」，不能拿工具名冒充
            actual = ([c for c in _citation_ids(ans) if c]
                      if name.startswith("citation_") else _tool_names(ans))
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
        sp = tracer.start("agent.ask", "TURN",
                          attrs={"agent": self.name, "question": question})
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
        # 把 token / 成本 / 模型写入 span：observe 才能把成本归因到这一步，
        # 而不是只有延迟没有钱花在哪。缺字段不猜 0。
        if ans.input_tokens is not None:
            sp.attributes["prompt_tokens"] = ans.input_tokens
            sp.attributes["input_tokens"] = ans.input_tokens
        if ans.output_tokens is not None:
            sp.attributes["completion_tokens"] = ans.output_tokens
            sp.attributes["output_tokens"] = ans.output_tokens
        if ans.total_tokens is not None:
            sp.attributes["total_tokens"] = ans.total_tokens
        if ans.cost is not None:
            sp.attributes["cost"] = ans.cost
        model_name = (ans.usage or {}).get("model") or attrs.get("model")
        if model_name:
            sp.attributes["model"] = model_name
        errored = ans.decision == "ERROR" or bool(ans.error)
        tracer.end(sp, ok=not errored,
                   message=(ans.error or "decision=ERROR") if errored else "")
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


def _check_handler(handler: Callable | None) -> None:
    """构造期检查 handler 能否接 (question, turns, session)。

    旧行为：MockAgent 内部以三个位置参数调用 handler，签名不匹配抛 TypeError，
    但那个异常在 Agent.ask 里被统一压成 `decision=ERROR`——用户看到的是
    「0% 通过率」而不是「你的 lambda 少写了两个参数」，会误判成模型质量差。
    这里提前在构造时就报出来，且给出可直接抄的签名。
    """
    if handler is None:
        return
    if isinstance(handler, str):          # 允许传字符串占位（当成固定回复）
        return
    try:
        sig = inspect.signature(handler)
    except (TypeError, ValueError):
        return                            # 内建函数等拿不到签名，放行
    try:
        sig.bind("question", ["question"], None)
    except TypeError as exc:
        raise TypeError(
            "mock_agent 的 handler 需要能接收 (question, turns, session) 三个位置参数；"
            "例如 lambda q, turns=None, session=None: ...（收到 %s）" % exc) from None


def mock_agent(handler: Callable | None = None, name: str = "mock",
               thread_safe: bool = True) -> Agent:
    _check_handler(handler)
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
        # 先查自然语言注册表：register(name, spec) 注册的名字对 load 同样有效
        from .nl import registry_lookup
        registered = registry_lookup(text)
        if registered is not None:
            if registered is spec:
                raise ValueError("注册项 %r 指向自身，无法解析" % text)
            return load(registered, **cfg)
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
        # 评测中心适配器（惰性）：core 不在时直接说清楚，不把「名字写错」伪装成缺模块
        from ._bridge import adapter_agent, evalcenter_available
        if not text or not evalcenter_available():
            raise ValueError(
                "未知后端 %r：可用 mock / mcp:// / http(s):// / 适配器 .py 文件；"
                "若要用外部框架名（如 LangGraph / LlamaIndex），先用 "
                "register('LangGraph', 'mock' 或 'http://…' 或 适配器.py) 登记，"
                "或设置 ALANG_EVALCENTER 指向含 core 包的目录"
                % spec)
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


_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def _parse_json_object(text: str) -> dict[str, Any]:
    """从模型回复中提取 JSON 对象：支持裸 JSON 与 ```json 围栏，失败返回 {}。"""
    stripped = (text or "").strip()
    if not stripped:
        return {}
    candidates = [stripped]
    candidates.extend(m.group(1).strip() for m in _FENCED_JSON_RE.finditer(stripped))
    for cand in candidates:
        if not cand.startswith("{"):
            continue
        try:
            parsed = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {}


def api_agent(*, base_url: str, api_key: str, model: str,
              name: str | None = None, timeout: float = 30.0,
              system: str | None = None, temperature: float = 0.0,
              price: tuple[float, float] | None = None,
              peak: bool = False, max_tokens: int | None = None) -> Agent:
    """构造一个由 OpenAI 兼容 /chat/completions 端点驱动的 Agent。

    - 支持 DeepSeek / 千问(Qwen) / OpenAI / Moonshot 等任何 OpenAI 兼容端点。
    - 返回的 Agent 可直接喂给 press / compare / eval_suite 等所有算子。
    - 多轮：turns 列表依次作为 user 消息发送；session 暂不建模（无状态后端）。
    - usage（input/output token）原样透传到 Answer.usage，供 token 成本对比。
    - 若模型命中内置 ``PRICING`` 或显式传入 ``price=(输入价, 输出价)``（元/百万 token），
      会自动把估算成本写入 ``usage["cost"]``，供 ``fit`` 的成功成本口径使用；未知价格不猜 0。
    - ``latency_ms`` 记录真实往返耗时；``raw`` 在回答是 JSON 对象（含 ```json 围栏）时自动解析，供 ``json_field`` 断言使用。
    - ``max_tokens`` 可选限制输出长度（推理型模型请留足额度，以免 content 为空）。
    """
    import json as _json
    import time as _time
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
        payload: dict[str, Any] = {"model": model, "messages": msgs,
                                   "temperature": temperature}
        if max_tokens is not None:
            payload["max_tokens"] = int(max_tokens)
        body = _json.dumps(payload).encode("utf-8")
        req = _ur.Request(url, data=body, headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key})
        t0 = _time.perf_counter()
        with _ur.urlopen(req, timeout=timeout) as r:
            data = _json.loads(r.read().decode("utf-8"))
        latency_ms = round((_time.perf_counter() - t0) * 1000.0, 2)
        msg = data["choices"][0]["message"]["content"] or ""
        usage = dict(data.get("usage") or {})
        usage.setdefault("model", model)
        # 新版 OpenAI / Anthropic 兼容端点会在 usage 中返回缓存命中 token；
        # 不读它会把「缓存命中」按全价计，长上下文 Agent 的成本会被高估数倍。
        details = (usage.get("prompt_tokens_details")
                   or usage.get("input_tokens_details") or {})
        cached_in = details.get("cached_tokens") if isinstance(details, dict) else None
        if cached_in is None:
            cached_in = usage.get("prompt_cache_hit_tokens")
        if cached_in is None:
            cached_in = usage.get("cache_read_input_tokens")
        if cached_in is not None:
            usage.setdefault("cached_input_tokens", cached_in)
        est = estimate_cost(usage.get("prompt_tokens", usage.get("input_tokens")),
                            usage.get("completion_tokens", usage.get("output_tokens")),
                            model=model, price=price, peak=peak,
                            cached_input_tokens=cached_in)
        if est is not None:
            usage["cost"] = est
        raw = _parse_json_object(msg)
        return Answer(text=msg, decision="ANSWER", latency_ms=latency_ms,
                      usage=usage, raw=raw)

    return Agent(backend, name=name or model, version=model, thread_safe=True)


# --------------------------------------------------------------------------
# token 级成本估算（Answer.usage → 成本，支撑「谁更省 token」对比）
# --------------------------------------------------------------------------
# 价格表：元 / 百万 token（input, output）。取「空闲时段」价，高峰时段 ×2。
# 参考 DeepSeek 2026-10 官方价（缓存未命中档）：
#   deepseek-v4-pro: 输入 4.5（空闲）/ 9.0（高峰），输出 13.5 / 27.0
#   deepseek-flash (V4.1-Flash): 输入 1.0 / 2.0，输出 4.0 / 8.0
# 2026-12-22 新增前沿模型（美元价 × 7.1 折人民币；仅作预算估算，以官方账单为准）：
#   gpt-6.3-astra：$8 / $40；缓存命中输入 $0.40；上下文 >272K 时 $16 / $60（缓存输入 $0.80）
#   claude-opus-5.6：$4 / $20；缓存命中输入 $0.20
#   claude-sonnet-5.6：$2 / $10（高频日常档；未查到独立缓存命中价，不假设折扣）
FX_USD_CNY = 7.1
PRICING: dict[str, tuple[float, float]] = {
    "deepseek-v4-pro": (4.5, 13.5),
    "deepseek-flash": (1.0, 4.0),
    "deepseek-chat": (2.0, 8.0),        # 旧 V3 通道，保留兼容
    "deepseek-reasoner": (4.0, 16.0),
    "gpt-4o-mini": (1.1, 4.4),
    "gpt-6.3-astra": (56.8, 284.0),
    "claude-opus-5.6": (28.4, 142.0),
    "claude-sonnet-5.6": (14.2, 71.0),
    "moonshot-v1-8k": (12.0, 12.0),
    "qwen-turbo": (0.8, 2.0),
    # 阿里云百炼中国内地标准在线价（2026-12-20 查询，元/百万 token；未计缓存/阶梯/免费额度）：
    # qwen-flash 0.2/1.5；qwen-plus 非思考 0.8/2.0；qwen3.8-max 12/36
    "qwen-flash": (0.2, 1.5),
    "qwen-plus": (0.8, 2.0),
    "qwen3.8-max": (12.0, 36.0),
    "qwen3.8-max-0902": (12.0, 36.0),
    # 阿里云百炼上的第三方模型标准价（2026-12-20 查询，元/百万 token）：
    # glm-5.4 8/28；kimi-k3.1-pro 13/68；deepseek-v4.1-flash 闲时 1/4、忙时 2/8（此处为闲时价，忙时请显式传 price）
    "glm-5.4": (8.0, 28.0),
    "kimi-k3.1-pro": (13.0, 68.0),
    "deepseek-v4.1-flash": (1.0, 4.0),
}

# 缓存命中输入价（元 / 百万 token）。未列出的模型不假设折扣，仍按标准输入价计。
PRICING_CACHED_INPUT: dict[str, float] = {
    "gpt-6.3-astra": 2.84,      # $0.40
    "claude-opus-5.6": 1.42,    # $0.20
}

# 长上下文阶梯价：输入 token 超过阈值后，整次调用的输入/输出/缓存输入均按阶梯价计。
# 结构：model -> {"threshold": int, "price": (input, output), "cached_input": float}
LONG_CONTEXT_PRICING: dict[str, dict[str, Any]] = {
    "gpt-6.3-astra": {
        "threshold": 272_000,
        "price": (113.6, 426.0),   # $16 / $60
        "cached_input": 5.68,      # $0.80
    },
}


def _apply_pricing_catalog() -> dict[str, Any]:
    """把 pricing_catalog.json（定时抓取的官方价快照）叠加到内置价表。

    目录只覆盖它声明过的模型，不删除代码里的旧模型；也是「新模型发版后不用改
    Python 代码，只跑更新脚本」的落点。环境变量 ALANG_PRICING_CATALOG 可指向
    自定义目录（测试/离线快照）。
    """
    global FX_USD_CNY
    from .pricing_store import catalog_metrics, load_catalog
    cat = load_catalog()
    if not cat:
        return {}
    fx_val = cat.get("fx_usd_cny")
    try:
        fx = float(fx_val) if fx_val is not None else float(FX_USD_CNY)
    except (TypeError, ValueError):
        fx = float(FX_USD_CNY)
    FX_USD_CNY = fx
    applied: dict[str, Any] = {}
    models = cat.get("models") or {}
    if not isinstance(models, dict):
        return {}
    for name, entry in models.items():
        if not isinstance(name, str) or not isinstance(entry, dict):
            continue
        m = catalog_metrics(entry, fx)
        if "price" in m:
            PRICING[name] = m["price"]
        if "cached_input" in m:
            PRICING_CACHED_INPUT[name] = m["cached_input"]
        if "long_context" in m:
            LONG_CONTEXT_PRICING[name] = m["long_context"]
        applied[name] = m
    return applied


PRICING_CATALOG_APPLIED = _apply_pricing_catalog()


def _check_tokens(name: str, value: int | None) -> int:
    """token 数的入参校验：None 视为 0，但负数/布尔/非整数必须拒绝。

    旧实现用 `value or 0`，-100 是 truthy 会原样参与计算，于是
    estimate_cost(-100, -50) 返回 +0.001125 的负成本 —— 一条负成本不会让
    任何账目报错，只会悄悄污染汇总。宁可显式报错。
    """
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("%s 必须是整数或 None，实际为 %r" % (name, value))
    if value < 0:
        raise ValueError("%s 不能为负，实际为 %d" % (name, value))
    return value


def estimate_cost(input_tokens: int | None, output_tokens: int | None,
                  model: str | None = None,
                  price: tuple[float, float] | None = None,
                  peak: bool = False,
                  cached_input_tokens: int | None = None) -> float | None:
    """按 (元/百万 token) 估算一次调用的成本。

    - model 命中 PRICING 表时用表内价；否则需显式传 price。
    - 显式 price 优先于内置表（缓存折扣与长上下文阶梯均不覆盖显式价）。
    - cached_input_tokens 是输入 token 中命中提示缓存的子集，按缓存输入价计。
    - 命中 LONG_CONTEXT_PRICING 且输入超过阈值时，整次调用按长上下文档计价。
    - peak=True 表示按高峰时段价（空闲价 ×2）估算。
    - input/output 都缺失时返回 None（无法估算）。
    - 负数或非整数 token 数抛 ValueError：负成本是脏数据，不是可估算值。
    """
    ip = _check_tokens("input_tokens", input_tokens)
    op = _check_tokens("output_tokens", output_tokens)
    cached = _check_tokens("cached_input_tokens", cached_input_tokens)
    if cached > ip:
        raise ValueError("cached_input_tokens(%d) 不能大于 input_tokens(%d)" % (cached, ip))
    if not ip and not op:
        return None
    cached_rate: float | None = None
    if price is not None:
        pass
    else:
        key = model or ""
        price = PRICING.get(key)
        if price is not None:
            cached_rate = PRICING_CACHED_INPUT.get(key)
            tier = LONG_CONTEXT_PRICING.get(key)
            if tier and ip > int(tier["threshold"]):
                price = tuple(tier["price"])  # type: ignore[assignment]
                cached_rate = tier.get("cached_input")
    if price is None:
        return None
    mult = 2.0 if peak else 1.0
    if cached and cached_rate is not None:
        in_cost = ((cached / 1_000_000) * cached_rate
                   + ((ip - cached) / 1_000_000) * price[0]) * mult
    else:
        in_cost = (ip / 1_000_000) * price[0] * mult
    out_cost = (op / 1_000_000) * price[1] * mult
    return round(in_cost + out_cost, 6)
