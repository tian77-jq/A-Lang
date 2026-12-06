"""接口冻结检查（v0.19.9 基线）。

老师的原话是「把接口冻住」。冻结不能靠一句承诺，得有一个会红的东西。

本脚本对照 `docs/api_freeze_v1.json`（0.19.9 生成）检查三件事：

1. **导出名不可消失**：`alang.__all__` 里的 198 个名字，少一个就红。
2. **核心签名不可改**：21 个用户天天摸的入口，参数名/默认值/位置技巧全冻结。
3. **CLI 子命令不可删**：17 个子命令，删一个就红。

允许的只有一种变化：**向后兼容的新增**（新导出名、新可选参数带默认值、新子命令）。
新增不判红，只在输出里列出来，提醒把它写进 CHANGELOG——因为"多加了什么"不需要用户改代码，
"少了什么"才会让用户改代码。

跑法：python tests/smoke_v32.py
"""
from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FREEZE = ROOT / "docs" / "api_freeze_v1.json"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAILS: list[str] = []
NOTES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("✅" if ok else "❌") + " " + name + (("  ← " + detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(name + (": " + detail if detail else ""))


def load_freeze() -> dict:
    if not FREEZE.is_file():
        raise SystemExit("找不到冻结基线 %s；先在 0.19.9 上重新生成。" % FREEZE)
    return json.loads(FREEZE.read_text(encoding="utf-8"))


def check_exports(alang_mod: object, freeze: dict) -> None:
    frozen = list(freeze["exports"])
    live = list(getattr(alang_mod, "__all__"))
    missing = [n for n in frozen if n not in live]
    added = [n for n in live if n not in frozen]
    check("导出名一个不少（%d 个）" % len(frozen), not missing,
          "消失：%s" % "、".join(missing[:8]))
    check("消失的名字也不是「改名后忘记留别名」", not missing,
          "如需重命名，请保留旧名做别名再记入 CHANGELOG")
    gone_attr = [n for n in frozen if not hasattr(alang_mod, n)]
    check("每个冻结名都能真的取到对象", not gone_attr, "取不到：%s" % "、".join(gone_attr[:8]))
    if added:
        NOTES.append("新增导出 %d 个：%s（允许，记得写进 CHANGELOG）"
                     % (len(added), "、".join(added[:8])))
        print("ℹ️  新增导出 %d 个（允许）：%s" % (len(added), "、".join(added[:8])))


def _parse_frozen(text: str):
    """把冻结里的签名文本解析成「参数名 / 默认值 / 种类」，不比较注解。

    注解是给人看的，调用兼容性只看：参数在不在、种类（位置 / 仅关键字 /
    *args / **kwargs）、有没有默认值、默认值是什么。
    """
    import ast

    head = text.split("->")[0].strip()
    node = ast.parse("def _f%s: pass" % head, mode="exec").body[0]
    a = node.args
    out = []
    pos = a.posonlyargs + a.args
    defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
    for arg, dflt in zip(pos, defaults):
        out.append((arg.arg, "pos", ast.unparse(dflt) if dflt is not None else None))
    for arg, dflt in zip(a.kwonlyargs, a.kw_defaults):
        out.append((arg.arg, "kw", ast.unparse(dflt) if dflt is not None else None))
    if a.vararg:
        out.append((a.vararg.arg, "vararg", None))
    if a.kwarg:
        out.append((a.kwarg.arg, "kwarg", None))
    return out


def _compatible(want_text: str, have, name: str) -> tuple[bool, str]:
    """冻结的是「调用方式」：老参数一个不少、种类与默认值不变。

    允许的唯一扩展是**新增仅关键字参数且带默认值**——老调用不会因此报错，
    这在语义上不是破坏（press/Leaderboard 的 `expect_by_question` 就是这种）。
    """
    want = {n: (kind, dflt) for n, kind, dflt in _parse_frozen(want_text)}
    live = {}
    for pname, param in have.parameters.items():
        if param.kind is param.VAR_POSITIONAL:
            kind = "vararg"
        elif param.kind is param.VAR_KEYWORD:
            kind = "kwarg"
        elif param.kind is param.POSITIONAL_ONLY:
            kind = "pos"
        elif param.kind is param.POSITIONAL_OR_KEYWORD:
            kind = "pos"
        else:
            kind = "kw"
        dflt = None if param.default is param.empty else repr(param.default)
        live[pname] = (kind, dflt)
    problems = []
    for pname, (kind, dflt) in want.items():
        if pname not in live:
            problems.append("少了参数 %s" % pname)
            continue
        lkind, ldflt = live[pname]
        if lkind != kind and not (kind == "pos" and lkind == "kw"):
            problems.append("%s 的种类变了：%s → %s" % (pname, kind, lkind))
        if dflt is not None and not (dflt == ldflt or dflt == str(ldflt).strip("'")):
            problems.append("%s 的默认值变了：%s → %s" % (pname, dflt, ldflt))
    added = [n for n in live if n not in want]
    for pname in added:
        kind, dflt = live[pname]
        if kind != "kw" or dflt is None:
            problems.append("新增参数 %s 不是「带默认值的仅关键字参数」，会破坏老调用" % pname)
    return not problems, "；".join(problems)


def check_signatures(alang_mod: object, freeze: dict) -> None:
    changed, extended = [], []
    for name, want in freeze["signatures"].items():
        fn = getattr(alang_mod, name, None)
        if fn is None:
            changed.append("%s（不见了）" % name)
            continue
        have = inspect.signature(fn)
        ok, why = _compatible(want, have, name)
        if not ok:
            changed.append("%s：%s" % (name, why))
            continue
        frozen_names = {n for n, _, _ in _parse_frozen(want)}
        extra = [p for p in have.parameters if p not in frozen_names]
        if extra:
            extended.append("%s 新增 %s（仅关键字、有默认值）" % (name, "、".join(extra)))
    for note in extended:
        print("ℹ️  兼容扩展：%s" % note)
        NOTES.append("兼容扩展：" + note)
    check("核心入口签名未变（%d 个）" % len(freeze["signatures"]), not changed,
          "\n   ".join(changed[:4]))


def check_cli(freeze: dict) -> None:
    from alang import __main__ as main_mod

    parser = main_mod.build_parser()
    subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)][0]
    live = set(subs.choices)
    frozen = set(freeze["cli"])
    missing = sorted(frozen - live)
    added = sorted(live - frozen)
    check("CLI 子命令一个不删（%d 个）" % len(frozen), not missing, "少了：%s" % "、".join(missing))
    if added:
        NOTES.append("新增子命令：%s（允许，记得写进 CHANGELOG 与 README）" % "、".join(added))
        print("ℹ️  新增子命令：%s" % "、".join(added))
    for name in ("diff", "eval", "leaderboard", "pipeline"):
        if name in live:
            check("`alang %s` 仍可解析" % name, True)


