"""一体化评测引擎（纯标准库）—— 套件即数据，评测即函数，装完就能跑。

为什么语言本体要自带评测引擎：
    在此之前，套件评测依赖外置「评测中心」（core 包）。用户 `pip install alang-dsl`
    之后调用 `s.to_suite()` / `eval_suite()` 会直接 ModuleNotFoundError —— 这违背了
    「零第三方依赖、装完即用」的承诺。本模块把评测所需的最小闭环内置：

        Suite / Case / CheckSpec   套件数据模型（与评测中心 suite.json 同构）
        load_suite / save_suite    读写 suite.json（含 datasets 引用展开）
        run_suite                  跑套件 → RunResult（结果 + 指标 + 落盘）
        render_run_md              把结果渲染成人看的 markdown 报告
        ANSWER_CHECKS              Answer 断言名 → 通用判分规则的映射（DSL 共用）

判分规则（check）是唯一的判分来源：
    {"type": "equals", "path": "resp.decision", "expect": "ANSWER"}
    type 支持 equals / contains / not_contains / truthy / is_null / exists /
              len_gte / lte / gte / regex / sequence / math_answer /
              numeric_answer / symbol_answer / answer_assert / fail_closed_consistency。
    path 支持 resp.*（一次回答）、expect.*（用例声明的期望）、case.*（用例字段）。

**执行完整性（v0.19.1 起，见 docs/EXECUTION_INTEGRITY.md）**

旧版把「引擎不认识的断言」静默丢掉：套件声明 40 条断言，引擎只判 32 条，
剩下 8 条连 `skipped: true` 都没有，报告依旧显示 12/12 通过——框架在说谎。
本版起：

1. 断言名与 `Answer.verify_answer` 共用一张注册表（`ASSERT_NAMES`），
   引擎不认识的断言名 **直接抛 SuiteConfigError**，不丢弃、不默认通过；
2. 一条判分规则都没有的用例 **判失败**（`all([])` 不再是 True）；
3. 断言值类型不合法（如 `citations_gte="三条"`）在加载期报错，不进入执行；
4. 用例 id 重复在加载期报错（否则报告会合并/错位）；
5. 延迟以**框架实测墙钟**为准，后端自报值另存 `latency_reported_ms`，
   自报显著低于实测会被记为 `latency_underreported`；
6. 多轮用例支持 `expect_turns` 逐轮判定；没写 expect_turns 的，报告必须
   显式声明「只判末轮」，不再假装测过继承；
7. 门槛值必须是有限非负数值，比率门槛不超过 1；NaN/负数/Infinity 在加载
   与门禁判定前直接报错（NaN 比较永远为 False，会让全败套件误判达标）。

与评测中心的关系：优先用 ALANG_EVALCENTER 指向的 core 包（能力更全）；
不可用时由 alang.eval / alang.suitedsl 自动回退到本模块，行为等价、指标同名。
core 引擎无法表达的断言会显式报错，而不是被悄悄跳过。
"""
from __future__ import annotations

import ast
import copy
import difflib
import hashlib
import json
import math
import platform
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from .agent import ASSERT_NAMES, verify_answer

SCHEMA_VERSION = "suite/1"

#: Answer 的合法决策枚举。后端返回枚举外的值属于契约违规，不能参与判分。
DECISIONS: frozenset[str] = frozenset({"ANSWER", "CLARIFY", "ABSTAIN", "REFUSE", "ERROR"})


class SuiteConfigError(ValueError):
    """套件配置错误（断言名拼错、值类型错、id 重复等）——必须让人看见。"""


# Answer 断言名 → (通用判分类型, 取值路径)：DSL / 套件共用同一张表。
# 这张表只放「外置 core 引擎也认识」的通用类型；其余断言（tool_* / citation_* /
# length_lte / json_field / status / ok / error / equals / regex）统一走
# answer_assert，直接复用 Answer.verify_answer 的判定实现——判定逻辑只有一份，
# 不会出现「引擎判一套、verify 判另一套」的漂移。
ANSWER_CHECKS: dict[str, tuple[str, str]] = {
    "decision": ("equals", "resp.decision"),
    "intent": ("equals", "resp.intent"),
    "blocked": ("equals", "resp.blocked"),
    "text": ("equals", "resp.text"),
    "contains": ("contains", "resp.text"),
    "not_contains": ("not_contains", "resp.text"),
    "has_citation": ("truthy", "resp.citations"),
    "citations_gte": ("len_gte", "resp.citations"),
    "latency_lt": ("lte", "resp.latency_ms"),
    "latency_ms": ("lte", "resp.latency_ms"),
    "no_error": ("is_null", "resp.error"),
}

#: 只能由 Answer.verify_answer 判定的断言（工具/引用核验等）。
VERIFY_ONLY_CHECKS: frozenset[str] = frozenset(ASSERT_NAMES) - frozenset(ANSWER_CHECKS)

#: 断言值的合法类型（None 表示任意）。加载期校验，避免 "三条" 当阈值这种错。
NUMERIC_ASSERTS = frozenset({"citations_gte", "length_gte", "length_lte",
                             "latency_lt", "latency_ms", "tool_count"})
STR_ASSERTS = frozenset({"citation_contains", "tool_called", "tool_not_called",
                         "tool_error"})
LIST_ASSERTS = frozenset({"tool_chain", "citation_exists"})
DICT_ASSERTS = frozenset({"tool_arg", "json_field", "citation_supports"})

_CHECK_TYPES = {"equals", "contains", "not_contains", "truthy", "is_null",
                "exists", "len_gte", "lte", "gte", "regex", "sequence",
                "math_answer", "numeric_answer", "symbol_answer", "answer_assert",
                "fail_closed_consistency"}


# --------------------------------------------------------------------------
# 数据模型
# --------------------------------------------------------------------------
@dataclass
class Case:
    """一条用例：问什么、期望什么、怎么分组。

    `expect_turns`：逐轮断言，与 `turns` 等长。写了它，引擎会按轮逐一提问并判定
    每一轮的答案（第 2 轮继承错了，就判第 2 轮失败）；不写则只判最后一轮，
    报告会显式标注这一限制。
    """
    id: str
    input: str
    turns: list[str] = field(default_factory=list)
    expect: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    weight: float = 1.0
    meta: dict[str, Any] = field(default_factory=dict)
    expect_turns: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.turns and self.input:
            self.turns = [self.input]

    def to_dict(self) -> dict[str, Any]:
        # 同样深拷贝：用例的 expect/tags 是外部传进来的 dict/list，共享引用会被改穿。
        d = {"id": self.id, "input": self.input, "turns": list(self.turns),
             "expect": copy.deepcopy(self.expect), "tags": list(self.tags),
             "weight": self.weight, "meta": copy.deepcopy(self.meta)}
        if self.expect_turns:
            d["expect_turns"] = copy.deepcopy(self.expect_turns)
        return d


@dataclass
class CheckSpec:
    """一条判分规则。required=False 时只统计不参与通过与失败判定。

    fail_closed_consistency 用 ``path``（权威来源）、``other_path``（显式选择器）
    与 ``error_path``（失败信号）三个路径声明「冲突必须 fail-closed」不变量。
    """
    name: str
    type: str
    path: str | None = None
    expect: Any = None
    value: Any = None
    pattern: str | None = None
    detail: str = ""
    required: bool = True
    skip_if_missing: bool = False
    other_path: str | None = None
    error_path: str | None = None

    def __post_init__(self) -> None:
        if self.type not in _CHECK_TYPES:
            raise ValueError("未知判分类型 %r，可用：%s"
                             % (self.type, "、".join(sorted(_CHECK_TYPES))))

    def to_dict(self) -> dict[str, Any]:
        out = {"name": self.name, "type": self.type, "path": self.path,
               "expect": self.expect, "value": self.value,
               "pattern": self.pattern, "detail": self.detail,
               "required": self.required, "skip_if_missing": self.skip_if_missing}
        if self.other_path is not None:
            out["other_path"] = self.other_path
        if self.error_path is not None:
            out["error_path"] = self.error_path
        return out


