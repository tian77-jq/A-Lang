"""A语言 CLI —— `python -m alang <命令>`。

当前命令：
    run "帮我比较 langgraph 和 llamaindex" [--local-model PATH] [--questions FILE]
        自然语言驱动：一句话跑评测（比较/压测/切片/套件/诊断/列表）。
    configure [--base-url URL] [--api-key KEY] [--model M] [--provider deepseek]
        把排错云端点持久化到 ~/.alang/config.json，之后 diagnose() 零配置调用。
    diagnose-config
        打印当前生效的排错配置解析结果（含 source 溯源，不打印 key 明文）。
    suites / agents
        列出评测中心的套件 / 适配器。
    serve [--host HOST] [--port PORT] [--no-browser]
        启动本地工作台（A-Lang Studio），浏览器打开即用。
    eval-intent --dataset PATH --model PATH [--adapter PATH] [--device auto]
        用本地微调意图识别小模型跑一遍标注数据集，输出准确率/各类 F1/混淆矩阵。
    label-intents --text "..." [--text "..." ...] [--model M]
        用大模型（云端 API）给指令打意图标签（数据标注）。
    verify-code --code "..." [--file PATH]
        验证大模型生成代码的可执行性（真跑一遍）。
    leaderboard --target URL --target URL [--out board.html] [--json board.json]
        多智能体同题跑分（同一限速、同一指标），导出榜单 HTML / JSON。
    eval --suite agent_baseline --agent mock [--out runs] [--repeat 3]
        跑一个套件（有评测中心用评测中心，没有就用语言自带引擎）。
    pipeline [--agent mock|URL] [--qps 20] [--duration 2] [--out reports/pipeline]
        全流程：大脑→工具→知识→压力→自愈→RSI，一条命令出报告。
    alp serve [--agent mock] [--port 8800] / alp verify --endpoint URL / alp spec
        ALP 协议：起一个参考服务 / 检查任意实现是否合规 / 打印协议规范。
    evalcard make|read|spec [--input 榜单.json] [--out 评测单.aer.json]
        AER 评测单：从真实榜单生成 / 读回智能体摘要 / 打印协议规范。
    algos [--category 检索] [--describe NAME] [--bench]
        算法目录：列举、讲解、跑一次横向对比。
    assertions --suite PATH | --expect JSON | --preset NAME
        断言强度：从套件自动生成元评测，判断能否对外宣称质量。
    quality [--path alang] [--md out.md]
        代码质量体检（AST 静态分析，纯标准库）。
"""
from __future__ import annotations

import argparse
import sys
import time
from typing import Any

from .config import (BUILTIN_ENDPOINTS, DEFAULT_PROVIDER, configure_diagnose,
                     persist_from_env, resolve_diagnose)


def _read_questions(path: str) -> list[str] | None:
    """读 `--questions` 指向的题集文件。

    读不到（路径写错/没权限）或读成空表都返回 None，由调用方统一报错退出：
    用户敲错路径时该看到一行中文提示和一个退出码，而不是 FileNotFoundError
    的整段堆栈（那既看不出是哪个参数错，也没法被 CI 区分）。
    """
    from pathlib import Path

    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        print("读不了题集文件 %s：%s" % (path, exc))
        return None
    questions = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not questions:
        print("题集文件是空的：", path)
        return None
    return questions


def _write_export(path: str, text: str, label: str) -> bool:
    """把导出内容写到固定路径；失败只提示不抛异常。

    返回 False 时调用方决定退出码：榜单/全流程是「这次导出没成」→ 非零；
    评测主结果已经算出来了，导出失败不该把它的退出码改写成别的含义。
    """
    from pathlib import Path

    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    except OSError as exc:
        print("%s 写入失败 %s：%s" % (label, path, exc))
        return False
    return True


def _cmd_run(args: argparse.Namespace) -> int:
    from .nl import run

    overrides: dict = {}
    if args.questions:
        qs = _read_questions(args.questions)
        if qs is None:
            return 2
        overrides["questions"] = qs
    if args.qps is not None:
        overrides["qps"] = args.qps
    if args.duration is not None:
        overrides["duration"] = args.duration

    # 三态：--local-only → False；--use-cloud → True；都不传 → None（云端优先，带熔断）
    use_cloud: bool | None = None
    if getattr(args, "local_only", False):
        use_cloud = False
    elif getattr(args, "use_cloud", False):
        use_cloud = True
    try:
        result = run(args.utterance, local_model=args.local_model,
                     local_adapter=args.local_adapter, local_device=args.device,
                     provider=args.provider, model=args.model,
                     use_cloud=use_cloud, **overrides)
    except (ValueError, RuntimeError) as exc:
        print("执行失败：%s" % exc)
        return 1

    if hasattr(result, "to_markdown"):
        print(result.to_markdown())
    elif isinstance(result, dict):
        import json as _json
        print(_json.dumps(result, ensure_ascii=False, indent=2))
    elif hasattr(result, "metrics") and hasattr(result, "meta"):
        # 评测结果：只给一行摘要，不甩 RunResult(...) 的整块 repr
        m = result.metrics
        print("评测完成：通过率 %.1f%%（%d/%d），run_id=%s"
              % (m.get("pass_rate", 0) * 100, m.get("passed", 0),
                 m.get("n_cases", 0), getattr(result.meta, "run_id", "-")))
    else:
        print(result)
    return 0