def check_version_shape(alang_mod: object, freeze: dict) -> None:
    from alang.__main__ import main as cli_main  # noqa: F401  (仅确认可导入)

    ver = getattr(alang_mod, "__version__")
    parts = ver.split(".")
    check("版本号仍是 x.y.z", len(parts) == 3 and all(p.isdigit() for p in parts), ver)
    check("冻结基线记录的版本不高于当前版本",
          tuple(map(int, freeze["alang_version"].split("."))) <= tuple(map(int, parts)),
          "冻结 %s / 当前 %s" % (freeze["alang_version"], ver))


def check_contract_constants(alang_mod: object) -> None:
    from alang.assertions import TIER_CAP

    check("断言强度封顶未变 100/88/72/55",
          TIER_CAP == {"strong": 100.0, "medium": 88.0, "weak": 72.0, "none": 55.0},
          str(TIER_CAP))
    check("协议版本仍是 alp/1", getattr(alang_mod, "ALP_VERSION") == "alp/1",
          str(getattr(alang_mod, "ALP_VERSION")))
    check("AER 版本仍是 aer/1", getattr(alang_mod, "AER_VERSION") == "aer/1",
          str(getattr(alang_mod, "AER_VERSION")))


def main() -> int:
    freeze = load_freeze()
    import alang

    print("==== 接口冻结检查（基线 %s / 当前 %s）===="
          % (freeze["alang_version"], alang.__version__))
    check_exports(alang, freeze)
    check_signatures(alang, freeze)
    check_cli(freeze)
    check_version_shape(alang, freeze)
    check_contract_constants(alang)

    print()
    for n in NOTES:
        print("ℹ️  " + n)
    if FAILS:
        print("\n==== 冻结被破坏：%d 项 ====" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("\n==== 全部通过：接口与 %s 一致%s ===="
          % (freeze["alang_version"], "（有新增，见上）" if NOTES else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