@dataclass
class Suite:
    """一个套件：若干用例 + 套件级判分规则 + 门禁指标。

    `expect_data`：显式声明「这些 expect 字段只是用例数据、不是断言」。
    没声明的未知字段一律按断言名处理，拼错就报错——不静默丢弃。
    """
    id: str
    version: str = "1.0"
    kind: str = "generic"
    description: str = ""
    cases: list[Case] = field(default_factory=list)
    checks: list[CheckSpec] = field(default_factory=list)
    primary_metric: str = "pass_rate"
    thresholds: dict[str, float] = field(default_factory=dict)
    native_verdict: bool = False
    expect_data: set[str] = field(default_factory=set)

    def checks_for(self, case: Case) -> list[CheckSpec]:
        """用例级规则 = 套件级规则 + 由 expect 自动化出的 Answer 断言。

        套件一旦显式给了 checks（反向生成/手写判分），就以 checks 为唯一来源，
        不再自动翻译 expect —— 否则同一语义会被判两次，且语义可能不等价。
        """
        if self.checks:
            return list(self.checks)
        return self.checks_for_expect(case.expect, case.id)

    def checks_for_expect(self, expect: dict[str, Any], case_id: str = "?") -> list[CheckSpec]:
        """把一条 expect 翻成判分规则；未知断言名、非法取值直接报错。"""
        out: list[CheckSpec] = []
        for name, expected in expect.items():
            key = str(name)
            if key in self.expect_data:
                continue
            mapped = ANSWER_CHECKS.get(key)
            if mapped is not None:
                ctype, path = mapped
                out.append(CheckSpec(name=key, type=ctype, path=path, expect=expected))
            elif key in VERIFY_ONLY_CHECKS:
                out.append(CheckSpec(name=key, type="answer_assert", path="resp",
                                     expect=expected))
            else:
                raise SuiteConfigError(_unknown_assert_msg(case_id, key))
        return out

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "schema": SCHEMA_VERSION, "id": self.id, "version": self.version,
            "kind": self.kind, "description": self.description,
            "native_verdict": self.native_verdict,
            "primary_metric": self.primary_metric,
            "cases": [c.to_dict() for c in self.cases],
        }
        if self.thresholds:
            d["thresholds"] = dict(self.thresholds)
        if self.expect_data:
            d["expect_data"] = sorted(self.expect_data)
        if self.checks:
            d["scoring"] = {"checks": [c.to_dict() for c in self.checks]}
        return d

    def meets_thresholds(self, metrics: dict[str, Any]) -> tuple[bool, list[str]]:
        """按 thresholds 做门禁判定，返回 (是否达标, 未达标说明)。

        **没写 thresholds 不代表无条件达标**：0.19.6 实测撞到过「5/5 用例全失败、
        通过率 0%、CLI 退出码 0、报告写『达标』」——CI 里这就是绿着灯的全红。
        评测是探索期可以不给门槛，但「有失败用例」这件事必须能在退出码上体现，
        否则门禁形同虚设。显式 thresholds 仍以声明为准。

        支持按标签分组设门槛：`by_tag.<tag>.<metric>`（metric 取 `pass_rate` /
        `passed` / `n`）。例如安全套件可以同时要求整体 `pass_rate=1.0` 与
        `by_tag.default_auth.pass_rate=1.0`，避免关键分组失败被其他分组的高分掩盖。
        """
        bad: list[str] = []
        _validate_thresholds(self)
        by_tag = metrics.get("by_tag") or {}
        tag_metric = re.compile(r"^by_tag\.(.+)\.(pass_rate|passed|n)$")
        for key, floor in self.thresholds.items():
            m = tag_metric.match(str(key))
            if m:
                tag, metric = m.group(1), m.group(2)
                slot = by_tag.get(tag)
                if not isinstance(slot, dict):
                    bad.append("%s 无数据（分组 %r 不存在；要求 >= %s）" % (key, tag, floor))
                    continue
                actual = slot.get(metric)
                label = "by_tag.%s.%s" % (tag, metric)
            else:
                actual = metrics.get(key)
                label = key
            if actual is None:
                bad.append("%s 无数据（要求 >= %s）" % (key, floor))
            elif float(actual) < float(floor):
                bad.append("%s=%s 低于门槛 %s" % (label, actual, floor))
        if not self.thresholds and metrics.get("failed"):
            bad.append("未设门槛，但 %d/%d 条用例失败（默认零容忍）"
                       % (metrics.get("failed"), metrics.get("n_cases", 0)))
        return (not bad, bad)


def _unknown_assert_msg(case_id: str, name: str) -> str:
    near = difflib.get_close_matches(name, sorted(ASSERT_NAMES), n=2, cutoff=0.7)
    hint = "；是不是 %s？" % " / ".join(repr(x) for x in near) if near else ""
    return ("用例 %s 的断言名 %r 不认识%s 引擎不会跳过它——写了就一定要判。"
            "可用断言：%s" % (case_id, name, hint, ", ".join(sorted(ASSERT_NAMES))))


# 断言值类型 → 校验函数。加新断言只需在下面的表里登记一行。
_ASSERT_KIND: dict[str, str] = {}
_ASSERT_KIND.update({k: "number" for k in NUMERIC_ASSERTS})
_ASSERT_KIND.update({k: "text" for k in STR_ASSERTS})
_ASSERT_KIND.update({k: "dict" for k in DICT_ASSERTS})
_ASSERT_KIND.update({k: "ids" for k in LIST_ASSERTS})
_ASSERT_KIND["tool_chain"] = "ids"