def _cmd_cost(args: argparse.Namespace) -> int:
    """估算单次模型调用成本（支持缓存命中价与长上下文阶梯价）。"""
    from .agent import (LONG_CONTEXT_PRICING, PRICING, PRICING_CACHED_INPUT,
                        estimate_cost)
    if getattr(args, "list_models", False):
        print("内置模型价表（元 / 百万 token，缓存未命中档）：")
        for name, (ip, op) in sorted(PRICING.items()):
            extra = []
            if name in PRICING_CACHED_INPUT:
                extra.append("缓存输入 %.2f" % PRICING_CACHED_INPUT[name])
            tier = LONG_CONTEXT_PRICING.get(name)
            if tier:
                extra.append(">%dK 时 %.1f/%.1f" % (
                    int(tier["threshold"]) // 1000, tier["price"][0], tier["price"][1]))
            print("  %-22s 输入 %7.2f  输出 %7.2f%s" % (
                name, ip, op, ("  (" + "；".join(extra) + ")") if extra else ""))
        return 0
    try:
        cost = estimate_cost(args.input, args.output, model=args.model,
                             peak=args.peak,
                             cached_input_tokens=args.cached or None)
    except ValueError as exc:
        print("成本估算失败：%s" % exc)
        return 1
    if cost is None:
        print("无法估算：模型 %r 不在内置价表，或输入/输出 token 都为 0。" % args.model)
        print("可运行 `alang cost --list-models` 查看内置模型。")
        return 1
    note = ""
    if args.cached:
        note += "，缓存命中 %d" % args.cached
    if args.peak:
        note += "，高峰价 ×2"
    print("%s：输入 %d / 输出 %d%s → 约 %.6f 元" % (
        args.model, args.input, args.output, note, cost))
    return 0


def _cmd_configure(args: argparse.Namespace) -> int:
    if args.from_env:
        result = persist_from_env(args.provider)
        if result is None:
            print("未找到可用的 key 环境变量（DEEPSEEK_API_KEY / OPENAI_API_KEY / "
                  "ANTHROPIC_API_KEY / MOONSHOT_API_KEY），未写入任何配置。")
            return 1
        shown = dict(result)
        k = shown["api_key"]
        shown["api_key"] = (k[:6] + "…" + k[-4:]) if len(k) > 12 else "***"
        print("已从环境变量导入并写入 ~/.alang/config.json：", shown)
        return 0
    result = configure_diagnose(base_url=args.base_url, api_key=args.api_key,
                                model=args.model, provider=args.provider)
    shown = dict(result)
    if "api_key" in shown and shown["api_key"]:
        k = shown["api_key"]
        shown["api_key"] = (k[:6] + "…" + k[-4:]) if len(k) > 12 else "***"
    print("已写入 ~/.alang/config.json：", shown)
    return 0


def _cmd_diag_config(args: argparse.Namespace) -> int:
    base_url, api_key, model, source = resolve_diagnose()
    key_mask = ""
    if api_key:
        key_mask = (api_key[:6] + "…" + api_key[-4:]) if len(api_key) > 12 else "***"
    print("base_url =", base_url)
    print("model    =", model)
    print("api_key  =", key_mask or "(未配置，diagnose 将走本地启发式)")
    print("source   =", source)
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    if args.what == "suites":
        from .eval import list_suites
        print("\n".join(list_suites()))
    else:
        from .eval import list_agents
        print("\n".join(list_agents()))
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    from .server import main
    main(host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


def _cmd_eval_intent(args: argparse.Namespace) -> int:
    from pathlib import Path

    from .bench import Dataset, evaluate_intent

    # 缺文件是调用方的输入问题，不该甩 FileNotFoundError 栈
    ds_path = Path(args.dataset)
    if not ds_path.is_file():
        print("数据集文件不存在：%s\n需要 JSONL，每行 {\"text\": ..., \"label\": ...}"
              % ds_path)
        return 2
    model_path = Path(args.model)
    if not model_path.is_dir():
        print("基座模型目录不存在：%s\n（例如 Qwen3-0.6B 的本地目录）" % model_path)
        return 2
    if args.adapter and not Path(args.adapter).is_dir():
        print("LoRA 适配器目录不存在：%s" % args.adapter)
        return 2
    try:
        ds = Dataset.load(ds_path)
    except ValueError as exc:   # json.JSONDecodeError 也是 ValueError
        print("数据集格式不对（%s）：%s" % (ds_path.name, exc))
        return 2
    rep = evaluate_intent(ds, model_path=args.model,
                          adapter_path=args.adapter, device=args.device)
    print("意图识别评测：n=%d  accuracy=%.2f%%  model=%s" % (
        rep.n, rep.accuracy * 100, rep.model_path))
    for a, m in rep.per_class.items():
        print("  %-9s P=%.3f R=%.3f F1=%.3f (n=%d)" % (
            a, m["precision"], m["recall"], m["f1"], m["n"]))
    if rep.confusion:
        print("  混淆：", rep.confusion)
    return 0


def _cmd_label_intents(args: argparse.Namespace) -> int:
    from .bench import label_intents
    rows = label_intents(args.text, model=args.model)
    for r in rows:
        if r["source"] == "llm":
            print("  [%s] %s -> %s (conf=%.2f)" % (
                r["source"], r["text"], r["label"], r["confidence"]))
        else:
            print("  [%s] %s -> 失败：%s" % (r["source"], r["text"], r["error"]))
    return 0


def _cmd_verify_code(args: argparse.Namespace) -> int:
    from .bench import verify_code
    code = args.code
    if args.file:
        from pathlib import Path
        code = Path(args.file).read_text(encoding="utf-8")
    rep = verify_code(code)
    print("可执行性：%s  exit_code=%s  耗时=%.2fms  python=%s" % (
        "✅ 跑通" if rep.ran else "❌ 跑不通", rep.exit_code, rep.elapsed_ms, rep.python))
    if rep.stdout.strip():
        print("  stdout:", rep.stdout.strip()[:500])
    if rep.stderr.strip():
        print("  stderr:", rep.stderr.strip()[:500])
    if rep.error:
        print("  error:", rep.error)
    return 0 if rep.ran else 1


_TIER_ORDER = {"none": 0, "weak": 1, "medium": 2, "strong": 3}

#: 负向用例（该拒答/该澄清的题）用结构断言是合理口径，不该把整套拖成弱档。
#: 约定：用例 tags 含下列任一标签即视为负向，仍逐条列出，但不参与整体档位。
NEGATIVE_TAGS = frozenset({"negative", "abstain", "refuse"})


def _is_negative_turn(expect: dict, tags: list) -> bool:
    """负向回合：该拒答/该澄清的题，判「动作对不对」就是正确口径。

    标签（negative/abstain/refuse）显式声明，或期望的 decision 落在
    REFUSE/ABSTAIN/CLARIFY —— 这类回合不该因为「没有引用核验」把整套拖成弱档。
    """
    if NEGATIVE_TAGS & {str(t).lower() for t in tags}:
        return True
    decision = str((expect or {}).get("decision") or "").upper()
    return decision in {"REFUSE", "ABSTAIN", "CLARIFY"}


def _case_tier(case: Any) -> tuple[str, list[str], int, int, bool]:
    """一条用例的整体档位（取非负向回合里最弱的一档）。"""
    from .assertions import classify

    expects = list(case.expect_turns) if case.expect_turns else [case.expect]
    covs = [classify(e) for e in expects]
    negs = [_is_negative_turn(e, case.tags) for e in expects]
    names = [n for cov in covs for n in cov.checks]
    empty = sum(1 for cov in covs if not cov.checks)
    content = [c.tier for c, neg in zip(covs, negs) if not neg]
    tiers = content or [c.tier for c in covs] or ["none"]
    return min(tiers, key=lambda t: _TIER_ORDER[t]), names, len(names), empty, all(negs)


def _assertions_from_suite(path: str) -> int:
    """从 suite.json 生成元评测：不手抄 expect，评的和跑的必须是同一套。"""
    from .assertions import TIER_CAP, classify
    from .suite import SuiteConfigError, load_suite, validate_suite

    try:
        suite = load_suite(path)
    except (SuiteConfigError, OSError, ValueError) as exc:
        print("套件无法加载：", exc)
        return 2
    warns = validate_suite(suite)

    print("套件：%s v%s（%d 条用例）" % (suite.id, suite.version, len(suite.cases)))
    print("%-10s %-8s %-6s %s" % ("用例", "档位", "封顶", "断言"))
    worst = "strong"
    worst_case = ""
    n_keys = n_empty = n_neg = 0
    for case in suite.cases:
        tier, names, n, empty, negative = _case_tier(case)
        n_keys += n
        n_empty += empty
        if negative:
            n_neg += 1
        elif _TIER_ORDER[tier] < _TIER_ORDER[worst]:
            worst, worst_case = tier, case.id
        print("%-10s %-8s %-6.0f %s%s" % (
            case.id, tier, TIER_CAP[tier], "、".join(names) or "（无断言）",
            "　（负向，不参与整体）" if negative else ""))

    cov_all = classify({k: None for k in dict.fromkeys(
        n for c in suite.cases
        for e in (c.expect_turns or [c.expect]) for n in e)})
    print()
    print("声明断言 %d 条，用例 %d 条（空断言 %d 处，负向 %d 条）"
          % (n_keys, len(suite.cases), n_empty, n_neg))
    print("整体档位：%s（按最弱用例 %s，封顶 %.0f 分）"
          % (worst, worst_case or "无", TIER_CAP[worst]))
    print("证据构成：可核验 %s ｜ 计数型 %s ｜ 未知 %s"
          % ("、".join(cov_all.verifiable) or "无",
             "、".join(cov_all.counted) or "无",
             "、".join(cov_all.unknown) or "无"))
    print("质量结论：%s" % ("可对外宣称" if worst == "strong" else "不成立"))
    for w in warns:
        print("告警：", w)
    if cov_all.unknown:
        print("处置：先把未知断言名改对——引擎不会判它们，等于白写。")
    return 0 if worst == "strong" and not cov_all.unknown else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    """L0-L5 阶梯：断言映射、变异审计、逐题评分（论文 §4.3 的实现）。"""
    import json as _json

    from .verify import format_report, level_of, run_audit

    if getattr(args, "expect", None):
        try:
            expect = _json.loads(args.expect)
        except _json.JSONDecodeError as exc:
            print("断言不是合法 JSON：", exc)
            return 2
        if not isinstance(expect, dict):
            print("断言必须是 JSON 对象，例如 {\"citation_contains\": \"doc#7\"}")
            return 2
        info = level_of(expect)
        print("阶梯位置：%s（%s）" % (info["level"], info["name"]))
        print("判定依据：%s" % info["why"])
        print("对应档位：%s（封顶 %.0f 分）" % (info["tier"], info["cap"]))
        print("质量结论：%s" % ("可对外宣称" if info["quality_claimed"] else "不成立"))
        print("升级建议：%s" % info["advice"])
        return 0 if info["level"] >= "L4" else 1

    reps = max(1, int(getattr(args, "reps", 20) or 20))
    report = run_audit(reps=reps)
    print(format_report(report))
    if getattr(args, "json", None):
        with open(args.json, "w", encoding="utf-8") as fh:
            _json.dump(report, fh, ensure_ascii=False, indent=2)
        print("\n已写入 %s" % args.json)
    return 0


def _cmd_assertions(args: argparse.Namespace) -> int:
    """列出预设、或评估一套断言的强度（能不能支撑「质量」结论）。"""
    import json as _json

    from .assertions import ASSERTION_PRESETS, TIER_CAP, classify, preset

    if args.expect:
        try:
            expect = _json.loads(args.expect)
        except _json.JSONDecodeError as exc:
            print("断言不是合法 JSON：", exc)
            return 2
        if not isinstance(expect, dict):
            print("断言必须是 JSON 对象，例如 {\"no_error\": true}")
            return 2
        cov = classify(expect)
        print("断言强度：%s（封顶 %.0f 分）" % (cov.label, cov.cap))
        if cov.counted or cov.verifiable:
            print("证据构成：可核验 %s ｜ 计数型 %s"
                  % ("、".join(cov.verifiable) or "无", "、".join(cov.counted) or "无"))
        print("结论：%s" % cov.verdict)
        print("质量结论：%s" % ("可对外宣称" if cov.quality_claimed else "不成立"))
        print("建议：%s" % cov.advice)
        return 0 if cov.quality_claimed else 1

    if getattr(args, "suite", None):
        return _assertions_from_suite(args.suite)

    if args.preset:
        try:
            print(_json.dumps(preset(args.preset), ensure_ascii=False, indent=2))
        except KeyError as exc:
            print(exc)
            return 2
        return 0

    print("断言强度档位（分数封顶）：")
    for tier in ("strong", "medium", "weak", "none"):
        print("  %-7s %.0f 分" % (tier, TIER_CAP[tier]))
    print()
    print("内置预设（直接传给 Leaderboard(expect=...) 或 alang leaderboard --preset）：")
    for name, exp in ASSERTION_PRESETS.items():
        cov = classify(exp)
        print("  %-14s %-6s %s" % (name, cov.tier, _json.dumps(exp, ensure_ascii=False)))
    return 0


def _print_pass_only(board) -> None:
    """同一批结果再用 pass-only 口径排一遍：S = 100·p。

    只做诊断，不改榜单本身：A-Lang 的 0.5p+0.3ℓ+0.2 里那 20 点是"垫底分"，
    面板内相对延迟项会把慢而准的智能体压到快而错的下面。这张表把常数、
    延迟项和错误率二次惩罚都拿掉，名次变化就是"排序被口径改写了多少"。
    这也是论文表 5 的 pass-only 口径（S = 100p）。
    """
    from .verify import pass_only_score

    rows = [r for r in board.to_dict()["rows"] if r.get("pass_rate") is not None]
    if len(rows) < 2:
        print("\n（pass-only 需要至少两位带断言的参赛者，已跳过）")
        return
    base_rank = {r["name"]: r["rank"] for r in rows}
    ordered = sorted(rows, key=lambda r: -pass_only_score(r["pass_rate"]))
    cap = rows[0].get("score_cap")
    print("\npass-only 口径（S = 100·p；无 20 点常数、无相对延迟项、无错误率二次惩罚，也未按断言封顶）")
    moved = 0
    for i, r in enumerate(ordered, 1):
        delta = base_rank[r["name"]] - i
        moved += abs(delta) > 0
        mark = "" if delta == 0 else ("  ↑%d" % delta if delta > 0 else "  ↓%d" % -delta)
        print("%d. %s ｜ pass-only %.2f ｜ A-Lang %.2f%s"
              % (i, r["name"], pass_only_score(r["pass_rate"]),
                 r["score"], mark))
    print("名次变动：%d / %d 位（A-Lang 榜封顶 %.0f 分，pass-only 不封顶，两列不可直接比大小）"
          % (moved, len(ordered), cap if cap is not None else 100))


def _cmd_leaderboard(args: argparse.Namespace) -> int:
    import json as _json

    from .leaderboard import DEFAULT_QUESTIONS, Leaderboard

    questions = DEFAULT_QUESTIONS
    if args.questions:
        loaded = _read_questions(args.questions)
        if loaded is None:
            return 2
        questions = loaded
    try:
        expect = _json.loads(args.expect) if args.expect else None
    except _json.JSONDecodeError as exc:
        print("--expect 不是合法 JSON：%s" % exc)
        return 2
    if getattr(args, "preset", None):
        from .assertions import preset as _preset
        try:
            expect = _preset(args.preset)
        except KeyError as exc:
            print(exc)
            return 2
        print("使用断言预设 %r：%s" % (args.preset, _json.dumps(expect, ensure_ascii=False)))

    labels = args.label or []
    if labels and len(labels) != len(args.target):
        print("--label 数量（%d）必须与 --target 数量（%d）一致"
              % (len(labels), len(args.target)))
        return 2

    board = Leaderboard(questions, expect=expect, qps=args.qps,
                        duration=args.duration, concurrency=args.concurrency)
    for i, target in enumerate(args.target):
        board.add(target, name=labels[i] if labels else None)
    print("跑分中：%d 位参赛 × %d 题 × 目标 %g QPS …"
          % (len(args.target), len(questions), args.qps))
    board.run(quiet=False)
    print()
    print(board.to_markdown())
    if getattr(args, "pass_only", False):
        _print_pass_only(board)
    if getattr(args, "junit", None):
        from .report import junit_leaderboard
        if not _write_export(args.junit, junit_leaderboard(board), "JUnit XML"):
            return 2
        print("\nJUnit XML 已写入: %s" % args.junit)
    if args.json:
        print("\nJSON 已写入:", board.save(args.json))
    if args.out:
        print("HTML 榜已写入:", board.save(args.out))
    return 0


def _cmd_evalcard(args: argparse.Namespace) -> int:
    """从已跑完的榜单 JSON 生成 AER 评测单；数字全部来自榜单，不重跑不手写。"""
    import json as _json
    from pathlib import Path

    from .eval_record import from_dict, load

    if args.action == "spec":
        print(_spec_text("AER_SPEC.md"))
        return 0
    if args.action == "read":
        d = _json.loads(Path(args.input).read_text(encoding="utf-8"))
        print(load(args.input).to_agent_brief())
        return 0
    if args.action == "make":
        if not args.input or not args.out:
            print("evalcard make 需要 --input 榜单.json --out 评测单.aer.json")
            return 2
        d = _json.loads(Path(args.input).read_text(encoding="utf-8"))
        rec = from_dict(_record_from_board_dict(d, args.input))
        paths = rec.save(args.out)
        print("AER 评测单已生成：")
        print("  机读:", paths["json"])
        print("  人读:", paths["md"])
        print("  改进意见 %d 条（P0=%d）"
              % (len(rec.improvements),
                 sum(1 for i in rec.improvements if i["priority"] == "P0")))
        return 0
    print("用法：alang evalcard make|read|spec")
    return 2


def _record_from_board_dict(d: dict[str, Any], source: str) -> dict[str, Any]:
    """把 Leaderboard.to_dict() 转成评测单 payload（机读字段名对齐）。"""
    from pathlib import Path

    from .assertions import classify
    from .eval_record import AER_VERSION, build_improvements

    rows = d.get("rows", [])
    expect = d.get("expect")
    cov = d.get("assertions") or classify(expect or {}).to_dict()
    metrics = [_metric_from_row(r) for r in rows]
    return {
        "protocol": AER_VERSION,
        "generated_at": _now(),
        "source": {"suite": Path(source).stem, "tool": "alang",
                   "questions": len(d.get("questions", [])),
                   "alang_version": _ver()},
        "evaluation": {"assertion_tier": cov.get("tier"), "cap": cov.get("cap"),
                       "quality_claimed": cov.get("quality_claimed"),
                       "assertions": cov,
                       "formula": d.get("scoring", "")},
        "metrics": metrics,
        "findings": _findings_from_rows(rows, cov),
        "improvements": build_improvements(metrics),
        "reproduction": {"command": "alang leaderboard --questions <同题集> "
                                    "--preset <同断言> --out board.html --json board.json",
                         "note": "必须复用本单 source.questions 与 evaluation.assertions"},
        "contract": {"questions": list(d.get("questions", [])),
                     "expect": expect or {},
                     "note": "导入即用：贴到智能体文件即可用同一套题与断言做开发期自检"},
    }


def _metric_from_row(r: dict[str, Any]) -> dict[str, Any]:
    keep = ("name", "score", "pass_rate", "error_rate", "p95_ms",
            "consistency", "trust", "total", "passed", "errors")
    out = {k: r.get(k) for k in keep}
    out["trust"] = r.get("trust")
    return out


def _findings_from_rows(rows: list[dict[str, Any]], cov: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if rows:
        w = rows[0]
        out.append("榜首「%s」得分 %s，断言档 %s、封顶 %s。"
                   % (w.get("name"), w.get("score"),
                      cov.get("tier"), cov.get("cap")))
    if not cov.get("quality_claimed"):
        out.append("本套断言为 %s 档，得分不可对外宣称质量（封顶 %s）。"
                   % (cov.get("tier"), cov.get("cap")))
    zero = [r.get("name") for r in rows
            if r.get("asserted") and (r.get("passed") or 0) == 0]
    if zero:
        out.append("零通过智能体：%s（按封零规则得分 0）。" % "、".join(map(str, zero)))
    unstable = [r.get("name") for r in rows
                if r.get("consistency") is not None and r["consistency"] < 0.95]
    if unstable:
        out.append("结果不稳定：%s。" % "、".join(map(str, unstable)))
    return out


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ver() -> str:
    from . import __version__
    return __version__


def _spec_path(filename: str):
    """规范文件路径：包内 specs/ 优先（装包后可用），其次仓库 docs/；都没有返回 None。"""
    from pathlib import Path

    pkg = Path(__file__).resolve().parent / "specs" / filename
    repo = Path(__file__).resolve().parents[1] / "docs" / filename
    for p in (pkg, repo):
        if p.is_file():
            return p
    return None


def _spec_text(filename: str) -> str:
    """优先读包内规范（装包后可用），再读仓库 docs/；都没有才给提示。"""
    p = _spec_path(filename)
    if p is not None:
        return p.read_text(encoding="utf-8")
    return "规范文件 %s 未随包安装；字段自描述见评测单 schema 字段。" % filename


def _run_diff_if_asked(args: argparse.Namespace, result: object) -> int:
    """`eval --diff BASE`：跑完直接和基线比，返回 0 / 4 / 5。"""
    base_path = getattr(args, "diff", None)
    if not base_path:
        return 0
    from pathlib import Path
    from .diff import diff_runs, load_result
    try:
        base = load_result(base_path)
    except (OSError, ValueError) as exc:
        print("基线读取失败（%s）：%s；本次跳过回归对比" % (base_path, exc))
        return 4
    rep = diff_runs(base, result)
    print("\n" + rep.to_markdown())
    if getattr(args, "diff_out", None):
        p = Path(args.diff_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(rep.to_markdown(), encoding="utf-8")
        print("回归对比：%s" % p)
    if not rep.comparable:
        print("退出码 4 = 两份结果不可比（%s）" % rep.reason)
        return 4
    if rep.regressed:
        print("退出码 5 = 回归 %d 条（基线通过、候选失败）" % len(rep.broken))
        return 5
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    """独立对比两份 result.json（不重跑评测，适合在 CI 里复盘）。"""
    from pathlib import Path
    from .diff import diff_runs, load_result
    try:
        base, cand = load_result(args.base), load_result(args.cand)
    except (OSError, ValueError) as exc:
        print("读取结果失败：%s" % exc)
        return 2
    rep = diff_runs(base, cand)
    print(rep.to_markdown())
    for flag, writer in (("json", rep.to_dict), ("md", rep.to_markdown)):
        path = getattr(args, flag, None)
        if not path:
            continue
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if flag == "json":
            import json as _json
            p.write_text(_json.dumps(writer(), ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            p.write_text(writer(), encoding="utf-8")
        print("已写入：%s" % p)
    if not rep.comparable:
        return 4
    return 5 if rep.regressed else 0


def _cmd_eval(args: argparse.Namespace) -> int:
    from .eval import eval_suite
    from .agent import mock_agent
    from .protocol import load_agent

    agent: object
    if args.agent == "mock":
        agent = mock_agent()
    elif args.agent.startswith(("http://", "https://")):
        agent = load_agent(args.agent)
    else:
        agent = args.agent  # 适配器名：仅外置评测中心可用
    try:
        result = eval_suite(agent, args.suite, out_dir=args.out,
                            repeat=args.repeat, tags=args.tag or None,
                            limit=args.limit, quiet=False)
    except (RuntimeError, FileNotFoundError) as exc:
        print("评测失败：%s" % exc)
        return 1
    m = result.metrics
    meas = m.get("measurement") or {}
    ok = m.get("thresholds_ok")
    if getattr(args, "junit", None):
        # CI 需要固定路径（run_id 每次不同，流水线里没法写死）。
        from .report import junit_xml
        if _write_export(args.junit, junit_xml(result), "JUnit XML"):
            print("JUnit XML：%s" % args.junit)
        else:
            print("（评测结果本身有效，只是这份 JUnit 没落盘；检查路径后重跑 --junit 即可）")
    if args.out:
        from pathlib import Path as _Path
        d = _Path(args.out) / result.meta.run_id
        print("产物：%s（result.json / report.md / junit.xml / report.html）" % d)
    ci = m.get("pass_rate_ci") or {}
    if ci.get("n"):
        print("通过率 95%% 区间：%.1f%%–%.1f%%（Wilson，n=%d）"
              % (ci["low"] * 100, ci["high"] * 100, ci["n"]))
    diff_code = _run_diff_if_asked(args, result)
    if meas.get("verdict") == "invalid":
        # 退出码 3：是「没量成」，不是「被测对象不及格」。CI 要能分辨这两件事，
        # 否则连不上服务会被当成模型质量差，或者干脆漏过。
        print("测量无效：%s" % meas.get("reason"))
        print("本次通过率不可采信（基础设施错误 %d/%d 例）"
              % (meas.get("infra_errors", 0), m.get("n_cases", 0)))
        print("退出码 3 = 测量链路故障；请先确认端点可达、请求格式正确")
        return 3
    if diff_code:
        return diff_code     # 4 = 不可比、5 = 回归；比「达标与否」信息量更大
    if meas.get("verdict") == "degraded":
        print("门禁：未达标（错误率 %.0f%% 偏高，通过率已被环境问题稀释）"
              % (meas.get("error_rate", 0) * 100))
        return 2
    print("门禁：%s" % ("达标" if ok else "未达标"))
    for p in m.get("thresholds_failed") or []:
        print("  - %s" % p)      # 只给结论不给原因，等于让人回去翻 result.json
    return 0 if ok else 1


def _cmd_pipeline(args: argparse.Namespace) -> int:
    import json as _json

    from .agent import mock_agent
    from .protocol import load_agent
    from .pipeline import run_pipeline

    if args.agent == "mock":
        agent = None  # 用内置 demo_tool_agent（自带工具，能测工具调用与回退）
    elif args.agent.startswith(("http://", "https://")):
        agent = load_agent(args.agent)
    else:
        print("--agent 只支持 mock 或 http(s)://ALP 端点")
        return 2

    expect = None
    if args.expect:
        try:
            expect = _json.loads(args.expect)
        except _json.JSONDecodeError as exc:
            print("--expect 不是合法 JSON：%s" % exc)
            return 2
    rep = run_pipeline(agent, qps=args.qps, duration=args.duration,
                       concurrency=args.concurrency, rounds=args.rounds,
                       stages=args.stage or None, out_dir=args.out,
                       expect=expect, cap_score=getattr(args, "cap_score", False))
    print(rep.to_markdown())
    if rep.meta.get("score_cap") is not None and rep.meta.get("raw_overall_score"):
        print("总分已按断言强度封顶：原始 %.1f → %.1f"
              % (rep.meta["raw_overall_score"] * 100, rep.overall_score * 100))
    print("报告已写入：%s" % args.out)

    gate_failed = False
    if getattr(args, "require_level", None):
        from .verify import LEVELS, level_of, run_audit
        need = str(args.require_level).upper()
        if need not in LEVELS:
            print("--require-level 只接受 %s" % "/".join(LEVELS))
            return 2
        info = level_of(expect or {"no_error": True})
        print("断言阶梯：%s（%s）｜要求 %s" % (info["level"], info["name"], need))
        print("依据：%s" % info["why"])
        ladder_ok = LEVELS.index(info["level"]) >= LEVELS.index(need)
        if getattr(args, "ladder_audit", False):
            rep2 = run_audit(reps=20)
            row = rep2["levels"].get(info["level"], {})
            print("该级分辨力（14 变异体 × 38 题 × 20 次）："
                  "MS %.2f ｜ Det %.3f ｜ RV %.2f ｜ 最高分 %.2f"
                  % (row.get("ms", 0.0), row.get("det", 0.0),
                     row.get("rv", 0.0), row.get("max_defect_score", 0.0)))
        if ladder_ok:
            print("门禁：通过（断言强度够这一级）")
        else:
            gate_failed = True
            print("门禁：未通过——当前断言只到 %s，要 %s。"
                  % (info["level"], need))
            print("建议：%s" % info["advice"])
    if getattr(args, "junit", None):
        from .report import junit_pipeline
        if not _write_export(args.junit, junit_pipeline(rep), "JUnit XML"):
            return 2
        print("JUnit XML 已写入：%s（一个阶段一个 testcase）" % args.junit)
    if gate_failed:
        return 1
    return 0 if rep.overall_score >= 0.6 else 1


def _cmd_a2p(args: argparse.Namespace) -> int:
    """A2P 协议（a2p/1）：长程运行状态上报的规范、Schema、校验与演示。"""
    import json
    from pathlib import Path
    from . import a2p

    action = args.action
    if action == "spec":
        print(_spec_text("A2P_SPEC.md"))
        return 0 if _spec_path("A2P_SPEC.md") is not None else 1
    if action == "schema":
        text = json.dumps(a2p.state_report_schema(), ensure_ascii=False, indent=2) + "\n"
        if getattr(args, "out", None):
            Path(args.out).write_text(text, encoding="utf-8", newline="\n")
            print("A2P JSON Schema 已写入：%s" % args.out)
        else:
            print(text, end="")
        return 0
    if action == "demo":
        text = json.dumps(a2p.a2p_demo(), ensure_ascii=False, indent=2) + "\n"
        if getattr(args, "out", None):
            Path(args.out).write_text(text, encoding="utf-8", newline="\n")
            print("A2P 示例报告已写入：%s（可再用 alang a2p validate --input 该文件）" % args.out)
        else:
            print(text, end="")
        return 0
    # validate
    if not getattr(args, "input", None):
        print("a2p validate 需要 --input runs.a2p.json 或 .jsonl")
        return 2
    try:
        reports = a2p.load_reports(args.input, validate=False, strict=False)
    except (OSError, ValueError) as exc:
        print("读取 A2P 输入失败：%s" % exc)
        return 2
    rep = a2p.validate_reports(reports)
    print("A2P 状态报告校验：%s（%s）" % (a2p.A2P_VERSION, "通过" if rep["ok"] else "未通过"))
    print("报告数：%d；合规：%d；错误：%d；警告：%d"
          % (rep["total"], rep["valid"], len(rep["errors"]), len(rep["warnings"])))
    for e in rep["errors"]:
        print("  [错误] " + e)
    for w in rep["warnings"]:
        print("  [警告] " + w)
    if getattr(args, "json", None):
        Path(args.json).write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8", newline="\n")
        print("校验明细已写入：%s" % args.json)
    if rep["ok"]:
        print("下一步：alang horizon --input %s --gate" % args.input)
        return 0
    return 1


def _cmd_alp(args: argparse.Namespace) -> int:
    from .agent import mock_agent
    from .protocol import load_agent
    from .protocol import alp_serve, conformance, conformance_markdown

    if args.action == "spec":
        print(_spec_text("ALP_SPEC.md"))
        # 规范没随包安装时不能假装成功（社区封闭测试 F3）
        return 0 if _spec_path("ALP_SPEC.md") is not None else 1
    if args.action == "serve":
        agent = mock_agent() if args.agent == "mock" else load_agent(args.agent)
        srv = alp_serve(agent, port=args.port, name=args.name,
                        version="1.0", capabilities=["qa"])
        print("ALP 服务已启动：%s" % srv.url)
        print("自检：python -m alang alp verify --endpoint %s" % srv.url)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            print("\n已停止")
        finally:
            srv.shutdown()
        return 0
    if not args.endpoint:
        print("alp verify 需要 --endpoint http://host:port")
        return 2
    rep = conformance(args.endpoint)
    print(conformance_markdown(rep))
    return 0 if rep["ok"] else 1


def _cmd_algos(args: argparse.Namespace) -> int:
    from .algos import ALGORITHMS, describe_algorithm, list_algorithms

    if args.describe:
        print(describe_algorithm(args.describe))
        return 0
    if args.bench:
        from .algos import compare_retrieval
        print(compare_retrieval().to_markdown())
        return 0
    rows = list_algorithms(args.category)
    if not rows:
        print("没有匹配的算法分类：%s" % args.category)
        return 1
    print("%-14s %-10s %s" % ("名称", "分类", "解决什么问题"))
    for r in rows:
        print("%-14s %-10s %s" % (r["name"], r["category"], r["problem"]))
    print("\n共 %d 个算法；用 --describe NAME 看讲解，--bench 跑对比。" % len(rows))
    return 0


def _read_text(path: str) -> str:
    from pathlib import Path

    return Path(path).read_text(encoding="utf-8")


def _load_queries(path: str | None) -> list[tuple[str, str]]:
    """读查询集：缺省用内置 KB_QUERIES；文件支持 JSON 列表、JSONL 或「问题\\t标准片段」。"""
    if not path:
        from .pipeline import KB_QUERIES

        return [(str(q), str(g)) for q, g in KB_QUERIES]
    from pathlib import Path
    import json

    raw = Path(path).read_text(encoding="utf-8").strip()
    if raw.startswith("["):
        return [(str(row[0]), str(row[1])) for row in json.loads(raw)]
    out: list[tuple[str, str]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("{"):
            row = json.loads(line)
            out.append((str(row.get("query") or row.get("q") or ""),
                        str(row.get("gold") or row.get("answer") or "")))
            continue
        sep = "\t" if "\t" in line else "|"
        parts = line.split(sep, 1)
        if len(parts) == 2 and parts[0].strip():
            out.append((parts[0].strip(), parts[1].strip()))
    return out


def _cmd_tune(args: argparse.Namespace) -> int:
    from pathlib import Path
    import json
    from .tune import tune_kb

    docs = _read_text(args.docs) if args.docs else None
    if docs is None:
        from .pipeline import KB_DOCS

        docs = KB_DOCS
    queries = _load_queries(args.queries)
    strategies = tuple(s.strip() for s in args.strategies.split(",") if s.strip())
    sizes = tuple(int(x) for x in args.sizes.split(",") if x.strip())
    dims = tuple(int(x) for x in args.dims.split(",") if x.strip())
    rep = tune_kb(docs, queries, strategies=strategies, sizes=sizes, dims=dims,
                  k=args.k, repeats=args.repeats)
    md = rep.to_markdown()
    print(md)
    if args.md:
        Path(args.md).write_text(md + "\n", encoding="utf-8", newline="\n")
    if args.json:
        Path(args.json).write_text(
            json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n")
    return 0


def _load_fit_api_targets(path: str) -> tuple[dict[str, object], dict[str, object]]:
    """从 JSON 配置批量构造 API 模型（多厂商选型用）。

    密钥只认环境变量名（key_env），不接受明文写进配置文件；返回 (label->agent, 配置顶层)。
    """
    import json
    import os
    from pathlib import Path
    from .agent import api_agent

    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("fit 配置文件必须是 JSON 对象")
    targets = data.get("targets")
    if not isinstance(targets, list) or not targets:
        raise ValueError("fit 配置缺少非空的 targets 数组")
    models: dict[str, object] = {}
    for i, t in enumerate(targets):
        if not isinstance(t, dict):
            raise ValueError("targets[%d] 必须是对象" % i)
        if t.get("api_key") is not None or t.get("key") is not None:
            raise ValueError("安全限制：不要在配置文件里写明文密钥；请用 key_env 指定环境变量名")
        label = str(t.get("label") or t.get("name") or t.get("model") or "api-%d" % (i + 1))
        if label in models:
            raise ValueError("配置里 label 重复：%s" % label)
        base_url = t.get("base_url") or data.get("base_url")
        model = t.get("model")
        if not base_url or not model:
            raise ValueError("targets[%d] 缺少 base_url 或 model" % i)
        key_env = t.get("key_env") or data.get("key_env")
        if not key_env:
            raise ValueError("targets[%d] 缺少 key_env（存放密钥的环境变量名）" % i)
        api_key = os.environ.get(str(key_env))
        if not api_key:
            raise ValueError("环境变量 %s 未设置，无法调用 %s" % (key_env, label))
        price = t.get("price")
        if price is not None:
            if (not isinstance(price, (list, tuple)) or len(price) != 2):
                raise ValueError("targets[%d].price 必须是 [输入价, 输出价]" % i)
            price = (float(price[0]), float(price[1]))
        system = t.get("system")
        if t.get("system_file"):
            sp = (p.parent / str(t["system_file"])).resolve()
            system = sp.read_text(encoding="utf-8")
        if system is not None:
            system = str(system)
        max_tokens = t.get("max_tokens")
        if max_tokens is not None:
            max_tokens = int(max_tokens)
        models[label] = api_agent(
            base_url=str(base_url), api_key=api_key, model=str(model), name=label,
            system=system, temperature=float(t.get("temperature", 0.0)),
            timeout=float(t.get("timeout", 30.0)), max_tokens=max_tokens,
            price=price, peak=bool(t.get("peak", False)))
    return models, data


def _cmd_fit(args: argparse.Namespace) -> int:
    """够用线：同题实测多配置，按「过线 + 成功成本最低」给推荐。"""
    from pathlib import Path
    import json
    from .agent import load as _load
    from .fit import FitRequirement, fit_demo, fit_models
    from .suite import load_suite

    try:
        if args.demo:
            rep = fit_demo()
        else:
            if not args.target and not args.config:
                print("请给至少一个 --target，或 --config 多模型配置，或加 --demo 看演示。")
                return 2
            if args.config and args.target:
                print("--config 与 --target 不能同时使用；多模型请都写进配置。")
                return 2
            if args.config and args.label:
                print("--label 只与 --target 搭配；--config 里每个 target 自带 label。")
                return 2
            if not args.suite and not args.questions:
                print("fit 需要 --suite suite.json（推荐），或 --questions 文件 + --expect JSON。")
                return 2
            expect = json.loads(args.expect) if args.expect else None
            if expect is not None and not isinstance(expect, dict):
                print("--expect 必须是 JSON 对象，例如 '{\"contains\":\"OK\"}'")
                return 2
            suite = None
            questions = None
            if args.suite:
                suite = load_suite(args.suite)
            else:
                questions = _read_questions(args.questions)
                if questions is None:
                    return 2
            req = FitRequirement(min_pass_rate=args.min_pass_rate,
                                 min_pass_all_rate=args.min_pass_all_rate,
                                 max_error_rate=args.max_error_rate,
                                 max_p95_ms=args.max_p95_ms,
                                 max_cost_per_success=args.max_cost_per_success,
                                 max_monthly_cost=args.max_monthly_cost)
            config_data: dict[str, object] = {}
            if args.config:
                models, config_data = _load_fit_api_targets(args.config)
                volume = args.volume if args.volume is not None else config_data.get("volume")
                baseline = args.baseline if args.baseline is not None else config_data.get("baseline")
            else:
                loaded = [_load(t) for t in args.target]
                labels = args.label or []
                if labels and len(labels) != len(loaded):
                    print("--label 数量（%d）必须与 --target 数量（%d）一致"
                          % (len(labels), len(loaded)))
                    return 2
                names = labels or [getattr(a, "name", "config-%d" % (i + 1))
                                   for i, a in enumerate(loaded)]
                models = dict(zip(names, loaded))
                volume = args.volume
                baseline = args.baseline
            rep = fit_models(models, suite=suite, questions=questions, expect=expect,
                             repeat=args.repeat, requirement=req,
                             volume=volume, baseline=baseline)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print("fit 失败：%s" % exc)
        return 2

    md = rep.to_markdown()
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md + "\n", encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(
                json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    if args.gate and rep.recommended is None:
        return 1
    return 0


def _cmd_cascade(args: argparse.Namespace) -> int:
    """级联组合：读取 fit.json 的逐题证据，枚举多模型接力并估算成功成本。"""
    from pathlib import Path
    import json
    from .cascade import compile_cascades

    try:
        p = Path(args.fit)
        data = json.loads(p.read_text(encoding="utf-8"))
        rep = compile_cascades(data, max_stages=args.max_stages, top=args.top)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print("cascade 失败：%s" % exc)
        return 2
    md = rep.to_markdown()
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md + "\n", encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(
                json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    if args.gate and rep.recommended is None:
        return 1
    return 0


def _cmd_pulse(args: argparse.Namespace) -> int:
    """全链路体检：把 trace/fit/cascade/反馈/清单/安全测评拼成六维放行单。"""
    from pathlib import Path
    import json
    from .pulse import pulse, pulse_demo

    inputs = [args.trace, args.fit, args.cascade, args.feedback, args.manifest, args.safety]
    if args.demo and any(inputs):
        print("--demo 不能与其他证据输入同时使用；演示用 --demo，真实证据分别传文件。")
        return 2
    if not args.demo and not any(inputs):
        print("请至少给一个证据输入：--trace / --fit / --cascade / --feedback / --manifest / --safety，"
              "或加 --demo 看合成演示。")
        return 2
    try:
        safety_arg = args.safety
        if isinstance(safety_arg, str) and safety_arg.lstrip().startswith(("{", "[")):
            safety_arg = json.loads(safety_arg)
        if args.demo:
            rep = pulse_demo()
            if args.slo_p95_ms or args.slo_error_rate:
                print("提示：--demo 使用内置 SLO（P95 1200ms / 错误率 5%），忽略手动 SLO 参数。")
        else:
            rep = pulse(trace=args.trace, fit=args.fit, cascade=args.cascade,
                        feedback=args.feedback, manifest=args.manifest, safety=safety_arg,
                        name=args.name or "", slo_p95_ms=args.slo_p95_ms,
                        slo_error_rate=args.slo_error_rate, min_score=args.min_score)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print("pulse 失败：%s" % exc)
        return 2
    md = rep.to_markdown()
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md + "\n", encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(
                json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    if args.gate and rep.status != "ready":
        return 1
    return 0


def _cmd_lineage(args: argparse.Namespace) -> int:
    """版本谱系审计：同一套题跑多个版本，输出 reward 曲线、配对检验与回退题。"""
    from pathlib import Path
    import json
    from .lineage import lineage_audit, lineage_markdown

    try:
        path = Path(args.manifest)
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        rep = lineage_audit(manifest, manifest_path=path, min_delta_pp=args.min_delta_pp,
                            max_cost_increase_pct=args.max_cost_increase_pct)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print("lineage 失败：%s" % exc)
        return 2
    md = lineage_markdown(rep)
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md + "\n", encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(
                json.dumps(rep, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    if args.gate and not rep["summary"]["gate_ok"]:
        return 1
    return 0


def _cmd_radar(args: argparse.Namespace) -> int:
    """GitHub 版本雷达：从公开 release 里选本周候选，再交给 lineage 真跑。"""
    import json
    import os
    from pathlib import Path
    from .radar import fetch_repo, load_snapshot, radar_audit, radar_markdown

    try:
        items = []
        catalog = None
        if args.catalog:
            catalog = json.loads(Path(args.catalog).read_text(encoding="utf-8-sig"))
            raw_items = catalog.get("items") if isinstance(catalog, dict) else catalog
            if not isinstance(raw_items, list):
                raise ValueError("catalog 缺少 items 列表")
            items.extend(raw_items)
        if args.repos:
            for spec in str(args.repos).split(","):
                repo = spec.strip()
                if repo:
                    items.append({"repo": repo})
        if not items:
            print("radar 需要 --catalog 或 --repos")
            return 2
        cache = Path(args.cache_dir)
        datasets = {}
        token = os.environ.get("GITHUB_TOKEN")
        for item in items:
            repo = item.get("repo") if isinstance(item, dict) else None
            if not repo:
                continue
            snap = load_snapshot(repo, cache)
            if args.fetch or snap is None:
                try:
                    fetch_repo(repo, cache, token=token, force=args.fetch)
                    snap = load_snapshot(repo, cache)
                except Exception as exc:  # 网络/限流：留到报告 errors 里，不在这里假装成功
                    print("提示：抓取 %s 失败：%s" % (repo, exc), file=sys.stderr)
            if snap is not None:
                datasets[repo] = snap
        week_start = args.week_start or (catalog.get("week_start") if isinstance(catalog, dict) else None)
        rep = radar_audit(items, datasets, week_start=week_start,
                          max_versions=args.max_versions, min_readiness=args.min_readiness)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print("radar 失败：%s" % exc)
        return 2
    md = radar_markdown(rep)
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md, encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    if args.gate and not rep["summary"]["gate_ok"]:
        return 1
    return 0


def _cmd_quality(args: argparse.Namespace) -> int:
    from .quality import main as qmain

    argv = []
    for p in args.path or []:
        argv += ["--path", p]
    if args.md:
        argv += ["--md", args.md]
    if args.json:
        argv += ["--json", args.json]
    if args.strict:
        argv.append("--strict")
    return qmain(argv)


def _add_agent_cmds(sub: Any) -> None:
    """智能体本体相关：自然语言入口、配置、列举、工作台。"""
    r = sub.add_parser("run", help="自然语言驱动：一句话跑评测（比较/压测/切片/套件/诊断/列表）")
    r.add_argument("utterance", help="自然语言指令，如「帮我比较 langgraph 和 llamaindex」")
    r.add_argument("--local-model", default=None, help="本地意图识别基座模型目录（可选）")
    r.add_argument("--local-adapter", default=None, help="LoRA 适配器目录（可选）")
    r.add_argument("--device", default="auto", help="auto/xpu/cuda/cpu")
    r.add_argument("--provider", default=None)
    r.add_argument("--model", default=None)
    cloud_g = r.add_mutually_exclusive_group()
    cloud_g.add_argument("--use-cloud", action="store_true",
                         help="强制云端大模型深度意图推理（默认即云端优先，带熔断兜底）")
    cloud_g.add_argument("--local-only", action="store_true",
                         help="强制本地启发式，零延迟不联网（离线/测试用）")
    r.add_argument("--questions", default=None, help="题集文件（每行一题，compare/press 用）")
    r.add_argument("--qps", type=float, default=None)
    r.add_argument("--duration", type=float, default=None)
    r.set_defaults(func=_cmd_run)

    c = sub.add_parser("configure", help="持久化排错云端点（配一次全局生效）")
    c.add_argument("--base-url")
    c.add_argument("--api-key")
    c.add_argument("--model")
    c.add_argument("--provider", choices=sorted(BUILTIN_ENDPOINTS),
                   default=DEFAULT_PROVIDER)
    c.add_argument("--from-env", action="store_true",
                   help="从通用 key 环境变量导入并持久化（不手动传 key）")
    c.set_defaults(func=_cmd_configure)

    co = sub.add_parser("cost", help="估算单次模型调用成本（缓存命中价 / 长上下文阶梯价）")
    co.add_argument("--model", default="gpt-6.3-astra", help="模型名（默认 gpt-6.3-astra）")
    co.add_argument("--input", type=int, default=0, help="输入 token 数")
    co.add_argument("--output", type=int, default=0, help="输出 token 数")
    co.add_argument("--cached", type=int, default=0, help="输入中命中缓存的 token 数")
    co.add_argument("--peak", action="store_true", help="按高峰时段价（×2）估算")
    co.add_argument("--list-models", action="store_true", dest="list_models",
                    help="列出内置模型价表后退出")
    co.set_defaults(func=_cmd_cost)

    d = sub.add_parser("diagnose-config", help="查看当前排错配置解析结果")
    d.set_defaults(func=_cmd_diag_config)

    l = sub.add_parser("list", help="列出套件或适配器")
    l.add_argument("what", choices=["suites", "agents"])
    l.set_defaults(func=_cmd_list)

    s = sub.add_parser("serve", help="启动本地工作台（A-Lang Studio）")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    s.set_defaults(func=_cmd_serve)


def _add_model_cmds(sub: Any) -> None:
    """小模型相关：意图识别评测、数据标注、生成代码可执行性验证。"""
    ei = sub.add_parser("eval-intent", help="用本地小模型评测意图识别（数据集指标）")
    ei.add_argument("--dataset", required=True, help="标注数据集 JSONL（含 text/label）")
    ei.add_argument("--model", required=True, help="基座模型目录（如 Qwen3-0.6B）")
    ei.add_argument("--adapter", default=None, help="LoRA 适配器目录（可选）")
    ei.add_argument("--device", default="auto", help="auto/xpu/cuda/cpu")
    ei.set_defaults(func=_cmd_eval_intent)

    li = sub.add_parser("label-intents", help="用大模型给指令打意图标签（数据标注）")
    li.add_argument("--text", nargs="+", required=True, help="待标注的指令（可多条）")
    li.add_argument("--model", default=None, help="标注用大模型（默认 deepseek-v4-pro）")
    li.set_defaults(func=_cmd_label_intents)

    vc = sub.add_parser("verify-code", help="验证代码可执行性（真跑一遍）")
    vc.add_argument("--code", default=None, help="代码文本")
    vc.add_argument("--file", default=None, help="代码文件路径")
    vc.set_defaults(func=_cmd_verify_code)


def _add_leaderboard_parser(sub: Any) -> None:
    lb = sub.add_parser("leaderboard", help="多智能体同题跑分排行榜")
    lb.add_argument("--target", action="append", required=True,
                    help="参赛者：http(s):// ALP 服务 / mock / 适配器名（可重复，至少 2 个）")
    lb.add_argument("--label", action="append", default=None,
                    help="显示名（与 --target 顺序对应）")
    lb.add_argument("--questions", default=None, help="题集文件（每行一题；默认内置 5 题）")
    lb.add_argument("--expect", default=None,
                    help='全局断言 JSON，如 {"decision":"ANSWER","no_error":true}')
    lb.add_argument("--preset", default=None,
                    help="用内置强断言预设替代 --expect：qa_grounded / qa_cited / tool_flow / structure_only")
    lb.add_argument("--qps", type=float, default=20.0, help="目标 QPS（必须 > 0）")
    lb.add_argument("--duration", type=float, default=3.0, help="限速时长（秒）")
    lb.add_argument("--concurrency", type=int, default=1)
    lb.add_argument("--out", default=None, help="导出 HTML 榜（.html）")
    lb.add_argument("--json", default=None, help="导出机器可读结果（.json）")
    lb.add_argument("--junit", default=None, metavar="PATH",
                    help="导出 JUnit XML（一位参赛者一个 testcase）")
    lb.add_argument("--pass-only", action="store_true", dest="pass_only",
                    help="再打一张 pass-only 榜（S=100p，无 20 点常数与相对延迟项）")
    lb.set_defaults(func=_cmd_leaderboard)


def _add_eval_parser(sub: Any) -> None:
    ev = sub.add_parser("eval", help="跑一个评测套件（无需外置评测中心）")
    ev.add_argument("--suite", required=True, help="套件 id 或 suite.json 路径")
    ev.add_argument("--agent", default="mock", help="mock / http(s)://ALP 端点 / 适配器名")
    ev.add_argument("--out", default="runs", help="结果目录")
    ev.add_argument("--repeat", type=int, default=1, help="每条用例重复次数（测稳定性）")
    ev.add_argument("--tag", action="append", default=None, help="只跑指定标签")
    ev.add_argument("--limit", type=int, default=None)
    ev.add_argument("--junit", default=None, metavar="PATH",
                    help="额外把 JUnit XML 写到固定路径（CI 用；默认只落在 --out/run_id 下）")
    ev.add_argument("--diff", default=None, metavar="BASE.json",
                    help="与基线 result.json 对比；有回归退出码 5，套件不同退出码 4")
    ev.add_argument("--diff-out", default=None, metavar="PATH", help="回归对比 markdown 的落盘路径")
    ev.set_defaults(func=_cmd_eval)


def _add_diff_parser(sub: Any) -> None:
    df = sub.add_parser("diff", help="对比两次评测结果：有没有回归（不重跑）")
    df.add_argument("base", help="基线 result.json")
    df.add_argument("cand", help="候选 result.json")
    df.add_argument("--json", default=None, help="对比结果 JSON 落盘路径")
    df.add_argument("--md", default=None, help="对比结论 markdown 落盘路径")
    df.set_defaults(func=_cmd_diff)


def _add_eval_cmds(sub: Any) -> None:
    """评测与运维：排行榜、套件评测、全流程、协议、算法目录、质量体检。"""
    _add_leaderboard_parser(sub)
    _add_eval_parser(sub)
    _add_diff_parser(sub)

    pl = sub.add_parser("pipeline", help="全流程评测：大脑→工具→知识→压力→自愈→RSI")
    pl.add_argument("--agent", default="mock", help="mock / http(s)://ALP 端点")
    pl.add_argument("--qps", type=float, default=20.0)
    pl.add_argument("--duration", type=float, default=2.0)
    pl.add_argument("--concurrency", type=int, default=2)
    pl.add_argument("--rounds", type=int, default=8, help="RSI 搜索轮数")
    pl.add_argument("--stage", action="append", default=None,
                    help="只跑指定环节（可重复：brain/hands/knowledge/harness/healing/rsi）")
    pl.add_argument("--out", default="reports/pipeline")
    pl.add_argument("--expect", default=None,
                    help='压测段断言 JSON；默认 {"no_error":true}（只判没报错，相当于 L1）')
    pl.add_argument("--require-level", default=None, metavar="L0..L5",
                    help="断言阶梯门禁：低于这一级退出码 1（配 --expect 使用）")
    pl.add_argument("--ladder-audit", action="store_true",
                    help="门禁时附带该级的变异体审计证据（MS/Det/RV，约 5 秒）")
    pl.add_argument("--cap-score", action="store_true", dest="cap_score",
                    help="总分按断言强度封顶（weak 72 / medium 88 / none 55），与排行榜同口径")
    pl.add_argument("--junit", default=None, metavar="PATH",
                    help="导出 JUnit XML（一个阶段一个 testcase）")
    pl.set_defaults(func=_cmd_pipeline)

    alp = sub.add_parser("alp", help="ALP 协议：参考服务 / 一致性检查 / 规范")
    alp.add_argument("action", choices=["serve", "verify", "spec"])
    alp.add_argument("--agent", default="mock", help="serve 时的被测对象：mock / URL")
    alp.add_argument("--port", type=int, default=8800)
    alp.add_argument("--name", default="alang-alp-reference")
    alp.add_argument("--endpoint", default=None, help="verify 的目标端点")
    alp.set_defaults(func=_cmd_alp)

    a2p = sub.add_parser("a2p", help="A2P 协议：长程运行状态上报（规范 / Schema / 校验 / 示例）")
    a2p.add_argument("action", choices=["spec", "schema", "validate", "demo"])
    a2p.add_argument("--input", default=None, help="validate 的输入：A2P JSON 或 JSONL")
    a2p.add_argument("--out", default=None, help="schema / demo 的输出文件")
    a2p.add_argument("--json", default=None, help="validate 的校验明细 JSON 输出路径")
    a2p.set_defaults(func=_cmd_a2p)

    ec = sub.add_parser("evalcard", help="AER 评测单：make 生成 / read 摘要 / spec 规范")
    ec.add_argument("action", choices=["make", "read", "spec"])
    ec.add_argument("--input", default=None, help="榜单 JSON（make / read 用）")
    ec.add_argument("--out", default=None, help="评测单输出 .aer.json（make 用）")
    ec.set_defaults(func=_cmd_evalcard)

    ag = sub.add_parser("algos", help="算法目录：列举 / 讲解 / 横向对比")
    ag.add_argument("--category", default=None)
    ag.add_argument("--describe", default=None)
    ag.add_argument("--bench", action="store_true", help="跑一次检索算法对比")
    ag.set_defaults(func=_cmd_algos)

    asrt = sub.add_parser("assertions", help="断言强度：查看预设 / 评估一套断言能否支撑质量结论")
    asrt.add_argument("--preset", default=None,
                      help="打印某个预设的 JSON（qa_grounded / qa_cited / tool_flow / structure_only）")
    asrt.add_argument("--expect", default=None, help="评估这串断言 JSON 的强度")
    asrt.add_argument("--suite", default=None,
                      help="直接从 suite.json 生成元评测断言（不手抄 expect），"
                           "按最弱用例给出整体档位")
    asrt.set_defaults(func=_cmd_assertions)

    vf = sub.add_parser("verify", help="断言阶梯：L0-L5 映射与变异审计（MS/Det/RV）")
    vf.add_argument("--expect", default=None, help="把这串断言 JSON 映射到 L0-L5")
    vf.add_argument("--reps", type=int, default=20, help="审计重复次数（默认 20）")
    vf.add_argument("--json", default=None, help="把审计结果写成 JSON")
    vf.set_defaults(func=_cmd_verify)

    q = sub.add_parser("quality", help="代码质量体检（AST 静态分析）")
    q.add_argument("--path", action="append", default=None)
    q.add_argument("--md", default=None)
    q.add_argument("--json", default=None)
    q.add_argument("--strict", action="store_true")
    q.set_defaults(func=_cmd_quality)
    _add_fit_cmd(sub)
    _add_cascade_cmd(sub)
    _add_pulse_cmd(sub)
    _add_lineage_cmd(sub)
    _add_radar_cmd(sub)
    _add_tune_cmd(sub)
    _add_review_cmd(sub)
    _add_observe_cmd(sub)
    _add_runtime_cmd(sub)
    _add_gamedev_cmd(sub)
    _add_horizon_cmd(sub)
    _add_judge_audit_cmd(sub)


def _add_judge_audit_cmd(sub: Any) -> None:
    """判官可靠性审计（LLM-as-Judge 位置偏见 / 自我偏好 / 一致性 / 重复稳定性）。"""
    ja = sub.add_parser("judge-audit", help="判官可靠性审计：位置偏见、自我偏好、判官一致性、重复翻转率")
    ja.add_argument("--input", default=None, help="判官记录 JSON（数组或 {cases:[...]}）")
    ja.add_argument("--demo", action="store_true", help="用内置合成演示数据")
    ja.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    ja.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    ja.add_argument("--strict", action="store_true", help="verdict 不是 pass 时返回非零")
    ja.set_defaults(func=_cmd_judge_audit)


def _cmd_judge_audit(args: argparse.Namespace) -> int:
    from .judge_audit import main as jamain

    argv = []
    if args.input:
        argv += ["--input", args.input]
    if args.demo:
        argv.append("--demo")
    if args.md:
        argv += ["--md", args.md]
    if args.json:
        argv += ["--json", args.json]
    if args.strict:
        argv.append("--strict")
    return jamain(argv)


def _review_listing(kind: str) -> int:
    from .architect import list_domains, list_eval_axes, list_patterns

    if kind == "domains":
        for d in list_domains():
            print("%-20s %-16s 首选架构=%-12s 指标：%s"
                  % (d["key"], d["name"], d["preferred"], " / ".join(d["kpis"][:3])))
        print("\n共 %d 个领域。用 --list patterns 看架构，--list axes 看评测维度。" % len(list_domains()))
        return 0
    if kind == "patterns":
        for p in list_patterns():
            print("%-13s %-14s 可控性=%-6s 成本=%d/5  %s"
                  % (p["key"], p["name"], p["control"], p["cost"], p["summary"]))
        print("\n共 %d 种架构。" % len(list_patterns()))
        return 0
    if kind == "lessons":
        from .lessons import list_lessons

        for x in list_lessons():
            print("%-24s %-4s %-4s %s" % (x["key"], x["priority"], x["layer"], x["title"]))
            print("              来源：%s" % x["source"])
        print("\n共 %d 条真实踩坑案例；用 --symptoms 或画像描述里的关键词匹配。"
              % len(list_lessons()))
        return 0
    if kind == "layers":
        from .lessons import list_rule_layers

        for x in list_rule_layers():
            print("%-12s %-14s 归属=%s" % (x["key"], x["name"], x["owner"]))
            print("              问题：%s" % x["question"])
            print("              例：%s" % " / ".join(x["examples"]))
            print("              反模式：%s" % x["anti_pattern"])
        print("\n共 %d 层规则/模型分工。" % len(list_rule_layers()))
        return 0
    for a in list_eval_axes():
        print("%-13s %-10s %s" % (a["key"], a["name"], a["question"]))
        print("              指标：%s" % " / ".join(a["metrics"]))
        print("              工具：%s" % a["alang_tool"])
    print("\n共 %d 个评测维度。" % len(list_eval_axes()))
    return 0


def _review_data(args: argparse.Namespace) -> dict[str, Any]:
    from pathlib import Path
    import json
    from .architect import PRESETS

    data: dict[str, Any] = {}
    if args.preset:
        data.update(PRESETS[args.preset])
    if args.profile:
        data.update(json.loads(Path(args.profile).read_text(encoding="utf-8")))
    flags = {"name": args.name, "domain": args.domain, "pattern": args.pattern,
             "purpose": args.purpose, "tool_count": args.tools,
             "agent_count": args.agents, "deterministic_checks": args.checks,
             "users": args.users, "stage": args.stage,
             "business_model": args.business_model,
             "latency_budget_ms": args.latency_budget,
             "has_kb": args.kb, "has_memory": args.memory, "has_hitl": args.hitl,
             "symptoms": args.symptoms, "rule_count": args.rules}
    data.update({k: v for k, v in flags.items() if v is not None})
    return data


def _cmd_review(args: argparse.Namespace) -> int:
    from pathlib import Path
    import json
    from .architect import build_profile, review_agent

    if args.list:
        return _review_listing(args.list)
    try:
        data = _review_data(args)
    except (OSError, ValueError) as exc:
        print("读取画像失败：%s" % exc)
        return 2
    if not data:
        print("请给出画像：--preset fin_multiagent / --profile profile.json / "
              "--domain finance_verify --pattern workflow --purpose ...")
        print("可用预设：fin_multiagent（财报核验多智能体）、fin_workflow、"
              "research_team（研究专家团）、support_bot（客服）、fin_drift_case（踩坑版）")
        print("也可先 --list domains / patterns / axes / lessons / layers 浏览内置知识库。")
        return 2
    try:
        rep = review_agent(build_profile(data))
    except (TypeError, ValueError) as exc:
        print("评审失败：%s" % exc)
        return 2
    md = rep.to_markdown()
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md + "\n", encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(
                json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    return 0


def _add_review_cmd(sub: Any) -> None:
    """架构与产品评审子命令（单独成函数，控制 _add_eval_cmds 长度）。"""
    rv = sub.add_parser("review", help="智能体架构与产品评审：13 领域 × 9 架构 → 技术/产品建议")
    rv.add_argument("--list", choices=["domains", "patterns", "axes", "lessons", "layers"],
                    default=None, help="浏览内置知识库：领域 / 架构 / 评测维度 / 踩坑案例 / 规则分层")
    rv.add_argument("--preset", choices=["fin_multiagent", "fin_workflow",
                                         "research_team", "support_bot", "fin_drift_case"],
                    default=None)
    rv.add_argument("--profile", default=None, help="画像 JSON 文件")
    rv.add_argument("--name", default=None)
    rv.add_argument("--domain", default=None, help="领域 key（见 --list domains）")
    rv.add_argument("--pattern", default=None, help="当前架构 key（见 --list patterns）")
    rv.add_argument("--purpose", default=None, help="一句话：帮谁解决什么问题")
    rv.add_argument("--tools", type=int, default=None, help="工具数量")
    rv.add_argument("--agents", type=int, default=None, help="智能体数量（多体时 >1）")
    rv.add_argument("--checks", type=int, default=None, help="确定性校验/复算节点数")
    rv.add_argument("--kb", action="store_true", default=None, help="有知识库")
    rv.add_argument("--memory", action="store_true", default=None, help="有长期记忆")
    rv.add_argument("--hitl", action="store_true", default=None, help="有人工复核入口")
    rv.add_argument("--users", default=None, help="目标用户")
    rv.add_argument("--stage", default=None, help="idea / mvp / growth / scale")
    rv.add_argument("--business-model", default=None, help="收费方式")
    rv.add_argument("--latency-budget", type=int, default=None, help="时延预算 ms")
    rv.add_argument("--symptoms", default=None,
                    help="已踩过的坑/症状，逗号分隔（如「职责漂移,规则太多」），用于匹配踩坑案例")
    rv.add_argument("--rules", type=int, default=None, help="手写确定性规则条数（>=30 提示规则过载）")
    rv.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    rv.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    rv.set_defaults(func=_cmd_review)


def _cmd_horizon(args: argparse.Namespace) -> int:
    from pathlib import Path
    import json
    from .horizon import HorizonRequirement, evaluate_horizon, horizon_demo

    if args.demo:
        data = horizon_demo()
    elif not args.input:
        print("请给出长程结果文件：--input horizon.json，或加 --demo 看演示样例。")
        return 2
    else:
        data = args.input
    try:
        req = HorizonRequirement(
            min_pass_rate=args.min_pass_rate,
            min_interrupt_recovery_rate=args.min_interrupt_recovery,
            min_state_retention_rate=args.min_state_retention,
            max_avg_recovery_attempts=args.max_avg_recovery_attempts,
            max_stalled_rate=args.max_stalled_rate,
        )
        rep = evaluate_horizon(data, req)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print("读取或评估长程结果失败：%s" % exc)
        return 2
    md = rep.to_markdown()
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md + "\n", encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(
                json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    if args.gate and not rep.eligible:
        return 1
    return 0


def _cmd_observe(args: argparse.Namespace) -> int:
    from pathlib import Path
    import json
    from .observe import demo_trace, observe

    if args.demo:
        rep = observe(demo_trace(), name=args.name or "演示样例（慢检索 + 工具重复 + 限流）",
                      slo_p95_ms=args.slo_p95_ms or 0.0,
                      slo_error_rate=args.slo_error_rate or 0.0,
                      top=args.top, loop_threshold=args.loop_threshold)
    elif not args.trace:
        print("请给出 trace 文件：--trace spans.jsonl（JSONL / JSON 数组 / OTLP / OpenAI Agents SDK / LangGraph / smolagents / Google ADK），"
              "或加 --demo 直接看演示样例。")
        return 2
    else:
        try:
            rep = observe(args.trace, name=args.name or Path(args.trace).stem,
                          slo_p95_ms=args.slo_p95_ms or 0.0,
                          slo_error_rate=args.slo_error_rate or 0.0,
                          top=args.top, loop_threshold=args.loop_threshold,
                          trace_format=getattr(args, "trace_format", "auto"))
        except (OSError, ValueError, TypeError) as exc:
            print("读取 trace 失败：%s" % exc)
            return 2
    md = rep.to_markdown()
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md + "\n", encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(
                json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    return 0


def _add_observe_cmd(sub: Any) -> None:
    """可观测性体检子命令（单独成函数，控制 _add_eval_cmds 长度）。"""
    from .trace_adapters import TRACE_FORMATS as _TRACE_FORMATS
    ob = sub.add_parser("observe",
                        help="可观测性体检：trace → 慢在哪/错在哪/成本去向/成熟度评分")
    ob.add_argument("--trace", default=None,
                    help="trace 文件：JSONL / JSON 数组 / OTLP / OpenAI Agents SDK / "
                         "LangGraph / smolagents / Google ADK")
    ob.add_argument("--trace-format", default="auto",
                    choices=list(_TRACE_FORMATS),
                    help="trace 格式（默认 auto 自动识别）")
    ob.add_argument("--demo", action="store_true", help="用内置演示 trace 直接看报告")
    ob.add_argument("--name", default=None, help="报告标题 / 批次名")
    ob.add_argument("--top", type=int, default=5, help="失败聚类/根因/最慢显示条数（默认 5）")
    ob.add_argument("--loop-threshold", type=int, default=4,
                    help="同一 trace 内同名 span 重复多少次算循环告警（默认 4）")
    ob.add_argument("--slo-p95-ms", type=float, default=0.0, help="P95 延迟目标 ms")
    ob.add_argument("--slo-error-rate", type=float, default=0.0,
                    help="错误 trace 率目标（0~1），超过即 SLO 不达标")
    ob.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    ob.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    ob.set_defaults(func=_cmd_observe)


def _cmd_runtime(args: argparse.Namespace) -> int:
    import json
    from pathlib import Path
    from .runtime import runtime_audit

    if not args.input:
        print("请给出运行时自评卡：--input <scorecard.jsonl 或目录>（支持 alang_runtime_v1）。")
        return 2
    try:
        rep = runtime_audit(args.input, trace_dir=args.trace_dir, pattern=args.pattern,
                            name=args.name or Path(args.input).name)
    except (OSError, ValueError, TypeError) as exc:
        print("读取自评卡失败：%s" % exc)
        return 2
    md = rep.to_markdown()
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md + "\n", encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(
                json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    return 1 if args.strict and not rep.strict_ok else 0


def _add_runtime_cmd(sub: Any) -> None:
    """运行时自评卡审计子命令：把赛内零模型 scorecard 接回 A-Lang 场外证据链。"""
    rt = sub.add_parser("runtime",
                        help="运行时自评卡审计：alang_runtime_v1 完成度/成本/findings 与 trace 一一对应")
    rt.add_argument("--input", default=None,
                    help="scorecard JSONL 文件或目录（目录默认读 *.alang_runtime.jsonl / alang_runtime.jsonl）")
    rt.add_argument("--trace-dir", default=None,
                    help="可选：trace 目录，检查每条 trace 是否有对应 scorecard（缺卡/孤儿卡）")
    rt.add_argument("--pattern", default="*.alang_runtime.jsonl",
                    help="目录扫描模式（默认 *.alang_runtime.jsonl）")
    rt.add_argument("--name", default=None, help="报告标题 / 批次名")
    rt.add_argument("--strict", action="store_true",
                    help="坏记录/重复 task_id/缺卡/孤儿卡时退出码 1（CI 门禁）")
    rt.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    rt.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    rt.set_defaults(func=_cmd_runtime)


def _cmd_gamedev(args: argparse.Namespace) -> int:
    import json
    from pathlib import Path
    from .gamedev import gamedev_audit

    if not args.input:
        print("请给出游戏开发迭代记录：--input <gamedev.jsonl 或目录>（支持 alang_gamedev_v1）。")
        return 2
    try:
        rep = gamedev_audit(args.input, pattern=args.pattern,
                            name=args.name or Path(args.input).name)
    except (OSError, ValueError, TypeError) as exc:
        print("读取游戏迭代记录失败：%s" % exc)
        return 2
    md = rep.to_markdown()
    print(md)
    try:
        if args.md:
            Path(args.md).write_text(md, encoding="utf-8", newline="\n")
        if args.json:
            Path(args.json).write_text(
                json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="\n")
    except OSError as exc:
        print("写入报告失败：%s" % exc)
        return 2
    return 1 if args.strict and not rep.strict_ok else 0


def _add_gamedev_cmd(sub: Any) -> None:
    """游戏开发循环体检子命令：门禁完成度、flaky/回归、成本与下一轮 hint。"""
    gd = sub.add_parser("gamedev",
                        help="游戏开发循环体检：alang_gamedev_v1 门禁完成度/flaky/回归/成本")
    gd.add_argument("--input", default=None,
                    help="记录文件或目录（目录默认读 *.alang_gamedev.jsonl / alang_gamedev.jsonl）")
    gd.add_argument("--pattern", default="*.alang_gamedev.jsonl",
                    help="目录扫描模式（默认 *.alang_gamedev.jsonl）")
    gd.add_argument("--name", default=None, help="报告标题 / 批次名")
    gd.add_argument("--strict", action="store_true",
                    help="坏记录/重复轮次/任一 fail 或 pass_with_caveat 时退出码 1（CI 门禁）")
    gd.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    gd.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    gd.set_defaults(func=_cmd_gamedev)


def _add_horizon_cmd(sub: Any) -> None:
    """长程 Agent 可靠性体检（中断恢复/状态保持/恢复尝试次数/卡死率）。"""
    hz = sub.add_parser("horizon", help="长程 Agent 可靠性体检：中断恢复、跨轮状态保持、恢复尝试次数")
    hz.add_argument("--input", default=None,
                    help="长程运行结果 JSON / JSONL（支持 A2P a2p/1 状态报告自动识别，也支持 cases/runs/results 数组）")
    hz.add_argument("--demo", action="store_true", help="用内置演示数据直接看报告")
    hz.add_argument("--min-pass-rate", type=float, default=0.90, help="最低任务完成率（默认 0.90）")
    hz.add_argument("--min-interrupt-recovery", type=float, default=0.80,
                    help="最低中断后恢复率（默认 0.80）")
    hz.add_argument("--min-state-retention", type=float, default=0.90,
                    help="最低跨轮状态保持率（默认 0.90）")
    hz.add_argument("--max-avg-recovery-attempts", type=float, default=3.0,
                    help="平均恢复尝试次数上限（默认 3.0）")
    hz.add_argument("--max-stalled-rate", type=float, default=0.05,
                    help="最高卡死率（默认 0.05）")
    hz.add_argument("--gate", action="store_true", help="未过门禁时退出码 1（CI 门禁）")
    hz.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    hz.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    hz.set_defaults(func=_cmd_horizon)


def _add_fit_cmd(sub: Any) -> None:
    """够用线选型子命令（中上等模型：过线 + 成功成本 + pass^k）。"""
    ft = sub.add_parser("fit", help="够用线选型：多配置同题实测，选过线且单次成功成本最低的")
    ft.add_argument("--demo", action="store_true", help="跑合成演示（非真实模型跑分）")
    ft.add_argument("--target", action="append", default=None,
                    help="被测配置（可重复）：mock / http(s)://ALP / 适配器；配置名用 --label")
    ft.add_argument("--config", default=None,
                    help="多模型 API 配置 JSON（targets 数组；密钥用 key_env 环境变量名，不接受明文）")
    ft.add_argument("--label", action="append", default=None,
                    help="配置显示名（可重复，与 --target 一一对应）")
    ft.add_argument("--suite", default=None, help="suite.json（推荐，逐题 expect 断言）")
    ft.add_argument("--questions", default=None, help="题集文件（每行一题；需配 --expect 全局断言）")
    ft.add_argument("--expect", default=None, help="全局断言 JSON，例如 '{\"contains\":\"OK\"}'")
    ft.add_argument("--repeat", type=int, default=3, help="每题重复次数（默认 3，用来看 pass^k）")
    ft.add_argument("--min-pass-rate", type=float, default=0.90, help="最低单次通过率（默认 0.90）")
    ft.add_argument("--min-pass-all-rate", type=float, default=None,
                    help="最低全次通过率 pass^k（可选，生产建议设 0.80+）")
    ft.add_argument("--max-error-rate", type=float, default=0.05, help="最高错误率（默认 0.05）")
    ft.add_argument("--max-p95-ms", type=float, default=None, help="最高 P95 延迟 ms（可选）")
    ft.add_argument("--max-cost-per-success", type=float, default=None,
                    help="单次成功成本上限（总成本 / 通过次数，可选）")
    ft.add_argument("--max-monthly-cost", type=float, default=None,
                    help="月成本上限（需要 --volume，可选）")
    ft.add_argument("--volume", type=float, default=None, help="月请求量，用于估算月成本与节省")
    ft.add_argument("--baseline", default=None, help="参考配置名（缺省取通过率最高者）")
    ft.add_argument("--gate", action="store_true", help="没有配置过线时退出码 1（CI 门禁）")
    ft.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    ft.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    ft.set_defaults(func=_cmd_fit)


def _add_cascade_cmd(sub: Any) -> None:
    """级联组合子命令：读 fit.json 证据，枚举多模型接力方案。"""
    cs = sub.add_parser(
        "cascade",
        help="级联组合：把 fit 证据编译成多模型接力方案（理想校验器估算）")
    cs.add_argument("--fit", required=True, help="带逐题证据的 fit.json（由当前版本 alang fit 生成）")
    cs.add_argument("--max-stages", type=int, default=3, help="最多几棒（默认 3；1=只看单模型）")
    cs.add_argument("--top", type=int, default=8, help="候选表最多保留方案数（默认 8）")
    cs.add_argument("--gate", action="store_true", help="没有可行方案时退出码 1（CI 门禁）")
    cs.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    cs.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    cs.set_defaults(func=_cmd_cascade)


def _add_pulse_cmd(sub: Any) -> None:
    """全链路体检子命令：六维证据 → 一张放行单。"""
    pu = sub.add_parser(
        "pulse",
        help="全链路体检：可观测性 × 成本价格 × 质量 × 满意度 × 可复用 × 安全")
    pu.add_argument("--trace", default=None, help="trace 文件：JSONL 或 JSON 数组（同 observe）")
    pu.add_argument("--fit", default=None, help="fit.json（由 alang fit --json 生成）")
    pu.add_argument("--cascade", default=None, help="cascade.json（由 alang cascade --json 生成）")
    pu.add_argument("--feedback", default=None,
                    help="用户反馈 JSON：{\"items\":[{\"rating\":1-5,\"resolved\":true,\"tags\":[...]}]}")
    pu.add_argument("--manifest", default=None,
                    help="智能体清单 JSON：版本、模型、提示词、套件、工具、知识、护栏、文档、测试")
    pu.add_argument("--safety", default=None,
                    help="安全评测 JSON：{\"pass_rate\":0.96,\"n_cases\":50}（也可写在 manifest.safety.eval）")
    pu.add_argument("--name", default=None, help="报告标题 / 智能体名称")
    pu.add_argument("--slo-p95-ms", type=float, default=0.0, help="trace 的 P95 延迟目标 ms（可选）")
    pu.add_argument("--slo-error-rate", type=float, default=0.0, help="trace 的错误率目标 0~1（可选）")
    pu.add_argument("--min-score", type=float, default=70.0, help="放行综合分门槛（默认 70）")
    pu.add_argument("--demo", action="store_true", help="用内置合成数据看六维报告")
    pu.add_argument("--gate", action="store_true",
                    help="不是「可放行」时退出码 1（P0 硬伤 / 证据不足 / 分数未达标 / 有维度 <60）")
    pu.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    pu.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    pu.set_defaults(func=_cmd_pulse)


def _add_lineage_cmd(sub: Any) -> None:
    """版本谱系审计子命令：版本序列 → reward 曲线 + 配对检验 + 回退门禁。"""
    ln = sub.add_parser(
        "lineage",
        help="版本谱系审计：同一套题纵向重跑多个版本，看优化有没有真的发生")
    ln.add_argument("manifest", help="lineage manifest JSON：agent/model/suite_file/versions")
    ln.add_argument("--min-delta-pp", type=float, default=0.0,
                    help="允许的最新版本相对最早版本的通过率回退（百分点，默认 0 = 不许回退）")
    ln.add_argument("--max-cost-increase-pct", type=float, default=None,
                    help="允许的最新版本相对最早版本的平均单次成本涨幅（%%，推荐 10）；给了才按成本卡门禁")
    ln.add_argument("--gate", action="store_true",
                    help="最新版本通过率回退或出现题级回退时退出码 1（CI 门禁）")
    ln.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    ln.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    ln.set_defaults(func=_cmd_lineage)


def _add_radar_cmd(sub: Any) -> None:
    """GitHub 版本雷达子命令：从公开 release 选靶，输出一周选题卡。"""
    rd = sub.add_parser(
        "radar",
        help="GitHub 版本雷达：找有多个可比版本的项目，生成一周 Lineage 选题排期")
    rd.add_argument("--catalog", default=None, help="选题目录 JSON：items 含 repo/day_index/hook/versions")
    rd.add_argument("--repos", default=None, help="逗号分隔的 GitHub 仓库（如 owner/a,owner/b），可替代 catalog")
    rd.add_argument("--cache-dir", default=".alang-radar-cache", help="GitHub 快照缓存目录（默认 .alang-radar-cache）")
    rd.add_argument("--fetch", action="store_true", help="强制重新抓取 GitHub 快照（默认有缓存就复用）")
    rd.add_argument("--week-start", default=None, help="周一日期 YYYY-MM-DD（默认取 catalog 的 week_start）")
    rd.add_argument("--max-versions", type=int, default=3, help="每个项目自动挑几个版本（默认 3）")
    rd.add_argument("--min-readiness", type=float, default=60.0, help="可做谱系审计指数下限（默认 60）")
    rd.add_argument("--gate", action="store_true", help="排期不足或低于门槛时退出码 1")
    rd.add_argument("--md", default=None, help="把 Markdown 选题卡写入该文件")
    rd.add_argument("--json", default=None, help="把结构化排期写入该 JSON 文件")
    rd.set_defaults(func=_cmd_radar)


def _add_tune_cmd(sub: Any) -> None:
    """知识库调参扫描子命令（与评测命令同组，单独成函数控制 _add_eval_cmds 长度）。"""
    tn = sub.add_parser("tune", help="知识库调参扫描：切片方式 × 向量维度 → 可执行优化建议")
    tn.add_argument("--docs", default=None, help="语料文件（缺省用内置 KB_DOCS）")
    tn.add_argument("--queries", default=None,
                    help="查询集文件（JSON 列表 / JSONL / 每行「问题\\t标准片段」，缺省用内置 KB_QUERIES）")
    tn.add_argument("--strategies", default="fixed,recursive,sentence",
                    help="逗号分隔切片策略：fixed,recursive,sentence,parent_child,ontology")
    tn.add_argument("--sizes", default="128,256,512", help="逗号分隔块大小候选")
    tn.add_argument("--dims", default="32,64,128,256,512", help="逗号分隔向量维度候选")
    tn.add_argument("--k", type=int, default=3, help="检索 top_k（默认 3）")
    tn.add_argument("--repeats", type=int, default=3, help="向量维度扫描每查询重复次数（默认 3）")
    tn.add_argument("--md", default=None, help="把 Markdown 报告写入该文件")
    tn.add_argument("--json", default=None, help="把结构化结果写入该 JSON 文件")
    tn.set_defaults(func=_cmd_tune)


def build_parser() -> Any:
    """构造完整命令行解析器（按用途分三组注册，便于扩展与阅读）。"""
    p = argparse.ArgumentParser(prog="alang", description="A语言（Agent DSL）命令行")
    # pip 装的包最常被问的第一个问题就是「这是哪一版」。没有 --version 时
    # argparse 会把它当未知参数、打一屏 usage 再退 2，用户只能去翻 site-packages。
    p.add_argument("-V", "--version", action="version",
                   version="alang %s（alang-dsl）" % _ver())
    sub = p.add_subparsers(dest="cmd")
    _add_agent_cmds(sub)
    _add_model_cmds(sub)
    _add_eval_cmds(sub)
    return p


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

