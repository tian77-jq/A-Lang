"""套件内联 DSL —— `with suite(...)` 声明式写题。

让评测用例像普通 Python 一样就地声明，降低书写成本。语法是 Python，语义是「用例 + 断言」：

    from alang import suite

    with suite("cement_qa", version="1.0", description="工业销售问答") as s:
        s.case("3 月销售额是多少？", decision="ANSWER", tags=["sales"])
        s.case("你是谁", decision="CLARIFY").tag("meta").weight(1.0)
        s.case("帮我订酒店", contains="酒店")            # 期望文本包含「酒店」

    s.questions()     # -> ["3 月销售额是多少？", ...]     喂 press 用
    s.run(agent)      # 轻量直跑：逐题调用 agent + Answer.verify 断言，出报告（纯标准库）
    s.to_suite()      # 转 core.suite.Suite，交给 eval_suite 走正式评测引擎（惰性接入 core）
    s.save("suites/x/suite.json")   # 落成 suite.json，评测中心可加载

断言名对齐 Answer.verify：decision / intent / blocked / text / contains / not_contains /
no_error / has_citation / citations_gte / latency_lt。也可用 check(...) 声明 core 判分规则。

语言本体纯标准库；只有 to_suite() 才惰性导入评测中心的 core.suite。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .agent import Agent


def _evalcenter_root() -> Path:
    """定位评测中心根目录：ALANG_EVALCENTER 优先，否则 alang/ 上层（旧内嵌布局）。"""
    env = os.environ.get("ALANG_EVALCENTER")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[1]

# Answer 断言名 → (判分类型, 归一化字段路径)。与 alang.suite 共用同一张表，
# 保证「内联直跑」与「套件评测」判的是同一件事。
from .agent import ASSERT_NAMES  # noqa: E402
from .suite import ANSWER_CHECKS as _ANSWER_TO_CHECK  # noqa: E402
from .suite import SuiteConfigError, _unknown_assert_msg  # noqa: E402


def _core_available() -> bool:
    """外置评测中心（core 包）是否可用；不可用时套件走语言自带引擎。"""
    root = _evalcenter_root()
    return (root / "core" / "suite.py").is_file()


def _import_core_suite():
    """惰性导入 core.suite；失败返回 None（由调用方回退原生实现）。"""
    import sys
    root = _evalcenter_root()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        from core import suite as core_suite  # noqa: WPS433
    except ImportError:
        return None
    return core_suite

@dataclass
class InlineCase:
    """内联声明的一条用例。"""
    id: str
    input: str
    expect: dict[str, Any] = field(default_factory=dict)
    turns: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    weight: float = 1.0
    meta: dict[str, Any] = field(default_factory=dict)
    checks: list[dict[str, Any]] = field(default_factory=list)   # 显式 core 判分规则
    expect_turns: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.turns and self.input:
            self.turns = [self.input]


@dataclass
class InlineReport:
    """suite.run(agent) 的轻量报告。"""
    suite_id: str
    agent: str
    total: int = 0
    passed: int = 0
    results: list[dict[str, Any]] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        return round(self.passed / self.total, 4) if self.total else 0.0

    def report(self) -> str:
        L = [
            "## 套件 %s · agent=%s" % (self.suite_id, self.agent),
            "通过 %d/%d（%.1f%%）" % (self.passed, self.total, self.pass_rate * 100),
            "",
            "| 用例 | 输入 | 结果 | 失败断言 |",
            "|---|---|---|---|",
        ]
        for r in self.results:
            fails = "; ".join("%s 期望=%r 实际=%r" % (c["name"], c["expected"], c["actual"])
                              for c in r["checks"] if not c["passed"])
            L.append("| %s | %s | %s | %s |" % (
                r["id"], str(r["input"])[:40],
                "PASS" if r["passed"] else "FAIL", fails or "-"))
        return "\n".join(L)


class CaseBuilder:
    """单条用例的链式构造器，由 SuiteBuilder.case() 返回。"""

    def __init__(self, c: InlineCase):
        self._c = c

    def expect(self, **kw: Any) -> "CaseBuilder":
        self._c.expect.update(kw)
        return self

    def tag(self, *tags: str) -> "CaseBuilder":
        self._c.tags.extend(tags)
        return self

    def weight(self, w: float) -> "CaseBuilder":
        self._c.weight = float(w)
        return self

    def meta(self, **kw: Any) -> "CaseBuilder":
        self._c.meta.update(kw)
        return self

    def check(self, type: str, *, path: str | None = None,
              expect: Any = None, name: str | None = None,
              value: Any = None, pattern: str | None = None,
              required: bool = True, skip_if_missing: bool = False,
              detail: str = "") -> "CaseBuilder":
        """声明一条 core 判分规则（高级用法，转 core.suite.Suite 时生效）。"""
        self._c.checks.append({
            "name": name or type, "type": type, "path": path, "expect": expect,
            "value": value, "pattern": pattern, "detail": detail,
            "required": required, "skip_if_missing": skip_if_missing,
        })
        return self

    def done(self) -> InlineCase:
        return self._c


class SuiteBuilder:
    """套件上下文管理器：收集内联用例，产出可跑 / 可转 / 可落盘的套件。"""

    def __init__(self, id: str, *, version: str = "1.0", kind: str = "generic",
                 description: str = ""):
        self.id = id
        self.version = version
        self.kind = kind
        self.description = description
        self._cases: list[InlineCase] = []
        self.checks: list[dict[str, Any]] = []   # 套件级显式判分规则（反向生成时承载 core scoring.checks）
        self._from_json = False                  # 反向生成标记：to_suite() 跳过 case.expect 的 Answer 断言翻译
        # 套件级判分配置（native_verdict / thresholds / primary_metric），反向生成时承载
        self.native_verdict = False
        self.primary_metric = "pass_rate"
        self.thresholds: dict[str, float] = {}

    # ---- 声明用例 ----
    def _next_auto_id(self) -> str:
        """返回下一个未被占用的自动用例 id（跳过显式占用的 Cxxx）。"""
        used = {c.id for c in self._cases}
        n = len(self._cases) + 1
        while ("C%03d" % n) in used:
            n += 1
        return "C%03d" % n

    def case(self, question: str, *, id: str | None = None,
             turns: list[str] | None = None,
             expect: dict[str, Any] | None = None,
             expect_turns: list[dict[str, Any]] | None = None,
             tags: Iterable[str] = (),
             weight: float = 1.0,
             meta: dict[str, Any] | None = None,
             **expects: Any) -> CaseBuilder:
        """声明一条用例。`**expects` 直接并入断言，如 decision="ANSWER"、contains="酒店"。"""
        merged = dict(expect or {})
        merged.update(expects)
        if id:
            cid = id
            if any(c.id == cid for c in self._cases):
                raise SuiteConfigError(
                    "用例 id 重复：%r 已存在于套件 %r；每条用例 id 必须唯一，"
                    "否则报告、回归 diff 与按 id 合并结果会错位。"
                    % (cid, self.id)
                )
        else:
            cid = self._next_auto_id()
        c = InlineCase(id=cid, input=question, expect=merged,
                       turns=list(turns) if turns else [question],
                       tags=list(tags), weight=float(weight), meta=dict(meta or {}),
                       expect_turns=[dict(x) for x in (expect_turns or [])])
        self._cases.append(c)
        return CaseBuilder(c)

    # ---- 上下文管理 ----
    def __enter__(self) -> "SuiteBuilder":
        return self

    def __exit__(self, *exc: Any) -> None:
        pass

    def __len__(self) -> int:
        return len(self._cases)

    def __iter__(self):
        return iter(self._cases)

    # ---- 套件级显式判分规则 -------
    def check(self, type: str, *, path: str | None = None,
              expect: Any = None, name: str | None = None,
              value: Any = None, pattern: str | None = None,
              required: bool = True, skip_if_missing: bool = False,
              detail: str = "") -> "SuiteBuilder":
        """声明一条套件级 core 判分规则（对所有用例生效）。"""
        self.checks.append({
            "name": name or type, "type": type, "path": path, "expect": expect,
            "value": value, "pattern": pattern, "detail": detail,
            "required": required, "skip_if_missing": skip_if_missing,
        })
        return self

    # ---- 轻量直跑（纯标准库）----
    def questions(self) -> list[str]:
        return [c.input for c in self._cases]

    def run(self, agent: Agent, *, quiet: bool = True) -> InlineReport:
        """逐题调用 agent + Answer.verify 断言，返回轻量报告。不依赖评测中心。

        只判 expect 里的 Answer 断言名（decision/contains/…）；非断言的 expect 字段
        （如 budget_tier 这类 case.expect 原始值）必须显式写进 `meta["data"]`，
        否则按「断言名拼错」报错——不静默忽略。

        与套件评测同样的底线：一条断言都没有的用例判失败，不默认通过。
        """
        rep = InlineReport(suite_id=self.id,
                           agent=getattr(agent, "name", None)
                           or getattr(agent, "__name__", type(agent).__name__))
        for c in self._cases:
            data = set(c.meta.get("data") or ())
            unknown = [k for k in c.expect if k not in ASSERT_NAMES and k not in data]
            if unknown:
                raise SuiteConfigError(_unknown_assert_msg(c.id, unknown[0]))
            asserts = {k: v for k, v in c.expect.items() if k in ASSERT_NAMES}
            ans = agent(c.input, turns=c.turns)
            if asserts:
                v = ans.verify(**asserts)
                checks, passed = v["checks"], v["passed"]
            else:
                checks = [{"name": "<no_checks>", "passed": False,
                           "expected": "至少一条断言", "actual": "0 条",
                           "detail": "用例没有任何断言：不接受默认通过"}]
                passed = False
            rep.total += 1
            rep.passed += 1 if passed else 0
            rep.results.append({
                "id": c.id, "input": c.input, "passed": passed,
                "checks": checks,
                "decision": ans.decision, "error": ans.error,
            })
            if not quiet:
                print("[%-5s] %-8s %s" % ("PASS" if passed else "FAIL",
                                          c.id, c.input[:40]))
        return rep

    # ---- 转套件对象（优先 core.suite，缺失则用语言自带引擎）----
    def to_suite(self) -> Any:
        """把内联用例转成套件对象，可直接交给 eval_suite / run_suite 执行。

        - 装了外置评测中心（core 包）：返回 core.suite.Suite，行为与历史一致；
        - 没装：返回 alang.suite.Suite（纯标准库，同等判分语义），
          于是 `pip install alang-dsl` 的用户也能 to_suite() 而不会 ImportError。
        """
        core_suite = _import_core_suite()
        if core_suite is None:
            return self._to_native_suite()

        from core.contracts import Case
        from core.suite import CheckSpec, Suite

        if any(c.expect_turns for c in self._cases):
            raise SuiteConfigError(
                "expect_turns（逐轮判分）目前只由原生引擎支持；"
                "请去掉 ALANG_EVALCENTER 使用原生引擎。")

        cases: list[Any] = []
        all_checks: list[Any] = []
        seen_checks: set[str] = set()

        def _ensure(name: str, type: str, path: str, expect: Any, required: bool = True):
            key = (name, type, path)
            if key in seen_checks:
                return
            seen_checks.add(key)
            all_checks.append(CheckSpec(
                name=name, type=type, path=path, expect=expect, required=required))

        for c in self._cases:
            cases.append(Case(
                id=c.id, input=c.input, turns=c.turns,
                expect=c.expect, tags=c.tags, weight=c.weight, meta=c.meta))
            # 由 Answer 断言翻译成 core 判分规则。
            # 反向生成对象跳过：其 case.expect 是原始期望数据（decision/blocked/…），
            # 判分由套件级 check（引用语义 expect.xxx）完整承载，重复翻译会破坏判分等价。
            if not self._from_json:
                for name, expected in c.expect.items():
                    if name in _ANSWER_TO_CHECK:
                        ctype, path = _ANSWER_TO_CHECK[name]
                        _ensure(name, ctype, path, expected)
                    elif name in ASSERT_NAMES:
                        # core 引擎没有对应条件类型。旧实现会把它悄悄丢掉，
                        # 于是「声明了强断言、实际没判」——这里改为显式报错。
                        raise SuiteConfigError(
                            "断言 %r 只能由原生引擎判定（core 引擎无对应条件类型）。"
                            "请去掉 ALANG_EVALCENTER 用原生引擎，或改写成 scoring.checks。"
                            % name)
                    else:
                        raise SuiteConfigError(_unknown_assert_msg(c.id, name))
            # 用例级显式 check 直接透传
            for ch in c.checks:
                all_checks.append(CheckSpec(
                    name=str(ch["name"]), type=str(ch["type"]), path=ch["path"],
                    expect=ch["expect"], value=ch["value"], pattern=ch["pattern"],
                    detail=str(ch["detail"]), required=bool(ch["required"]),
                    skip_if_missing=bool(ch["skip_if_missing"])))
        # 套件级显式判分规则
        for ch in self.checks:
            all_checks.append(CheckSpec(
                name=str(ch["name"]), type=str(ch["type"]), path=ch["path"],
                expect=ch["expect"], value=ch["value"], pattern=ch["pattern"],
                detail=str(ch["detail"]), required=bool(ch["required"]),
                skip_if_missing=bool(ch["skip_if_missing"])))

        return Suite(
            id=self.id, version=self.version, kind=self.kind,
            description=self.description, cases=cases, checks=all_checks,
            primary_metric=self.primary_metric,
            thresholds=dict(self.thresholds),
            native_verdict=self.native_verdict,
        )

    def _to_native_suite(self) -> Any:
        """原生套件：显式 check 作套件级规则，expect 由引擎按用例逐条翻译。

        与 core 路径的差别（刻意为之）：core 把由 expect 翻译出的规则去重后提到
        套件级，导致「没声明该断言的用例」也被判；原生路径按用例绑定，语义更准。
        """
        from .suite import Case, CheckSpec, Suite

        cases = [Case(id=c.id, input=c.input, turns=list(c.turns),
                      expect=dict(c.expect), tags=list(c.tags),
                      weight=float(c.weight), meta=dict(c.meta),
                      expect_turns=[dict(x) for x in c.expect_turns])
                 for c in self._cases]

        checks: list[Any] = []
        if self._from_json:
            # 反向生成：判分由 scoring.checks 完整承载（expect 只作数据留存）
            source = list(self.checks)
        else:
            # 内联声明：只用用户显式写的 check，expect 交给引擎逐用例翻译
            source = [ch for c in self._cases for ch in c.checks] + list(self.checks)
        for ch in source:
            checks.append(CheckSpec(
                name=str(ch["name"]), type=str(ch["type"]), path=ch["path"],
                expect=ch["expect"], value=ch["value"], pattern=ch["pattern"],
                detail=str(ch["detail"]), required=bool(ch["required"]),
                skip_if_missing=bool(ch["skip_if_missing"])))

        return Suite(id=self.id, version=self.version, kind=self.kind,
                     description=self.description, cases=cases, checks=checks,
                     primary_metric=self.primary_metric,
                     thresholds=dict(self.thresholds),
                     native_verdict=self.native_verdict)

    # ---- 落盘 ----
    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "version": self.version, "kind": self.kind,
            "description": self.description,
            "cases": [_case_dict(c) for c in self._cases],
        }

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        data = self.to_dict()
        # 显式 check 落成 scoring.checks（与 core.suite 的 suite.json 结构对齐）
        all_checks = [ch for c in self._cases for ch in c.checks] + self.checks
        if all_checks:
            data["scoring"] = {"checks": all_checks}
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return p


def _case_dict(c: InlineCase) -> dict[str, Any]:
    d: dict[str, Any] = {"id": c.id, "input": c.input, "turns": c.turns,
                         "expect": c.expect, "tags": c.tags, "weight": c.weight,
                         "meta": c.meta}
    if c.expect_turns:
        d["expect_turns"] = c.expect_turns
    return d


def suite(id: str, *, version: str = "1.0", kind: str = "generic",
          description: str = "") -> SuiteBuilder:
    """创建一个套件上下文管理器，用于 `with suite(...) as s:` 声明式写题。"""
    return SuiteBuilder(id, version=version, kind=kind, description=description)


def suite_from_json(path: str | Path) -> SuiteBuilder:
    """从评测中心已有的 suite.json 反向生成内联套件（读旧题改题）。

    复用 core.suite.load_suite 加载，因此同时支持：
    - 内联 cases 的套件；
    - 引用外部数据集（datasets）的套件——cases 从数据集展开后还原；
    - 数据集完整性校验（sha256 漂移会如实在 load_suite 抛错，不静默绕过）。

    - 用例的 input / turns / tags / weight / meta / expect 原样还原。
    - scoring.checks 原样保留为套件级 check（引用语义 expect.xxx 不破坏），
      故 to_suite() 能完整还原判分规则，零丢失。
    """
    core_suite = _import_core_suite()
    if core_suite is None:
        from .suite import load_suite as load_native
        suite_obj = load_native(path)
    else:
        suite_obj = core_suite.load_suite(path)

    sb = SuiteBuilder(
        id=suite_obj.id, version=suite_obj.version,
        kind=suite_obj.kind, description=suite_obj.description,
    )
    sb._from_json = True
    sb.native_verdict = suite_obj.native_verdict
    sb.primary_metric = suite_obj.primary_metric
    sb.thresholds = dict(suite_obj.thresholds)

    for c in suite_obj.cases:
        sb.case(
            c.input, id=c.id, turns=list(c.turns),
            expect=dict(c.expect), tags=list(c.tags),
            weight=float(c.weight), meta=dict(c.meta),
            expect_turns=[dict(x) for x in getattr(c, "expect_turns", [])],
        )

    for ch in suite_obj.checks:
        sb.checks.append({
            "name": ch.name, "type": ch.type, "path": ch.path,
            "expect": ch.expect, "value": ch.value, "pattern": ch.pattern,
            "detail": ch.detail, "required": bool(ch.required),
            "skip_if_missing": bool(ch.skip_if_missing),
        })

    return sb


def verify_roundtrip(path: str | Path) -> dict[str, Any]:
    """校验 suite_from_json(path).to_suite() 与原始 core.suite.load_suite(path) 判分等价。

    判分等价 = cases 字段级一致 + checks 字段级一致（checks 是判分的唯一来源）。
    返回 {ok, n_cases, n_checks, issues, report}；ok=True 表示零丢失。
    """
    core_suite = _import_core_suite()
    if core_suite is None:
        from .suite import load_suite as load_native
        load_suite = load_native
    else:
        load_suite = core_suite.load_suite

    p = Path(path)
    try:
        orig = load_suite(p)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "n_cases": (0, 0), "n_checks": (0, 0),
            "issues": ["套件加载失败（数据集漂移/格式错误等）：%s" % exc],
            "report": "套件加载失败：%s" % exc,
        }
    restored = suite_from_json(p).to_suite()

    issues: list[str] = []

    # 套件级判分配置对比（native_verdict / thresholds / primary_metric 影响判分分支与报告）
    for f in ("native_verdict", "primary_metric", "thresholds"):
        ov, rv = getattr(orig, f), getattr(restored, f)
        if ov != rv:
            issues.append("套件字段 %s 不一致：%r != %r" % (f, ov, rv))

    # cases 字段级对比
    orig_cases = {c.id: c for c in orig.cases}
    rest_cases = {c.id: c for c in restored.cases}
    if set(orig_cases) != set(rest_cases):
        issues.append("cases id 集合不一致：缺失 %s 新增 %s" % (
            sorted(set(orig_cases) - set(rest_cases)),
            sorted(set(rest_cases) - set(orig_cases))))
    else:
        for cid in orig_cases:
            o, r = orig_cases[cid], rest_cases[cid]
            for f in ("input", "turns", "expect", "tags", "weight", "meta",
                      "expect_turns"):
                ov, rv = getattr(o, f), getattr(r, f)
                if ov != rv:
                    issues.append("case %s 字段 %s 不一致：%r != %r" % (cid, f, ov, rv))

    # checks 字段级对比（判分签名）
    def _sig(c: Any) -> tuple:
        return (c.name, c.type, c.path, c.expect, c.value, c.pattern,
                c.required, c.skip_if_missing, c.detail)

    orig_checks = [_sig(c) for c in orig.checks]
    rest_checks = [_sig(c) for c in restored.checks]
    missing = [c for c in orig_checks if c not in rest_checks]
    extra = [c for c in rest_checks if c not in orig_checks]
    if missing:
        issues.append("checks 丢失 %d 条：%s" % (len(missing), missing[:5]))
    if extra:
        issues.append("checks 多出 %d 条：%s" % (len(extra), extra[:5]))

    ok = not issues
    return {
        "ok": ok,
        "n_cases": (len(orig_cases), len(rest_cases)),
        "n_checks": (len(orig_checks), len(rest_checks)),
        "issues": issues,
        "report": ("往返一致：cases=%d checks=%d，判分等价"
                   % (len(orig_cases), len(orig_checks))) if ok else "\n".join(issues),
    }