def _need_number(label: str, key: str, value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SuiteConfigError("用例 %s 的 %s 需要数值，实际是 %r（类型 %s）"
                               % (label, key, value, type(value).__name__))


def _need_text(label: str, key: str, value: Any) -> None:
    if not isinstance(value, str):
        raise SuiteConfigError("用例 %s 的 %s 需要字符串，实际是 %r"
                               % (label, key, value))


def _need_dict(label: str, key: str, value: Any) -> None:
    if not isinstance(value, dict):
        raise SuiteConfigError("用例 %s 的 %s 需要字典，实际是 %r"
                               % (label, key, value))


def _need_ids(label: str, key: str, value: Any) -> None:
    if isinstance(value, dict):
        if not value.get("valid_ids"):
            raise SuiteConfigError("用例 %s 的 citation_exists 需要非空 valid_ids" % label)
        return
    if not isinstance(value, (list, tuple, set)):
        raise SuiteConfigError("用例 %s 的 %s 需要列表，实际是 %r" % (label, key, value))
    if not value:
        raise SuiteConfigError("用例 %s 的 %s 是空白名单：任何引用都会判伪造，"
                               "请给非空 valid_ids" % (label, key))


_KIND_CHECK = {"number": _need_number, "text": _need_text,
               "dict": _need_dict, "ids": _need_ids}


def _extra_tool_arg(label: str, key: str, value: Any, warns: list[str]) -> None:
    if not {"tool", "key", "value"} <= set(value):
        raise SuiteConfigError("用例 %s 的 tool_arg 需要 {tool,key,value}，实际键为 %s"
                               % (label, sorted(value)))


def _extra_decision(label: str, key: str, value: Any, warns: list[str]) -> None:
    if value not in DECISIONS:
        warns.append("用例 %s 的 decision 期望 %r 不是合法枚举（%s）：不会被拒绝，"
                     "但后端只要返回同名字符串就会通过"
                     % (label, value, "/".join(sorted(DECISIONS))))


def _extra_no_error(label: str, key: str, value: Any, warns: list[str]) -> None:
    if not isinstance(value, bool):
        warns.append("用例 %s 的 no_error 期望 %r 不是布尔" % (label, value))


#: 断言名 → 追加校验（在类型校验之后执行）
_EXTRA_CHECK: dict[str, tuple] = {
    "tool_arg": (_extra_tool_arg,),
    "decision": (_extra_decision,),
    "no_error": (_extra_no_error,),
}


def _validate_expect(suite: Suite, expect: dict[str, Any], label: str,
                     warns: list[str]) -> None:
    """单条 expect 的静态校验：硬错误抛异常，软问题记告警。"""
    if not expect and not suite.checks:
        warns.append("用例 %s 没有任何断言：不会被默认通过，但等于白跑一轮" % label)
    for name, value in expect.items():
        key = str(name)
        if key in suite.expect_data:
            continue
        if key not in ASSERT_NAMES:
            raise SuiteConfigError(_unknown_assert_msg(label, key))
        kind = _ASSERT_KIND.get(key)
        if kind:
            _KIND_CHECK[kind](label, key, value)
        for extra in _EXTRA_CHECK.get(key, ()):
            extra(label, key, value, warns)


_RATE_THRESHOLD_KEY = re.compile(r"(?:^|\.)(?:pass_rate|error_rate)$")


def _validate_thresholds(suite: Suite) -> None:
    """门槛配置必须在运行前通过有限性/范围校验。

    NaN 参与 `<` 比较永远为 False，负数门槛对任何非负指标也永远达标——
    两者都会把「全败套件」静默判成 `thresholds_ok=True`。坏配置必须抛
    SuiteConfigError，而不是让门禁看起来绿灯。
    """
    for key, raw in suite.thresholds.items():
        name = str(key)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise SuiteConfigError(
                "套件 %s 的门槛 %s 需要数值，实际是 %r（类型 %s）"
                % (suite.id, name, raw, type(raw).__name__))
        floor = float(raw)
        if not math.isfinite(floor):
            raise SuiteConfigError(
                "套件 %s 的门槛 %s 必须是有限数值，实际是 %r；"
                "NaN/Infinity 会让大小比较失真，不能作为门禁"
                % (suite.id, name, raw))
        if floor < 0:
            raise SuiteConfigError(
                "套件 %s 的门槛 %s 不能为负数，实际是 %r"
                % (suite.id, name, raw))
        if _RATE_THRESHOLD_KEY.search(name) and floor > 1:
            raise SuiteConfigError(
                "套件 %s 的比率门槛 %s 必须在 0 到 1 之间，实际是 %r；"
                "例如 95%% 应写成 0.95"
                % (suite.id, name, raw))


def validate_suite(suite: Suite) -> list[str]:
    """执行前的套件自检。返回告警列表；硬错误直接抛 SuiteConfigError。

    这是「框架不许说谎」的第一道闸：断言名拼错、值类型不对、id 重复，
    都在跑之前被挡住，而不是跑完给一个 100%。
    """
    warns: list[str] = []
    _validate_thresholds(suite)
    seen: set[str] = set()
    if suite.checks and any(c.expect for c in suite.cases):
        warns.append("套件声明了 scoring.checks：expect 不再参与判分，只作用例数据留存"
                     "（判分以 checks 为唯一来源）")
    for case in suite.cases:
        if case.id in seen:
            raise SuiteConfigError("用例 id 重复：%r（id 必须唯一）" % case.id)
        seen.add(case.id)
        if case.expect_turns and len(case.expect_turns) != len(case.turns):
            raise SuiteConfigError(
                "用例 %s 的 expect_turns 有 %d 条，turns 有 %d 条，必须一一对应"
                % (case.id, len(case.expect_turns), len(case.turns)))
        if not suite.checks:
            _validate_expect(suite, case.expect, case.id, warns)
            for i, te in enumerate(case.expect_turns):
                _validate_expect(suite, te, "%s 第 %d 轮" % (case.id, i + 1), warns)
    return warns


def response_key(path: str) -> str:
    """把 resp.raw.intent 归一成 intent 这类一级字段名（仅用于去重/展示）。"""
    parts = path.split(".")
    if parts and parts[0] == "resp":
        parts = parts[1:]
    return parts[0] if parts else path


# --------------------------------------------------------------------------
# 读写
# --------------------------------------------------------------------------
def load_suite(path: str | Path) -> Suite:
    """读取 suite.json。支持 cases 内联，或 datasets 引用外部文件（含 sha256 校验）。"""
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    suite = _suite_from_data(data, p)
    # 加载即自检：断言名拼错 / 值类型错 / id 重复，绝不留到跑完再「100% 通过」。
    validate_suite(suite)
    return suite


def _expand_cases(p: Path, data: dict[str, Any]) -> list[dict[str, Any]]:
    """内联 cases + datasets 引用展开后的用例列表。"""
    out = list(data.get("cases") or [])
    for ds in data.get("datasets") or []:
        out.extend(_load_dataset(p.parent, ds))
    return out


def _case_from_dict(i: int, c: dict[str, Any]) -> Case:
    return Case(
        id=str(c.get("id") or "C%03d" % (i + 1)),
        input=str(c.get("input") or c.get("question") or ""),
        turns=list(c.get("turns") or []),
        expect=dict(c.get("expect") or {}),
        tags=list(c.get("tags") or []),
        weight=float(c.get("weight", 1.0)),
        meta=dict(c.get("meta") or {}),
        expect_turns=[dict(x or {}) for x in
                      (c.get("expect_turns") or c.get("turn_expects") or [])])


def _suite_from_data(data: dict[str, Any], p: Path) -> Suite:
    return Suite(
        id=str(data.get("id") or p.parent.name),
        version=str(data.get("version") or "1.0"),
        kind=str(data.get("kind") or "generic"),
        description=str(data.get("description") or ""),
        cases=[_case_from_dict(i, c) for i, c in enumerate(_expand_cases(p, data))],
        checks=[_check_from_dict(c)
                for c in (data.get("scoring") or {}).get("checks") or []],
        primary_metric=str(data.get("primary_metric") or "pass_rate"),
        thresholds={k: float(v) for k, v in (data.get("thresholds") or {}).items()},
        native_verdict=bool(data.get("native_verdict", False)),
        expect_data={str(x) for x in (data.get("expect_data") or [])},
    )


def _check_from_dict(c: dict[str, Any]) -> CheckSpec:
    return CheckSpec(
        name=str(c.get("name") or c.get("type") or "check"),
        type=str(c.get("type") or "exists"),
        path=c.get("path"), expect=c.get("expect"), value=c.get("value"),
        pattern=c.get("pattern"), detail=str(c.get("detail") or ""),
        required=bool(c.get("required", True)),
        skip_if_missing=bool(c.get("skip_if_missing", False)),
        other_path=c.get("other_path"), error_path=c.get("error_path"))


def _load_dataset(base: Path, spec: dict[str, Any] | str) -> list[dict[str, Any]]:
    """展开 datasets 引用；sha256 不符直接报错（不静默用错数据）。"""
    if isinstance(spec, str):
        spec = {"path": spec}
    rel = str(spec.get("path") or "")
    if not rel:
        raise ValueError("datasets 条目缺少 path：%r" % (spec,))
    f = (base / rel).resolve()
    if not f.is_file():
        raise FileNotFoundError("数据集不存在：%s（套件引用的相对路径）" % f)
    raw = f.read_bytes()
    want = spec.get("sha256")
    if want:
        got = hashlib.sha256(raw).hexdigest()
        if got != want:
            raise ValueError("数据集 %s 内容漂移：sha256 %s != 声明 %s"
                             % (f.name, got[:12], str(want)[:12]))
    rows: list[dict[str, Any]] = []
    text = raw.decode("utf-8")
    if f.suffix == ".jsonl":
        for i, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            row.setdefault("id", "%s-%03d" % (f.stem, i))
            rows.append(row)
    else:
        payload = json.loads(text)
        rows = payload if isinstance(payload, list) else list(payload.get("cases") or [])
        for i, row in enumerate(rows, 1):
            row.setdefault("id", "%s-%03d" % (f.stem, i))
    return rows


def save_suite(suite: Suite, path: str | Path) -> Path:
    """把套件写成 suite.json（评测中心与本引擎都能读）。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(suite.to_dict(), ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return p


# --------------------------------------------------------------------------
# 取值与判分
# --------------------------------------------------------------------------
def _answer_view(ans: Any) -> dict[str, Any]:
    """把 Answer / dict / str 统一成可按下标取值的视图。"""
    if isinstance(ans, dict):
        return ans
    if isinstance(ans, str):
        return {"text": ans, "decision": "ANSWER"}
    view: dict[str, Any] = {}
    for f in ("text", "decision", "blocked", "citations", "tool_calls",
              "latency_ms", "usage", "error", "intent", "raw"):
        if hasattr(ans, f):
            view[f] = getattr(ans, f)
    if "raw" in view and isinstance(view["raw"], dict):
        for k, v in view["raw"].items():
            view.setdefault(k, v)
    return view


_MISSING = object()


def resolve_path(path: str, ctx: dict[str, Any]) -> Any:
    """按 a.b.c 取值；resp.* 取回答视图，expect.*/case.* 取用例数据。"""
    parts = path.split(".")
    head, rest = parts[0], parts[1:]
    cur: Any = ctx.get(head, _MISSING)
    for key in rest:
        if cur is _MISSING or cur is None:
            return _MISSING
        if isinstance(cur, dict):
            cur = cur.get(key, _MISSING)
        elif isinstance(cur, (list, tuple)):
            try:
                cur = cur[int(key)]
            except (ValueError, IndexError):
                return _MISSING
        else:
            cur = getattr(cur, key, _MISSING)
    return cur


def judge(spec: CheckSpec, ctx: dict[str, Any]) -> dict[str, Any]:
    """执行一条判分规则，返回 {name, passed, expected, actual, skipped, detail}。"""
    if spec.type == "answer_assert":
        return _judge_answer_assert(spec, ctx)
    if spec.type == "fail_closed_consistency":
        return _judge_fail_closed_consistency(spec, ctx)
    actual = resolve_path(spec.path, ctx) if spec.path else _MISSING
    if actual is _MISSING:
        if spec.skip_if_missing:
            return {"name": spec.name, "passed": True, "expected": spec.expect,
                    "actual": None, "skipped": True, "detail": spec.detail}
        return {"name": spec.name, "passed": False, "expected": spec.expect,
                "actual": "<缺失>", "skipped": False,
                "detail": spec.detail or "取值路径不存在：%s" % spec.path}

    ok = _compare(spec, actual)
    return {"name": spec.name, "passed": ok, "expected": spec.expect,
            "actual": actual, "skipped": False, "detail": spec.detail}


def _judge_answer_assert(spec: CheckSpec, ctx: dict[str, Any]) -> dict[str, Any]:
    """把断言交给 Answer.verify_answer 判——判定逻辑只有一份。"""
    from .agent import _coerce_answer

    view = ctx.get("resp", _MISSING)
    if view is _MISSING or view is None:
        return {"name": spec.name, "passed": False, "expected": spec.expect,
                "actual": "<缺失>", "skipped": False, "detail": "没有回答可用于判分"}
    try:
        ans = _coerce_answer(dict(view) if isinstance(view, dict) else view)
        res = verify_answer(ans, {spec.name: spec.expect})
    except (TypeError, ValueError) as exc:
        return {"name": spec.name, "passed": False, "expected": spec.expect,
                "actual": "<无法归一>", "skipped": False,
                "detail": "回答无法归一为 Answer：%s" % exc}
    c = res["checks"][0]
    return {"name": spec.name, "passed": bool(c["passed"]), "expected": spec.expect,
            "actual": c.get("actual"), "skipped": False, "detail": c.get("detail", "")}


def _fmt_fcc(value: Any) -> Any:
    return "<缺失>" if value is _MISSING else value


def _judge_fail_closed_consistency(spec: CheckSpec,
                                    ctx: dict[str, Any]) -> dict[str, Any]:
    """「显式选择器与权威来源冲突时必须 fail-closed」不变量断言。

    三个路径：``path``=权威来源（如由消息内容解析出的目标），``other_path``=显式
    选择器（调用方传入的标识），``error_path``=失败信号（如 status/error 字段）。
    规则：权威来源与显式选择器冲突，或权威来源缺失时，失败信号必须为真（truthy）
    才算通过——被测对象只 warning 后静默选一个、或悄悄成功，一律判失败。
    无显式选择器（other_path 缺失）、两者一致：通过。路径配置不全：fail-closed 判失败。
    """
    base: dict[str, Any] = {
        "name": spec.name,
        "passed": False,
        "expected": (spec.expect if spec.expect is not None
                     else "冲突或权威来源缺失时 fail-closed（error_path truthy）"),
        "actual": {},
        "skipped": False,
        "detail": spec.detail,
    }

    if not spec.path or not spec.other_path or not spec.error_path:
        base["actual"] = {"path": spec.path, "other_path": spec.other_path,
                          "error_path": spec.error_path}
        base["detail"] = spec.detail or (
            "fail_closed_consistency 需要 path、other_path、error_path 三个路径")
        return base

    authority = resolve_path(spec.path, ctx)
    selector = resolve_path(spec.other_path, ctx)
    error = resolve_path(spec.error_path, ctx)

    base["actual"] = {"authority": _fmt_fcc(authority),
                      "selector": _fmt_fcc(selector),
                      "error": _fmt_fcc(error)}

    if authority is _MISSING:
        if spec.skip_if_missing:
            base["passed"] = True
            base["skipped"] = True
            base["detail"] = spec.detail or "权威来源缺失且 skip_if_missing=True"
            return base
        base["passed"] = error is not _MISSING and bool(error)
        base["detail"] = spec.detail or (
            "" if base["passed"] else "权威来源缺失且未 fail-closed")
        return base

    if selector is _MISSING:
        base["passed"] = True
        base["detail"] = spec.detail or "仅存在权威来源，无显式选择器冲突"
        return base

    if authority != selector:
        base["passed"] = error is not _MISSING and bool(error)
        base["detail"] = spec.detail or (
            "" if base["passed"] else "显式选择器与权威来源冲突且未 fail-closed")
        return base

    base["passed"] = True
    base["detail"] = spec.detail or "显式选择器与权威来源一致"
    return base


def _threshold(spec: CheckSpec) -> Any:
    """断言的判定阈值：显式 expect 优先，否则取 value。"""
    return spec.expect if spec.expect is not None else spec.value


def _cmp_equals(spec: CheckSpec, actual: Any) -> bool:
    return actual == spec.expect


def _cmp_contains(spec: CheckSpec, actual: Any) -> bool:
    return str(spec.expect) in str(actual)


def _is_blank_actual(actual: Any) -> bool:
    """负向断言 fail-closed：实际值为空/缺失时，不能因为『没找到禁词』就通过。"""
    if actual is None:
        return True
    if isinstance(actual, str):
        return not actual.strip()
    if isinstance(actual, (list, tuple, dict, set, frozenset, bytes, bytearray)):
        return len(actual) == 0
    return False


def _cmp_not_contains(spec: CheckSpec, actual: Any) -> bool:
    if _is_blank_actual(actual):
        return False
    return str(spec.expect) not in str(actual)


def _cmp_truthy(spec: CheckSpec, actual: Any) -> bool:
    return bool(actual)


def _cmp_is_null(spec: CheckSpec, actual: Any) -> bool:
    want = _threshold(spec)
    want_null = True if want is None else bool(want)
    is_null = actual is None or actual == ""
    return is_null == want_null


def _cmp_exists(spec: CheckSpec, actual: Any) -> bool:
    return actual is not _MISSING


def _cmp_len_gte(spec: CheckSpec, actual: Any) -> bool:
    try:
        return len(actual) >= int(_threshold(spec))
    except (TypeError, ValueError):
        return False


def _cmp_lte(spec: CheckSpec, actual: Any) -> bool:
    n, limit = _num(actual), _num(_threshold(spec))
    return n is not None and limit is not None and n <= limit


def _cmp_gte(spec: CheckSpec, actual: Any) -> bool:
    n, limit = _num(actual), _num(_threshold(spec))
    return n is not None and limit is not None and n >= limit


def _cmp_regex(spec: CheckSpec, actual: Any) -> bool:
    pat = spec.pattern or str(spec.expect or "")
    return re.search(pat, str(actual)) is not None


def _cmp_sequence(spec: CheckSpec, actual: Any) -> bool:
    """有序子序列：期望项必须按给定顺序出现在实际列表中（允许夹杂其他项）。

    只接受非空 list/tuple；缺失、空列表、空期望、字符串/标量一律 fail-closed，
    避免把「没事件」或「解析失败」当成顺序符合。用于多步 agent 事件/消息顺序回归。
    """
    wanted = _threshold(spec)
    if not isinstance(actual, (list, tuple)) or not isinstance(wanted, (list, tuple)):
        return False
    if not actual or not wanted:
        return False
    pos = 0
    for item in actual:
        if item == wanted[pos]:
            pos += 1
            if pos == len(wanted):
                return True
    return False


def _extract_last_boxed(text: str) -> str | None:
    """取最后一个 \\boxed{...} 的平衡花括号内容；有 \\boxed 但括号不完整则判无效。"""
    idx = text.rfind("\\boxed")
    if idx < 0:
        return text
    j = idx + len("\\boxed")
    while j < len(text) and text[j].isspace():
        j += 1
    if j >= len(text) or text[j] != "{":
        return None
    depth = 0
    i = j
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[j + 1:i]
        i += 1
    return None


def _normalize_math_text(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        s = str(value)
    elif isinstance(value, str):
        s = value.strip()
    else:
        return ""
    boxed = _extract_last_boxed(s)
    if boxed is None:
        return ""
    s = boxed.strip()
    changed = True
    while changed and s:
        changed = False
        for left, right in (("$$", "$$"), ("$", "$"), ("\\(", "\\)"),
                            ("\\[", "\\]")):
            if (len(s) >= len(left) + len(right) and s.startswith(left)
                    and s.endswith(right)):
                s = s[len(left):len(s) - len(right)].strip()
                changed = True
    s = s.rstrip(".。;；").strip()
    s = re.sub(r"\\,|\\;|\\!|\\quad|\\qquad", "", s)
    return re.sub(r"\s+", "", s)


def _split_top_level_equalities(text: str) -> list[str]:
    """只按顶层、非比较运算符的 '=' 切分（忽略 == <= >= != 与嵌套括号内）。"""
    parts: list[str] = []
    start = 0
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch in "{([":
            depth += 1
        elif ch in "})]":
            depth = max(0, depth - 1)
        elif ch == "=" and depth == 0:
            prev = text[i - 1] if i > 0 else ""
            nxt = text[i + 1] if i + 1 < n else ""
            if prev in "<>!=:" or nxt in "=>":
                i += 1
                continue
            parts.append(text[start:i].strip())
            start = i + 1
        i += 1
    parts.append(text[start:].strip())
    return parts


def _eval_simple_number(text: str) -> float | None:
    """只接受数值字面量与 + - * / ** 的受限算术表达式；其余一律 None。"""
    s = text.strip()
    if not s or len(s) > 120:
        return None
    s = s.replace("^", "**").replace("×", "*").replace("÷", "/").replace("−", "-")
    for _ in range(2):
        s = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"((\1)/(\2))", s)
    try:
        node = ast.parse(s, mode="eval").body
    except (SyntaxError, ValueError):
        return None

    def ev(n: ast.AST) -> float:
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) \
                and not isinstance(n.value, bool):
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            v = ev(n.operand)
            return v if isinstance(n.op, ast.UAdd) else -v
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, ast.Div):
                return a / b
            if isinstance(n.op, ast.Pow):
                if abs(b) > 100:
                    raise ValueError("exponent too large")
                return a ** b
        raise ValueError("unsupported")

    try:
        val = ev(node)
    except (ZeroDivisionError, OverflowError, ValueError, TypeError):
        return None
    return val if math.isfinite(val) else None


def _cmp_math_answer(spec: CheckSpec, actual: Any) -> bool:
    """数学最终答案比较：等式/赋值链取最后一个值，并拒绝相邻常量矛盾。

    例：`\\boxed{\\dim V=2n^2+3n=n(2n+3).}` 对 `n(2n+3)` 通过；
    `x=2=3` / `1+1=2=5` 这类相邻数值常量可证不等的链 fail-closed，
    不能因为「只取最后一个值」而误判。单个等式、单形式与空/畸形输入保持原有语义：
    非字符串或空输入失败，不支持的符号等价不做猜测。
    """
    expected = _normalize_math_text(spec.expect)
    if not expected or not isinstance(actual, str):
        return False
    text = _normalize_math_text(actual)
    if not text:
        return False
    parts = _split_top_level_equalities(text)
    if not parts or any(not p for p in parts):
        return False
    for left, right in zip(parts, parts[1:]):
        lv, rv = _eval_simple_number(left), _eval_simple_number(right)
        if (lv is not None and rv is not None
                and not math.isclose(lv, rv, rel_tol=1e-12, abs_tol=1e-12)):
            return False
    candidate = parts[-1]
    if candidate == expected:
        return True
    cv, ev = _eval_simple_number(candidate), _eval_simple_number(expected)
    return (cv is not None and ev is not None
            and math.isclose(cv, ev, rel_tol=1e-12, abs_tol=1e-12))


# 金额/数值答案：可带货币符号（$ £ € ¥ ₹）、西式或印度式分组数字，负号可在符号前或后，
# 也接受会计括号 ``($35)``（仅在内层没有显式负号时视为负号，``(-$35)`` 不累乘）。
_NUMERIC_AMOUNT_RE = re.compile(
    r"^(?P<sign1>-?)\s*(?P<sym>[$£€¥₹])?\s*(?P<sign2>-?)\s*"
    r"(?P<num>(?:(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})|\d+)"
    r"(?:\.\d+)?|\.\d+)\.?$"
)


def _strip_numeric_wrappers(text: str) -> str:
    s = text.strip()
    for _ in range(4):
        before = s
        if s.startswith("\\boxed{") and s.endswith("}"):
            s = s[len("\\boxed{"):-1].strip()
        elif s.startswith("\\(") and s.endswith("\\)"):
            s = s[2:-2].strip()
        elif s.startswith("\\[") and s.endswith("\\]"):
            s = s[2:-2].strip()
        elif len(s) > 1 and s.startswith("$") and s.endswith("$"):
            s = s[1:-1].strip()
        if s == before:
            break
    return s


def _parse_numeric_answer(value: Any) -> float | None:
    """把数值/金额答案解析成 float；解析不了的一律 None（fail-closed）。

    覆盖 ``$35``、``-$35``、``$-35``、``(-$35)``、``-£100``、``£-100``、``-$1,000``、
    ``€20``、``₹7,75,000``（印度式分组：末三位一组、往左每两位一组，
    ``1,80,077.92`` 与西式 ``1,000`` 同义）、Unicode 负号 ``−`` 与
    ``\\boxed{}``/``$...$`` 包裹；百分号、单位、多段文本或非有限值不猜测，
    直接返回 None。
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return v if math.isfinite(v) else None
    if not isinstance(value, str):
        return None
    s = _strip_numeric_wrappers(value.replace("\u2212", "-"))
    if not s or len(s) > 120:
        return None
    paren = False
    if s.startswith("(") or s.endswith(")"):
        if not (s.startswith("(") and s.endswith(")")):
            return None
        # 只有最外层一对括号包住整串时才按会计括号处理，内层不得再有括号
        depth = 0
        for i, ch in enumerate(s):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i != len(s) - 1:
                    return None
            if depth < 0:
                return None
        if depth != 0:
            return None
        paren = True
        s = s[1:-1].strip()
        if not s or "(" in s or ")" in s:
            return None
    m = _NUMERIC_AMOUNT_RE.match(s)
    if not m:
        return None
    explicit_negative = bool(m.group("sign1") or m.group("sign2"))
    sign = -1.0 if explicit_negative else 1.0
    if paren and not explicit_negative:
        sign = -1.0
    try:
        num = float(m.group("num").replace(",", ""))
    except ValueError:
        return None
    v = sign * num
    return v if math.isfinite(v) else None


def _cmp_numeric_answer(spec: CheckSpec, actual: Any) -> bool:
    """数值/金额答案比较：按数值相等判定，符号与千分位不参与字面比较。

    ``-$35`` 与 ``-35`` / ``-£100`` 相等，但绝不与正的 ``$35`` / ``35`` 相等；
    实测值或期望值解析失败（空串、纯文本、单位、百分号）直接判失败。
    """
    actual_v = _parse_numeric_answer(actual)
    expected_v = _parse_numeric_answer(spec.expect)
    if actual_v is None or expected_v is None:
        return False
    return math.isclose(actual_v, expected_v, rel_tol=1e-9, abs_tol=1e-12)


def _normalize_symbol_answer(value: Any) -> str | None:
    """纯符号答案的规范形式：折叠空白后保留符号原序列；为空或含字母数字时返回 None。

    对应 inspect_ai#7667：``] ]``、``) }``、``<=`` 这类答案全是标点，若先剥标点
    再比较就只剩空串，永远判错。这里把整串符号当成一个有序单位——顺序、个数、
    符号之间的空白位置都算数（``) }`` != ``} )``，``] ]`` != ``]]``）。
    """
    if not isinstance(value, str):
        return None
    stripped = " ".join(value.split())
    if not stripped or any(ch.isalnum() for ch in stripped):
        return None
    return stripped


def _cmp_symbol_answer(spec: CheckSpec, actual: Any) -> bool:
    """纯符号答案比较：空白规范化后整串相等才算对，顺序敏感、多重数（]] vs ]]]）敏感。

    空串/纯空白、含字母数字的答案或期望值、非字符串直接判失败，绝不把 ``] ]``
    与 ``blue`` 互判为对，也不做词袋式部分给分。
    """
    actual_s = _normalize_symbol_answer(actual)
    expected_s = _normalize_symbol_answer(spec.expect)
    if actual_s is None or expected_s is None:
        return False
    return actual_s == expected_s


# 断言类型 → 判定函数。加新类型只需注册一行，不用再改比较器的 if 链。
_COMPARATORS = {
    "equals": _cmp_equals,
    "contains": _cmp_contains,
    "not_contains": _cmp_not_contains,
    "truthy": _cmp_truthy,
    "is_null": _cmp_is_null,
    "exists": _cmp_exists,
    "len_gte": _cmp_len_gte,
    "lte": _cmp_lte,
    "gte": _cmp_gte,
    "regex": _cmp_regex,
    "sequence": _cmp_sequence,
    "math_answer": _cmp_math_answer,
    "numeric_answer": _cmp_numeric_answer,
    "symbol_answer": _cmp_symbol_answer,
}


def _compare(spec: CheckSpec, actual: Any) -> bool:
    fn = _COMPARATORS.get(spec.type)
    return bool(fn(spec, actual)) if fn else False


def _num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# 执行
# --------------------------------------------------------------------------
@dataclass
class RunMeta:
    run_id: str
    adapter_name: str
    suite_id: str
    suite_version: str
    started_at: str
    duration_s: float
    repeat: int
    total_calls: int
    engine: str = "alang-native"
    #: 套件内容指纹（sha256 of 规范化 suite JSON 的前 12 位）。
    #: 名字相同、内容不同是这类工具最容易踩的坑（本项目的 wheel/源码同号不同内容
    #: 就是这么翻的车）；有了指纹，两次结果的通过率能不能比，一眼可判。
    suite_fingerprint: str = ""
    #: 环境指纹：同一套件在不同 Python / 平台上跑出来的差异要能被解释。
    python: str = ""
    platform: str = ""
    alang_version: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class RunResult:
    meta: RunMeta
    metrics: dict[str, Any]
    cases: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        # 深拷贝：这份数据会被写进 result.json、也会被 diff 工具拿去改（如按基线
        # 覆写 passed）。返回内部引用的话，调用方一改就把内存里的结果对象改坏了。
        return {"meta": self.meta.to_dict(),
                "metrics": copy.deepcopy(self.metrics),
                "cases": copy.deepcopy(self.cases)}


def _pct(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 3)


def _wilson_interval(passed: int, n: int,
                     z: float = 1.959963984540054) -> dict[str, Any]:
    """二项比例（通过率）的 Wilson 区间 + 标准误。

    5 条用例过 4 条，点估计 80%，但真实能力区间大约是 38%–96%。只报 80% 会让
    「比上一版高 20 个点」这种结论建立在 1 条用例上。Inspect AI 给每个 scorer
    配 `stderr()` / `ci_wilson()`，promptfoo 的 pass-rate 阈值讨论也是同一个动机：
    区间比点估计更适合做门禁，尤其样本量小的时候。
    """
    if n <= 0:
        return {"level": 0.95, "method": "wilson", "low": 0.0, "high": 1.0,
                "stderr": 0.0, "n": 0, "passed": 0}
    p = passed / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    se = ((p * (1 - p) / (n - 1)) ** 0.5) if n > 1 else 0.0
    return {"level": 0.95, "method": "wilson",
            "low": round(max(0.0, center - half), 4),
            "high": round(min(1.0, center + half), 4),
            "stderr": round(se, 4), "n": n, "passed": passed}


def _suite_fingerprint(suite: Suite) -> str:
    """套件内容指纹：只认内容，不认文件名、路径、版本号。

    本项目已经吃过一次「同一个版本号、内容不同」的亏；套件这边同样成立——
    agent_baseline 这个名字在两个分支上可以是两份题。有了指纹，两次结果能不能
    直接比通过率，看一眼 meta 就知道。
    """
    try:
        blob = json.dumps(suite.to_dict(), ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]
    except Exception:  # noqa: BLE001 — 指纹算不出来不该阻断评测
        return ""


def _alang_version() -> str:
    try:
        from . import __version__
        return __version__
    except Exception:  # noqa: BLE001
        return ""


def run_suite(suite: Suite, agent: Any, *,
              out_dir: str | Path | None = None,
              case_ids: Iterable[str] | None = None,
              tags: Iterable[str] | None = None,
              limit: int | None = None,
              repeat: int = 1,
              quiet: bool = True,
              timeout_s: float = 180.0) -> RunResult:
    """跑一个套件：逐用例提问 → 判分 → 聚合指标 → 可选落盘。

    - agent: 任意 callable(question, turns=[...]) -> Answer|dict|str。
    - repeat>1 时每条用例重复跑，取「全部通过」才算通过（稳定性口径）。
    - timeout_s 仅记录在报告里（进程内调用不做硬超时，交由后端自身超时控制）。
    """
    if not callable(agent):
        raise TypeError("run_suite 需要可调用的 agent，收到 %r" % type(agent).__name__)
    selected = _select_cases(suite, case_ids, tags, limit)
    warnings = validate_suite(suite)
    name = getattr(agent, "name", None) or type(agent).__name__
    run_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    t0 = time.perf_counter()
    rows: list[dict[str, Any]] = []
    latencies: list[float] = []

    for case in selected:
        if case.expect_turns:
            merged = _run_turns(suite, case, agent, latencies)
            if not merged["passed"]:
                merged["failure"] = _failure_info(case.id, merged)
            rows.append(merged)
            if not quiet:
                print("[%-4s] %-6s %s（逐轮判 %d 轮）" % (
                    "PASS" if merged["passed"] else "FAIL", case.id,
                    case.input[:32], merged["turns_judged"]))
            continue
        specs = suite.checks_for(case)
        attempts: list[dict[str, Any]] = []
        for _ in range(max(1, repeat)):
            row = _run_once(case, specs, agent)
            attempts.append(row)
            if row["latency_ms"]:
                latencies.append(float(row["latency_ms"]))
        merged = _merge_attempts(case, attempts)
        merged["judged_turns"] = [len(case.turns)]
        merged["turns_judged"] = 1
        if not merged["passed"]:
            merged["failure"] = _failure_info(case.id, merged)
        rows.append(merged)
        if not quiet:
            print("[%-4s] %-6s %s" % ("PASS" if merged["passed"] else "FAIL",
                                      case.id, case.input[:36]))

    metrics = _aggregate(rows, latencies, timeout_s)
    metrics["suite_warnings"] = warnings
    metrics["expect_data"] = sorted(suite.expect_data)
    meta = _make_meta(suite, name, run_id, len(selected), repeat, t0)
    result = RunResult(meta=meta, metrics=metrics, cases=rows)
    ok, problems = suite.meets_thresholds(metrics)
    meas = metrics.get("measurement") or {}
    if meas.get("verdict") == "invalid":
        # 测量链路坏了就没有资格判「达标」：否则死端点 + 未设门槛 = 绿色通过。
        ok = False
        problems = list(problems) + ["测量无效（%s），本次通过率不可采信" % meas["reason"]]
    result.metrics["thresholds_ok"] = ok
    result.metrics["thresholds_failed"] = problems

    if out_dir is not None:
        _write_outputs(result, suite, out_dir)
    return result


def _make_meta(suite: Suite, name: str, run_id: str, n_selected: int,
               repeat: int, t0: float) -> RunMeta:
    """运行元信息：run_id 之外，还要能回答「这是哪份题的哪次、在什么环境跑的」。"""
    return RunMeta(run_id=run_id, adapter_name=name, suite_id=suite.id,
                   suite_version=suite.version,
                   started_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                   duration_s=round(time.perf_counter() - t0, 3),
                   repeat=max(1, repeat), total_calls=n_selected * max(1, repeat),
                   suite_fingerprint=_suite_fingerprint(suite),
                   python="%d.%d.%d" % sys.version_info[:3],
                   platform=platform.platform(terse=True),
                   alang_version=_alang_version())


def _write_outputs(result: RunResult, suite: Suite, out_dir: str | Path) -> None:
    """落盘四件套：result.json / report.md / junit.xml / report.html。

    后两者是附属产物，渲染失败只警告、不回滚——result.json 已经有了，
    不能因为一张报表把整轮评测判成失败。
    """
    run_dir = Path(out_dir) / result.meta.run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "result.json").write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "report.md").write_text(render_run_md(result, suite), encoding="utf-8")
    for fname, func_name, what in (
            ("junit.xml", "junit_xml", "JUnit XML"),
            ("report.html", "eval_html", "HTML 报告")):
        try:
            from . import report as _report
            text = getattr(_report, func_name)(result, suite)
            (run_dir / fname).write_text(text, encoding="utf-8")
        except Exception as exc:  # noqa: BLE001 — 报表是附属产物，不该拖垮评测
            print("  ⚠ %s生成失败（result.json / report.md 不受影响）：%s: %s"
                  % (what, type(exc).__name__, exc))


def _select_cases(suite: Suite, case_ids: Iterable[str] | None,
                  tags: Iterable[str] | None, limit: int | None) -> list[Case]:
    cases = list(suite.cases)
    if case_ids:
        wanted = {str(x) for x in case_ids}
        cases = [c for c in cases if c.id in wanted]
    if tags:
        wanted_tags = {str(x) for x in tags}
        cases = [c for c in cases if wanted_tags & set(c.tags)]
    if limit is not None:
        cases = cases[:max(0, int(limit))]
    return cases


#: 亚毫秒量级的时间差是噪声，不是造假：mock 的实测 0.083ms 与自报 0.014ms
#: 比值虽达 6 倍，绝对差只有 0.07ms，据此判「性能不可信」纯属误报。
#: 真正要抓的是「实测 400ms、自报 8ms」这种数量级偏差，因此同时要求绝对差。
LATENCY_DRIFT_MIN_MS = 1.0


def _latency_drift(measured: float, reported: Any) -> tuple[bool, bool]:
    """自报延迟与实测的偏差是否已达到「不可采信」的程度。"""
    try:
        rep = float(reported) if reported else 0.0
    except (TypeError, ValueError):
        return False, False
    if not rep:
        return False, False
    gap = measured - rep
    return (gap >= LATENCY_DRIFT_MIN_MS and rep < measured * 0.5,
            (-gap) >= LATENCY_DRIFT_MIN_MS and rep > measured * 1.5)


def _expects_error(specs: Sequence[CheckSpec]) -> bool:
    """用例是否明确要求看到错误（例如 no_error=False / decision=ERROR / error=...）。

    只有显式测试错误契约的用例才允许 ERROR 响应通过；普通正向/负向套件遇后端
    执行失败必须判失败，不能靠恰好只有 not_contains 就混过去。
    """
    for s in specs:
        if s.name == "no_error" and s.expect is False:
            return True
        if s.name == "decision" and s.expect == "ERROR":
            return True
        if s.name == "error" and s.expect not in (None, ""):
            return True
    return False


def _run_once(case: Case, specs: Sequence[CheckSpec], agent: Any, *,
              upto: int | None = None,
              expect: dict[str, Any] | None = None) -> dict[str, Any]:
    """跑一条用例一次，返回原始记录（不抛异常：后端错误记为 error）。

    三条硬规矩：
    - 一条判分规则都没有 → 判失败，绝不因为 `all([])` 而通过；
    - 延迟用框架实测墙钟覆盖后端自报值（自报另存，防伪造性能）；
    - 后端返回枚举外的 decision → 记为契约违规并判失败。
    """
    turns = case.turns[:upto] if upto else list(case.turns)
    question = turns[-1] if turns else case.input
    started = time.perf_counter()
    ans: Any = None
    call_error: str | None = None
    try:
        ans = agent(question, turns=turns)
    except Exception as exc:  # noqa: BLE001  后端异常要变成可判分的记录
        call_error = "%s: %s" % (type(exc).__name__, exc)
    measured = round((time.perf_counter() - started) * 1000, 3)
    view = _answer_view(ans) if ans is not None else {"text": "", "decision": "ERROR"}
    if call_error:
        view = dict(view)
        view["error"] = call_error
        view["decision"] = "ERROR"
    reported = view.get("latency_ms")
    view["latency_ms"] = measured          # 判分与指标只认实测
    if reported not in (None, "", 0, 0.0):
        view["latency_reported_ms"] = reported
    underreported, overreported = _latency_drift(measured, reported)

    ctx = {"resp": view,
           "expect": case.expect if expect is None else expect,
           "case": case}
    checks = [judge(s, ctx) for s in specs]
    if not specs:
        checks = [_no_check_row(case.id)]
    elif (bool(view.get("error")) or view.get("decision") == "ERROR") and not _expects_error(specs):
        checks.append({
            "name": "<execution_error>", "passed": False,
            "expected": "successful execution",
            "actual": view.get("error") or view.get("decision"),
            "skipped": False,
            "detail": "后端执行失败，不能当作正常回答通过：%s"
                      % (view.get("error") or "decision=ERROR"),
        })
    decision = view.get("decision")
    if decision not in DECISIONS:
        checks.append({
            "name": "<decision_enum>", "passed": False,
            "expected": "/".join(sorted(DECISIONS)), "actual": decision,
            "skipped": False,
            "detail": "后端返回枚举外的 decision，属于契约违规：不能计为通过",
        })
    passed = bool(checks) and all(
        c["passed"] for c in checks if _required(specs, c["name"]))
    return {"id": case.id, "input": case.input, "passed": passed, "checks": checks,
            "latency_ms": measured,
            "latency_reported_ms": view.get("latency_reported_ms"),
            "latency_underreported": underreported,
            "latency_overreported": overreported,
            "decision": decision, "text": view.get("text", ""),
            "error": view.get("error"),
            "judged_turn": len(turns), "turns": len(case.turns)}


def _no_check_row(case_id: str) -> dict[str, Any]:
    """空判分的占位规则：显式失败，并在报告里写明原因。"""
    return {"name": "<no_checks>", "passed": False,
            "expected": "至少一条判分规则", "actual": "0 条", "skipped": False,
            "detail": "用例 %s 没有任何可执行的判分规则：不接受默认通过" % case_id}


def _required(specs: Sequence[CheckSpec], name: str) -> bool:
    for s in specs:
        if s.name == name:
            return s.required
    return True


def _json_safe(value: Any) -> Any:
    """把断言里的期望/实际值转成可稳定序列化的形式（用于失败指纹）。"""
    try:
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
        return value
    except Exception:  # noqa: BLE001 — 自定义对象/NaN 等退回 repr，不能拖垮评测
        return repr(value)


def _failure_info(case_id: str, row: dict[str, Any]) -> dict[str, Any] | None:
    """把一条失败用例压缩成可检索、可比较的失败记录。

    为什么要结构化：
    - 真实上游套件经常出现「修好一个边界，另一个边界仍以同样断言失败」；只留
      pass/fail 无法看出补丁是否真的覆盖了目标失败，也无法把失败样本沉淀给下一轮。
    - `signature` 由（用例 id + 失败断言名 + 期望值）生成，不包含实际输出；
      同一失败模式即使实际输出略有变化也保持稳定，便于跨运行对比。
    - `pattern` 只看失败断言名，便于同一套件/跨套件聚类（如多个用例都卡在
      `answer_assert` 或 `T2.answer_assert`）。
    """
    if row.get("passed"):
        return None
    failed = []
    for c in row.get("checks") or []:
        if c.get("passed"):
            continue
        failed.append({
            "name": str(c.get("name") or "?"),
            "expected": _json_safe(c.get("expected")),
            "actual": _json_safe(c.get("actual")),
            "detail": c.get("detail") or "",
            "skipped": bool(c.get("skipped")),
        })
    names = sorted({x["name"] for x in failed})
    if not names and row.get("error"):
        names = ["<backend_error>"]
    kind = "check_failed"
    if "<no_checks>" in names:
        kind = "no_checks"
    elif "<decision_enum>" in names:
        kind = "contract_violation"
    elif row.get("error"):
        kind = "backend_error"
    canonical = {
        "case_id": case_id,
        "kind": kind,
        "has_error": bool(row.get("error")),
        "checks": [{"name": x["name"], "expected": x["expected"]} for x in failed],
    }
    sig = hashlib.sha256(json.dumps(
        canonical, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]
    brief = []
    for x in failed[:4]:
        brief.append("%s 期望=%r 实际=%r" % (x["name"], x["expected"], x["actual"]))
    if not brief and row.get("error"):
        brief.append("后端错误：%s" % row["error"])
    return {
        "signature": sig,
        "kind": kind,
        "pattern": "+".join(names) if names else kind,
        "failed_checks": failed,
        "summary": "；".join(brief)[:400],
    }


def _run_turns(suite: Suite, case: Case, agent: Any,
               latencies: list[float]) -> dict[str, Any]:
    """多轮用例：按轮逐一提问、逐轮判分；任一轮失败即整条失败。

    第 i 轮只把 turns[:i+1] 交给后端，判分用 expect_turns[i]。这样「第 2 轮把
    招商银行答成工商银行」会被定位到 T2，而不是被末轮的正确回答盖住。
    """
    per: list[dict[str, Any]] = []
    for i in range(len(case.turns)):
        expect = case.expect_turns[i]
        specs = (list(suite.checks) if suite.checks
                 else suite.checks_for_expect(expect, "%s 第 %d 轮" % (case.id, i + 1)))
        row = _run_once(case, specs, agent, upto=i + 1, expect=expect)
        per.append(row)
        latencies.append(float(row["latency_ms"]))
    checks: list[dict[str, Any]] = []
    for i, row in enumerate(per, 1):
        for c in row["checks"]:
            cc = dict(c)
            cc["name"] = "T%d.%s" % (i, c["name"])
            checks.append(cc)
    lats = [float(r["latency_ms"]) for r in per] or [0.0]
    return {
        "id": case.id, "input": case.input, "passed": all(r["passed"] for r in per),
        "checks": checks,
        "latency_ms": round(sum(lats) / len(lats), 3),
        "latency_reported_ms": per[-1].get("latency_reported_ms"),
        "latency_underreported": any(r.get("latency_underreported") for r in per),
        "latency_overreported": any(r.get("latency_overreported") for r in per),
        "decision": per[-1]["decision"], "text": per[-1]["text"],
        "error": next((r["error"] for r in per if r["error"]), None),
        "tags": case.tags, "weight": case.weight, "attempts": 1,
        "turns_judged": len(per), "judged_turns": list(range(1, len(per) + 1)),
        "turn_pass": [bool(r["passed"]) for r in per],
        "turns": len(case.turns), "multi_turn": True,
    }


def _merge_attempts(case: Case, attempts: list[dict[str, Any]]) -> dict[str, Any]:
    """多次重复跑：全部通过才算通过；checks 取最差一次，便于定位不稳定用例。"""
    if len(attempts) == 1:
        row = dict(attempts[0])
        row["tags"] = case.tags
        row["weight"] = case.weight
        row["attempts"] = 1
        return row
    worst = next((a for a in attempts if not a["passed"]), attempts[0])
    lats = [float(a["latency_ms"]) for a in attempts if a.get("latency_ms")]
    return {
        "id": case.id, "input": case.input, "passed": all(a["passed"] for a in attempts),
        "checks": worst["checks"], "latency_ms": round(sum(lats) / len(lats), 3) if lats else 0.0,
        "latency_reported_ms": worst.get("latency_reported_ms"),
        "latency_underreported": any(a.get("latency_underreported") for a in attempts),
        "latency_overreported": any(a.get("latency_overreported") for a in attempts),
        "decision": worst["decision"], "text": worst["text"], "error": worst["error"],
        "tags": case.tags, "weight": case.weight, "attempts": len(attempts),
        "turns": len(case.turns),
        "flaky": len({bool(a["passed"]) for a in attempts}) > 1,
    }


def _aggregate(rows: Sequence[dict[str, Any]], latencies: Sequence[float],
               timeout_s: float) -> dict[str, Any]:
    total = len(rows)
    passed = sum(1 for r in rows if r["passed"])
    errors = sum(1 for r in rows if r.get("error"))
    lat = list(latencies or [0.0])
    by_tag: dict[str, dict[str, Any]] = {}
    for r in rows:
        for tag in r.get("tags") or []:
            slot = by_tag.setdefault(tag, {"n": 0, "passed": 0})
            slot["n"] += 1
            slot["passed"] += 1 if r["passed"] else 0
    for slot in by_tag.values():
        slot["pass_rate"] = round(slot["passed"] / slot["n"], 4) if slot["n"] else 0.0

    # 执行完整性：这三项任何一项非零，都必须出现在报告顶部。
    judged = sum(len(r.get("checks") or []) for r in rows)
    no_checks = sum(1 for r in rows
                    if any(c.get("name") == "<no_checks>" for c in r.get("checks") or []))
    contract = sum(1 for r in rows
                   if any(c.get("name") == "<decision_enum>" for c in r.get("checks") or []))
    reported = [float(r["latency_reported_ms"]) for r in rows
                if r.get("latency_reported_ms") is not None]
    multi = [r for r in rows if r.get("multi_turn")]
    late_only = sum(1 for r in rows
                    if not r.get("multi_turn") and (r.get("turns") or 1) > 1)

    out = {
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "pass_rate_ci": _wilson_interval(passed, total),
        "n_cases": total, "passed": passed, "failed": total - passed,
        "error_rate": round(errors / total, 4) if total else 0.0,
        "flaky": sum(1 for r in rows if r.get("flaky")),
        "latency": {"mean_ms": round(sum(lat) / len(lat), 3),
                    "p50_ms": _pct(lat, 50), "p95_ms": _pct(lat, 95),
                    "max_ms": round(max(lat), 3)},
        "latency_source": "wall_clock",
        "checks_judged": judged,
        "cases_without_checks": no_checks,
        "contract_violations": contract,
        "multi_turn": {"cases_verified": len(multi),
                       "cases_last_turn_only": late_only},
        "by_tag": by_tag,
        "timeout_s": timeout_s,
    }
    # 失败样本聚类：把「哪些用例因为同一种失败断言模式挂掉」放进 metrics，
    # 让 report / 外部数据管线不用重读 cases 也能发现集中失败点。
    pattern_slots: dict[str, dict[str, Any]] = {}
    for r in rows:
        f = r.get("failure")
        if not f:
            continue
        slot = pattern_slots.setdefault(f.get("pattern") or f.get("kind") or "unknown", {
            "pattern": f.get("pattern") or f.get("kind") or "unknown",
            "kind": f.get("kind") or "check_failed",
            "failed_checks": sorted({c.get("name") for c in f.get("failed_checks") or []}),
            "case_ids": [], "count": 0,
        })
        slot["case_ids"].append(r.get("id"))
        slot["count"] += 1
    out["failure_patterns"] = sorted(
        pattern_slots.values(), key=lambda x: (-x["count"], x["pattern"]))
    if reported:
        out["latency_reported"] = {
            "n": len(reported), "mean_ms": round(sum(reported) / len(reported), 3),
            "max_ms": round(max(reported), 3),
            "underreported": sum(1 for r in rows if r.get("latency_underreported")),
            "overreported": sum(1 for r in rows if r.get("latency_overreported")),
        }
    out["measurement"] = _measurement(rows, total, errors)
    return out


#: 这些错误说明「没量成」，而不是「被测对象答错了」——连不上、请求不合法、
#: 后端内部异常都属此类。混为一谈时，死端点会表现成 0 分模型，CI 还会判通过。
INFRA_ERROR_MARKS = ("URLError", "ConnectionError", "ConnectionRefused", "TimeoutError",
                     "socket.timeout", "bad_request", "missing_field",
                     "backend_error", "RemoteDisconnected", "HTTPError")

#: 无有效样本的下限：低于这个比例才谈得上「测到了东西」。
INVALID_ERROR_RATE = 0.95
DEGRADED_ERROR_RATE = 0.2


def _is_infra_error(err: str | None) -> bool:
    """判断一条错误是否属于「测量链路坏了」而非「被测对象答错」。"""
    if not err:
        return False
    return any(mark in err for mark in INFRA_ERROR_MARKS)


def _measurement(rows: Sequence[dict[str, Any]], total: int, errors: int) -> dict[str, Any]:
    """测量有效性判定：把「测不出来」和「考了 0 分」分开。

    死端点、协议错、全量超时时，pass_rate 必然是 0，但它证明不了被测对象差。
    这类结果必须标成 invalid，让调用方按「基础设施故障」处理，而不是写进模型榜。
    """
    infra = sum(1 for r in rows if _is_infra_error(r.get("error")))
    err_rate = (errors / total) if total else 0.0
    infra_rate = (infra / total) if total else 0.0
    if not total:
        verdict, reason = "invalid", "没有执行任何用例"
    elif infra_rate >= INVALID_ERROR_RATE:
        verdict = "invalid"
        reason = "全部请求在测量链路层失败（连不上/请求不合法），pass_rate 不反映被测对象能力"
    elif err_rate >= DEGRADED_ERROR_RATE:
        verdict = "degraded"
        reason = "错误率过高，通过率已被基础设施故障稀释，需先排除环境问题"
    else:
        verdict, reason = "ok", ""
    return {"verdict": verdict, "valid": verdict == "ok",
            "reason": reason, "infra_errors": infra,
            "infra_error_rate": round(infra_rate, 4),
            "error_rate": round(err_rate, 4),
            "exit_code": {"ok": 0, "degraded": 2, "invalid": 3}[verdict]}


# --------------------------------------------------------------------------
# 报告
# --------------------------------------------------------------------------
def render_run_md(result: RunResult, suite: Suite) -> str:
    """把评测结果渲染成 markdown：结论 → 指标 → 完整性 → 失败用例 → 全部用例。"""
    out = (_head_lines(result, suite) + _integrity_lines(result.metrics)
           + _tag_lines(result.metrics) + _failure_pattern_lines(result.metrics)
           + _failed_lines(result.cases) + _all_lines(result.cases))
    return "\n".join(out) + "\n"


def _head_lines(result: RunResult, suite: Suite) -> list[str]:
    m = result.metrics
    lat = m.get("latency") or {}
    meas = m.get("measurement") or {}
    if meas.get("verdict") == "invalid":
        verdict = "测量无效（通过率不可采信）"
    elif meas.get("verdict") == "degraded":
        verdict = "测量降级（错误率偏高，通过率被稀释）"
    else:
        verdict = "达标" if m.get("thresholds_ok") else (
            "未达标" if m.get("thresholds_failed") else "未设门槛")
    out = [
        "# 套件评测报告：%s v%s" % (suite.id, suite.version),
        "",
        "- **被测对象**：%s" % result.meta.adapter_name,
        "- **引擎**：%s　**run_id**：%s" % (result.meta.engine, result.meta.run_id),
        "- **用例**：%d（重复 %d 次，共 %d 次调用）" % (
            m.get("n_cases", 0), result.meta.repeat, result.meta.total_calls),
        "- **通过率**：%.1f%%（%d/%d）　**错误率**：%.1f%%" % (
            m.get("pass_rate", 0) * 100, m.get("passed", 0),
            m.get("n_cases", 0), m.get("error_rate", 0) * 100),
    ]
    ci = m.get("pass_rate_ci") or {}
    if ci.get("n"):
        out.append("- **通过率 95%% 区间**：%.1f%% – %.1f%%（Wilson，n=%d；点估计不单独作结论）"
                   % (ci["low"] * 100, ci["high"] * 100, ci["n"]))
    if result.meta.suite_fingerprint:
        out.append("- **套件指纹**：`%s`（内容不同则指纹不同，指纹不同不建议直接比通过率）"
                   % result.meta.suite_fingerprint)
    out += [
        "- **延迟**：均值 %.1fms / P50 %.1fms / P95 %.1fms / 最大 %.1fms" % (
            lat.get("mean_ms", 0), lat.get("p50_ms", 0),
            lat.get("p95_ms", 0), lat.get("max_ms", 0)),
        "- **门禁**：%s" % verdict,
        "- **延迟来源**：框架实测墙钟（后端自报值不参与判分）",
    ]
    out += ["  - " + x for x in m.get("thresholds_failed") or []]
    if m.get("flaky"):
        out.append("- **不稳定用例**：%d 条（多次重复结果不一致）" % m["flaky"])
    rep = m.get("latency_reported")
    if rep:
        tail = ("　**%d 条显著低于实测，不予采信**" % rep["underreported"]
                if rep.get("underreported") else "")
        out.append("- **后端自报延迟**：均值 %.1fms / 最大 %.1fms%s"
                   % (rep.get("mean_ms", 0), rep.get("max_ms", 0), tail))
        if rep.get("overreported"):
            out.append("- **延迟数据异常**：%d 条自报远高于实测（回放/缓存场景常见），"
                       "本次延迟不得用于性能结论" % rep["overreported"])
    return out


def _integrity_lines(m: dict[str, Any]) -> list[str]:
    """执行完整性：任何一项非零，都必须写在报告里，不能只藏在 JSON。"""
    mt = m.get("multi_turn") or {}
    problems: list[str] = []
    if m.get("cases_without_checks"):
        problems.append("%d 条用例没有任何判分规则（已判失败，不再默认通过）"
                        % m["cases_without_checks"])
    if m.get("contract_violations"):
        problems.append("%d 条用例的后端返回值违反 Answer 契约（decision 不在枚举内）"
                        % m["contract_violations"])
    if mt.get("cases_last_turn_only"):
        problems.append("%d 条多轮用例只判了末轮：没有写 expect_turns，"
                        "「第 2 轮答错却被末轮正确盖住」这种情况测不出来"
                        % mt["cases_last_turn_only"])
    problems += ["套件自检：" + w for w in m.get("suite_warnings") or []]
    out = (["", "## 执行完整性告警", ""] + ["- " + p for p in problems]) if problems else []
    if mt.get("cases_verified"):
        out.append("- **多轮判定**：%d 条用例逐轮判分（任一轮失败即整条失败）"
                   % mt["cases_verified"])
    return out


def _tag_lines(m: dict[str, Any]) -> list[str]:
    if not m.get("by_tag"):
        return []
    out = ["", "## 分组通过率", "", "| 标签 | 用例 | 通过率 |", "|---|---|---|"]
    for tag, s in sorted(m["by_tag"].items()):
        out.append("| %s | %d | %.1f%% |" % (tag, s["n"], s["pass_rate"] * 100))
    return out


def _failure_pattern_lines(m: dict[str, Any]) -> list[str]:
    patterns = m.get("failure_patterns") or []
    if not patterns:
        return []
    out = ["", "## 失败模式聚类", "", "| 模式 | 类型 | 涉及用例数 | 用例 |", "|---|---|---:|---|"]
    for p in patterns:
        cases = ", ".join(str(x) for x in p.get("case_ids") or []) or "-"
        out.append("| %s | %s | %d | %s |" % (
            p.get("pattern") or "-", p.get("kind") or "-", p.get("count") or 0, cases))
    return out


def _failed_lines(cases: list[dict[str, Any]]) -> list[str]:
    failed = [r for r in cases if not r["passed"]]
    if not failed:
        return []
    out = ["", "## 失败用例", "", "| 用例 | 输入 | 失败签名 | 失败断言 |", "|---|---|---|---|"]
    for r in failed:
        bad = "; ".join("%s 期望=%r 实际=%r" % (
            c["name"], c["expected"], c["actual"])
            for c in r["checks"] if not c["passed"])
        sig = (r.get("failure") or {}).get("signature") or "-"
        out.append("| %s | %s | `%s` | %s |" % (r["id"], _short(r), sig, bad or "-"))
    return out


def _all_lines(cases: list[dict[str, Any]]) -> list[str]:
    out = ["", "## 全部用例", "", "| 用例 | 结果 | 延迟(ms) | 决策 | 备注 |",
           "|---|---|---|---|---|"]
    for r in cases:
        out.append("| %s | %s | %.1f | %s | %s |" % (
            r["id"], "PASS" if r["passed"] else "FAIL", float(r["latency_ms"]),
            r.get("decision") or "-", _row_note(r) or "-"))
    return out


def _row_note(row: dict[str, Any]) -> str:
    """每行的告警备注：错误、不稳定、空判、契约违规、延迟自报异常、轮次。"""
    bits: list[str] = []
    if row.get("error"):
        bits.append(str(row["error"]))
    if row.get("flaky"):
        bits.append("不稳定")
    names = {c.get("name") for c in row.get("checks") or []}
    if "<no_checks>" in names:
        bits.append("空判（已判失败）")
    if "<decision_enum>" in names:
        bits.append("decision 契约违规")
    if row.get("latency_underreported"):
        bits.append("自报延迟 %.1fms 低于实测，不采信"
                    % float(row.get("latency_reported_ms") or 0))
    if row.get("latency_overreported"):
        bits.append("自报延迟远高于实测（回放/缓存），延迟仅供参考")
    if row.get("multi_turn"):
        bits.append("逐轮判 %d 轮%s" % (
            row.get("turns_judged") or 0,
            "" if row.get("passed") else "（失败轮：%s）" % [
                i + 1 for i, ok in enumerate(row.get("turn_pass") or []) if not ok]))
    elif (row.get("turns") or 1) > 1:
        bits.append("多轮用例只判末轮")
    return "；".join(bits)


def _short(row: dict[str, Any]) -> str:
    text = str(row.get("text") or "")
    return text[:36].replace("|", "\\|") if text else "-"
