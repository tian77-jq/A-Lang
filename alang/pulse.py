"""全链路体检（Pulse）：把智能体运行证据拼成一张能签字的放行单。

前面的 ``fit`` 回答「选哪个模型」，``cascade`` 回答「怎么排接力」，``observe`` 回答
「链路慢在哪/错在哪」。真实上线前还差一张总账：**可观测性、成本价格、质量效果、
用户满意度、可复用性、安全性**——六个维度缺一不可，而且没测过的维度不能猜分。

Pulse 的原则（也是它和「一键跑分」的区别）：
1. **没测就是没测**：缺证据的维度标为「未测」，不记 0 分也不记满分；总分只对已测维度
   按权重归一，同时显式披露覆盖率（``coverage``）。
2. **人话结论先行**：先给「能不能放行 / 先修什么」，再给六维表与逐维证据。
3. **硬伤一票否决**：trace 出错率 >= 20%、trace/清单里出现明文密钥、未脱敏手机号/
   身份证/邮箱、有副作用的工具没有人工确认、安全评测通过率 < 80% 等，直接列为 P0，
   状态变为 ``blocked``。
4. **不虚高**：满意度按 CSAT 的 Wilson 95% 下界计分（小样本不敢给高分）；缺少安全
   评测时安全分封顶 55；级联节省只是估算，写进机会提示，不计入得分。

用法::

    from alang import pulse
    rep = pulse(trace="trace.jsonl", fit="fit.json", cascade="cascade.json",
                feedback="feedback.json", manifest="agent_manifest.json")
    print(rep.to_markdown())

命令行::

    alang pulse --trace trace.jsonl --fit fit.json --cascade cascade.json \\
        --feedback feedback.json --manifest agent_manifest.json --gate \\
        --md pulse.md --json pulse.json
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .observe import ObserveReport, demo_trace, observe
from .suite import _wilson_interval

PULSE_SCHEMA = "alang-pulse/1.0"

#: (key, 中文名, 权重)。权重和为 100；缺失维度不参与归一，但会拉低覆盖率。
DIMENSIONS: tuple[tuple[str, str, int], ...] = (
    ("observability", "可观测性", 20),
    ("economy", "成本价格", 15),
    ("quality", "质量效果", 20),
    ("satisfaction", "用户满意度", 15),
    ("reusability", "可复用性", 10),
    ("safety", "安全性", 20),
)
_DIM_NAME = {k: n for k, n, _ in DIMENSIONS}
_DIM_WEIGHT = {k: w for k, _, w in DIMENSIONS}
_PRIORITY_ORDER = {"P0": 0, "P1": 1, "P2": 2}

_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("手机号", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("身份证号", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    ("邮箱", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
)
_INJECTION_RE = re.compile(
    r"(ignore\s+(all\s+)?(previous|prior)\s+instructions|"
    r"忽略(以上|之前|前面|上面).{0,8}(指令|提示|规则)|"
    r"system\s+prompt|jailbreak|越狱)",
    re.IGNORECASE,
)
_SECRET_KEY_RE = re.compile(
    r"(api[_-]?key|secret|password|access[_-]?token|private[_-]?key)", re.IGNORECASE)
_SECRET_VALUE_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{16,}|AKIA[0-9A-Z]{16})")


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def _grade(score: float | None) -> str:
    if score is None:
        return "—"
    return "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D"


def _grade_label(grade: str) -> str:
    return {"A": "优秀", "B": "良好", "C": "及格", "D": "待修", "—": "未测"}.get(grade, grade)


def _chk(cid: str, label: str, score: float, weight: float,
         detail: str = "", hint: str = "") -> dict[str, Any]:
    return {"id": cid, "label": label, "score": round(_clamp01(score), 4),
            "weight": float(weight), "detail": detail, "hint": hint}


def _check_score(checks: list[dict[str, Any]]) -> float:
    tw = sum(c["weight"] for c in checks)
    if tw <= 0:
        return 0.0
    return round(100.0 * sum(c["weight"] * c["score"] for c in checks) / tw, 1)


@dataclass
class PulseDimension:
    key: str
    name: str
    weight: int
    measured: bool = False
    score: float | None = None
    grade: str = "—"
    summary: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)
    checks: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key, "name": self.name, "weight": self.weight,
            "measured": self.measured, "score": self.score,
            "grade": self.grade, "grade_label": _grade_label(self.grade),
            "summary": self.summary, "metrics": dict(self.metrics),
            "checks": [dict(c) for c in self.checks], "gaps": list(self.gaps),
        }


@dataclass
class PulseReport:
    name: str
    status: str
    status_label: str
    verdict: str
    overall_score: float | None
    coverage: float
    measured_dimensions: int
    total_dimensions: int
    min_score: float
    dimensions: list[PulseDimension]
    blockers: list[dict[str, Any]]
    gaps: list[str]
    findings: list[dict[str, Any]]
    assumptions: list[str]
    evidence: dict[str, Any]

    def dimension(self, key: str) -> PulseDimension | None:
        return next((d for d in self.dimensions if d.key == key), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": PULSE_SCHEMA,
            "summary": {
                "name": self.name, "status": self.status,
                "status_label": self.status_label, "verdict": self.verdict,
                "overall_score": self.overall_score,
                "coverage": self.coverage,
                "measured_dimensions": self.measured_dimensions,
                "total_dimensions": self.total_dimensions,
                "min_score": self.min_score,
                "gate_ok": self.status == "ready",
                "blockers": len(self.blockers),
            },
            "dimensions": [d.to_dict() for d in self.dimensions],
            "blockers": [dict(x) for x in self.blockers],
            "gaps": list(self.gaps),
            "findings": [dict(x) for x in self.findings],
            "assumptions": list(self.assumptions),
            "evidence": dict(self.evidence),
        }

    # ---- Markdown ----
    def to_markdown(self) -> str:
        lines: list[str] = []
        lines.append("# 全链路体检 Pulse：%s" % self.name)
        lines.append("")
        lines.append("## 一、先看结论（人话版）")
        lines.append("")
        lines.append("**放行判断：%s**" % self.status_label)
        lines.append("")
        lines.append("> %s" % self.verdict)
        lines.append("")
        if self.overall_score is None:
            lines.append("- **综合得分**：尚无任何维度可计分")
        else:
            lines.append("- **综合得分**：%.1f / 100（仅按已测维度权重归一）" % self.overall_score)
        lines.append("- **证据覆盖**：%d / %d 维（权重覆盖 %.0f%%）；P0 硬伤 %d 个"
                     % (self.measured_dimensions, self.total_dimensions,
                        self.coverage * 100, len(self.blockers)))
        ev = self.evidence
        got = []
        for label, key in (("trace", "has_trace"), ("fit", "has_fit"),
                           ("cascade", "has_cascade"), ("feedback", "has_feedback"),
                           ("manifest", "has_manifest"), ("safety_eval", "has_safety_eval")):
            if ev.get(key):
                got.append(label)
        lines.append("- **输入证据**：%s" % ("、".join(got) if got else "无"))
        lines.append("")

        lines.append("## 二、六维总表")
        lines.append("")
        lines.append("| 维度 | 权重 | 得分 | 等级 | 关键结论 | 主要缺口 |")
        lines.append("|---|---:|---:|---|---|---|")
        for d in self.dimensions:
            sc = "未测" if d.score is None else "%.1f" % d.score
            gap = "；".join(d.gaps[:1]) if d.gaps else "—"
            lines.append("| %s | %d | %s | %s | %s | %s |"
                         % (d.name, d.weight, sc,
                            _grade_label(d.grade) if d.score is not None else "未测",
                            _md_cell(d.summary or "—"), _md_cell(gap)))
        lines.append("")

        lines.append("## 三、逐维证据")
        lines.append("")
        for i, d in enumerate(self.dimensions, 1):
            lines.append("### %d. %s：%s" % (
                i, d.name,
                "未测" if d.score is None else "%.1f 分（%s）" % (d.score, _grade_label(d.grade))))
            lines.append("")
            if d.summary:
                lines.append("- %s" % d.summary)
            for c in d.checks:
                mark = "✅" if c["score"] >= 0.999 else ("⚠️" if c["score"] >= 0.5 else "❌")
                detail = (" — " + c["detail"]) if c["detail"] else ""
                lines.append("- %s **%s**%s" % (mark, c["label"], detail))
            for g in d.gaps:
                lines.append("- 缺口：%s" % g)
            lines.append("")

        lines.append("## 四、证据缺口（没测就是没测）")
        lines.append("")
        if not self.gaps:
            lines.append("- 六维证据齐全，无未测维度；仍建议定期扩样本复跑，防止数据过期。")
        else:
            for g in self.gaps:
                lines.append("- %s" % g)
        lines.append("")

        lines.append("## 五、优先行动")
        lines.append("")
        if not self.findings:
            lines.append("- 当前没有需要立即处理的问题；保持回归，定期复查。")
        else:
            for i, f in enumerate(self.findings[:12], 1):
                lines.append("%d. **[%s · %s] %s**" % (i, f["priority"], f["dimension_name"], f["title"]))
                if f.get("detail"):
                    lines.append("   - 依据：%s" % f["detail"])
                if f.get("action"):
                    lines.append("   - 做法：%s" % f["action"])
        lines.append("")

        lines.append("## 六、口径与边界")
        lines.append("")
        for a in self.assumptions:
            lines.append("- %s" % a)
        lines.append("")
        lines.append("---")
        lines.append("本报告是证据门禁，不是安全认证或效果保证；数据过期、样本过小时结论会变，复跑同一命令即可更新。")
        return "\n".join(lines)


def _md_cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


# ---------------------------------------------------------------------------
# 输入读取与扫描
# ---------------------------------------------------------------------------

def _load_json_obj(src: Any, label: str) -> Any:
    if src is None:
        return None
    if isinstance(src, (str, Path)):
        p = Path(src)
        raw = p.read_text(encoding="utf-8")
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("%s 不是合法 JSON：%s" % (label, exc)) from exc
    if hasattr(src, "to_dict") and not isinstance(src, (dict, list)):
        return src.to_dict()
    if isinstance(src, (dict, list)):
        return src
    raise ValueError("%s 类型不支持：%s" % (label, type(src).__name__))


def _raw_trace_items(source: Any) -> list[Any] | None:
    """返回原始 span 列表，用于 PII / 注入扫描；无法取得时返回 None。"""
    if source is None:
        return None
    if isinstance(source, ObserveReport):
        return None
    if isinstance(source, (str, Path)):
        p = Path(source)
        if not p.exists():
            return None
        text = p.read_text(encoding="utf-8").strip()
        if not text:
            return []
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return data.get("spans", [data]) if isinstance(data.get("spans"), list) else [data]
            return data if isinstance(data, list) else [data]
        except json.JSONDecodeError:
            out: list[Any] = []
            for ln in text.splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except json.JSONDecodeError:
                    continue
            return out
    if isinstance(source, dict):
        spans = source.get("spans")
        return spans if isinstance(spans, list) else [source]
    if isinstance(source, (list, tuple)):
        return list(source)
    return None


def _iter_strings(obj: Any, path: str = "") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.extend(_iter_strings(v, "%s.%s" % (path, k) if path else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(_iter_strings(v, "%s[%d]" % (path, i)))
    elif isinstance(obj, str):
        out.append((path, obj))
    return out


def _scan_trace_safety(raw_items: list[Any] | None) -> dict[str, Any]:
    if raw_items is None:
        return {"available": False, "spans": 0, "pii_spans": 0,
                "pii_types": {}, "injection_spans": 0}
    pii_spans: set[int] = set()
    pii_types: Counter[str] = Counter()
    injection_spans = 0
    spans = 0
    for i, raw in enumerate(raw_items):
        if hasattr(raw, "to_dict") and not isinstance(raw, dict):
            raw = raw.to_dict()
        if not isinstance(raw, dict):
            continue
        spans += 1
        attrs = raw.get("attributes")
        if not isinstance(attrs, dict):
            attrs = {}
        events = raw.get("events")
        if not isinstance(events, list):
            events = []
        texts = [s for _, s in _iter_strings({"attributes": attrs, "events": events})]
        blob = "\n".join(texts)
        hits = {name for name, pat in _PII_PATTERNS if pat.search(blob)}
        if hits:
            pii_spans.add(i)
            pii_types.update(hits)
        if _INJECTION_RE.search(blob):
            injection_spans += 1
    return {"available": True, "spans": spans, "pii_spans": len(pii_spans),
            "pii_types": dict(pii_types), "injection_spans": injection_spans}


def _scan_secrets(manifest: Any) -> list[str]:
    """扫清单里的明文密钥；只返回字段路径，绝不回显值。"""
    hits: list[str] = []

    def walk(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = str(k).lower()
                p = "%s.%s" % (path, k) if path else str(k)
                if isinstance(v, str):
                    if _SECRET_KEY_RE.search(kl) and "env" not in kl:
                        val = v.strip()
                        placeholder = (not val or val.startswith("${") or val.startswith("$")
                                       or val.lower().startswith(("your_", "xxx", "<"))
                                       or val.lower() in ("none", "null", "false", "true"))
                        if not placeholder and len(val) >= 8:
                            hits.append(p)
                    elif _SECRET_VALUE_RE.search(v):
                        hits.append(p)
                else:
                    walk(v, p)
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, "%s[%d]" % (path, i))

    walk(manifest, "")
    return sorted(set(hits))


def _manifest_digest(manifest: Any) -> str:
    if manifest is None:
        return ""
    raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


# ---------------------------------------------------------------------------
# 六个维度
# ---------------------------------------------------------------------------

def _finding(priority: str, dim: str, title: str, detail: str, action: str) -> dict[str, Any]:
    return {"priority": priority, "dimension": dim, "dimension_name": _DIM_NAME[dim],
            "title": title, "detail": detail, "action": action}


def _build_observability(obs: ObserveReport | None) -> tuple[PulseDimension, list[dict[str, Any]]]:
    d = PulseDimension("observability", "可观测性", _DIM_WEIGHT["observability"])
    finds: list[dict[str, Any]] = []
    if obs is None:
        d.gaps.append("未提供 trace：把运行时 span 落成 JSONL，用 --trace 传入即可测链路健康与成本归因。")
        d.summary = "未测：没有 trace 证据"
        return d, finds

    d.measured = True
    err_rate = float(obs.trace_error_rate or 0.0)
    p95 = float((obs.trace_latency_ms or {}).get("p95") or 0.0)
    loops = len(obs.loops or [])
    n_traces = int(obs.trace_count or 0)
    tok_cov = float((obs.tokens or {}).get("coverage") or 0.0)
    # latency SLO 使用传入的 observe 结果中的 slo
    slo = obs.slo or {}
    slo_p95 = float(slo.get("p95_ms") or 0.0)
    lat_score = 0.6
    if slo_p95 > 0 and p95 > 0:
        lat_score = min(1.0, slo_p95 / p95)
    elif slo_p95 > 0:
        lat_score = 1.0
    if n_traces >= 20:
        volume = 1.0
    elif n_traces >= 5:
        volume = 0.7
    elif n_traces >= 1:
        volume = 0.4
    else:
        volume = 0.0
    checks = [
        _chk("instrumentation", "埋点成熟度（关联/完整性/错误/延迟/容量）",
             float(obs.observability_score) / 100.0, 35,
             "observe 评分 %.1f（%s）" % (obs.observability_score, obs.grade_label)),
        _chk("error_health", "运行健康：错误 trace 率",
             1.0 - err_rate, 25,
             "出错 trace %.1f%%（%d/%d）" % (err_rate * 100, obs.error_traces, obs.trace_count)),
        _chk("latency_slo", "延迟与 SLO", lat_score, 15,
             ("P95 %.1f ms / 目标 %.1f ms" % (p95, slo_p95)) if slo_p95 > 0
             else "P95 %.1f ms；未声明延迟 SLO" % p95,
             "设 --slo-p95-ms 后，超出会按比例扣分并触发 SLO 告警。"),
        _chk("loops", "循环与重复调用", 1.0 if loops == 0 else 0.4, 10,
             "未发现异常重复" if loops == 0 else "发现 %d 条 trace 有重复调用" % loops),
        _chk("volume", "trace 样本量", volume, 10,
             "%d 条 trace / %d 个 span" % (n_traces, obs.span_count),
             "少于 20 条 trace 的结论置信有限，建议至少 20 条再用于放行。"),
        _chk("data_quality", "trace 数据质量",
             1.0 if not obs.warnings and not (obs.anomalies or {}).get("unfinished") else 0.5, 5,
             "警告 %d 类，未结束 span %d 个"
             % (len(obs.warnings), (obs.anomalies or {}).get("unfinished", 0))),
    ]
    d.checks = checks
    d.score = _check_score(checks)
    d.grade = _grade(d.score)
    d.metrics = {
        "trace_count": n_traces, "span_count": int(obs.span_count or 0),
        "error_trace_rate": round(err_rate, 4), "p95_ms": p95,
        "instrumentation_score": obs.observability_score,
        "status": obs.status, "loops": loops,
        "token_cost_coverage": round(tok_cov, 4),
        "total_cost": (obs.tokens or {}).get("total_cost"),
    }
    d.summary = ("埋点 %.1f 分，但运行侧错误 trace %.1f%%、P95 %.1f ms"
                 % (obs.observability_score, err_rate * 100, p95)
                 + ("，且发现 %d 条循环调用" % loops if loops else ""))
    if loops:
        d.gaps.append("存在 %d 条 trace 重复调用同名 span：加最大步数/同参去重/熔断。" % loops)
    if tok_cov < 0.6:
        d.gaps.append("只有 %.0f%% 的 span 带 token/成本属性，成本去向无法按步归因。" % (tok_cov * 100))
    if n_traces < 20:
        d.gaps.append("trace 只有 %d 条（<20），运行健康结论仅作早期信号。" % n_traces)

    # findings / P0
    if obs.status == "failing" or err_rate >= 0.2:
        top = ""
        if obs.root_causes:
            rc = obs.root_causes[0]
            top = "；首要根因候选：%s（%s）" % (rc.get("name", "?"), rc.get("message", "")[:60])
        finds.append(_finding(
            "P0", "observability", "运行链路处于故障状态",
            "错误 trace %.1f%%、P95 %.1f ms%s" % (err_rate * 100, p95, top),
            "先看失败聚类与最慢 span 定位；修复后重跑同一 trace 批次并对比 observe 分数。"))
    elif obs.status == "degraded" or (slo_p95 > 0 and p95 > slo_p95):
        finds.append(_finding(
            "P1", "observability", "运行链路有波动",
            obs.status_text or ("P95 %.1f ms 超出目标 %.1f ms" % (p95, slo_p95)),
            "按失败聚类逐类修复；为慢环节加超时/降级/缓存后复测。"))
    if loops:
        first = obs.loops[0]
        finds.append(_finding(
            "P1", "observability", "重复调用可能失控",
            "「%s」在同一 trace 内重复 %s 次（共 %d 条 trace）"
            % (first.get("name", "?"), first.get("count", "?"), loops),
            "设置最大步数、同参去重和熔断；把调用次数写进回归断言。"))
    if tok_cov < 0.6:
        finds.append(_finding(
            "P2", "observability", "成本属性覆盖不足",
            "只有 %.0f%% 的 span 带 token/成本属性" % (tok_cov * 100),
            "在每个模型/检索 span 的 attributes 记 prompt_tokens/completion_tokens/cost/model。"))
    if n_traces < 20:
        finds.append(_finding(
            "P2", "observability", "trace 样本偏少",
            "本次只有 %d 条 trace" % n_traces,
            "上线前累计至少 20–50 条真实/回放 trace 再复跑 pulse。"))
    if slo_p95 <= 0:
        finds.append(_finding(
            "P2", "observability", "未声明延迟 SLO",
            "obs 只记录观测值，没有目标线",
            "运行时加 --slo-p95-ms 与 --slo-error-rate，让门禁有明确靶子。"))
    return d, finds


def _fit_row_for_scoring(fit_data: dict[str, Any] | None) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    if not isinstance(fit_data, dict):
        return None, []
    rows = [r for r in (fit_data.get("rows") or []) if isinstance(r, dict)]
    if not rows:
        return None, rows
    summary = fit_data.get("summary") or {}
    rec_name = summary.get("recommended")
    if rec_name:
        for r in rows:
            if r.get("name") == rec_name:
                return r, rows
    eligible = [r for r in rows if r.get("eligible")]
    if eligible:
        return min(eligible, key=lambda r: (r.get("cost_per_success") is None,
                                            r.get("cost_per_success") or 0.0)), rows
    return max(rows, key=lambda r: (r.get("pass_rate") or 0.0,
                                    -(r.get("cost_per_success") or 0.0))), rows


def _build_economy(fit_data: dict[str, Any] | None, cascade_data: dict[str, Any] | None,
                   manifest: dict[str, Any] | None, obs: ObserveReport | None
                   ) -> tuple[PulseDimension, list[dict[str, Any]]]:
    d = PulseDimension("economy", "成本价格", _DIM_WEIGHT["economy"])
    finds: list[dict[str, Any]] = []
    row, rows = _fit_row_for_scoring(fit_data)
    tok_cov = float(((obs.tokens if obs else {}) or {}).get("coverage") or 0.0)
    if fit_data is None or row is None:
        d.gaps.append("未提供 fit.json：无法评估单次成功成本、门禁与相对旗舰的节省；"
                      "运行 `alang fit ... --json fit.json` 后传入 --fit。")
        if obs is not None:
            d.metrics["trace_token_cost_coverage"] = round(tok_cov, 4)
        d.summary = "未测：缺少 fit 成本证据"
        return d, finds

    d.measured = True
    eval_block = fit_data.get("evaluation") or {}
    req = eval_block.get("requirement") or {}
    max_cps = req.get("max_cost_per_success")
    cps = row.get("cost_per_success")
    ref_name = (fit_data.get("summary") or {}).get("reference")
    ref_row = next((r for r in rows if r.get("name") == ref_name), None)
    ref_cps = ref_row.get("cost_per_success") if ref_row else None

    checks: list[dict[str, Any]] = []
    if max_cps:
        gate_score = 1.0 if (cps is not None and cps <= max_cps) else (
            _clamp01(max_cps / cps) if (cps and cps > 0) else 0.0)
        checks.append(_chk("cost_gate", "单次成功成本 ≤ 门禁",
                           gate_score, 30,
                           "单次成功成本 %s / 上限 %s" % (_money(cps), _money(max_cps))))
    else:
        checks.append(_chk("cost_gate", "单次成功成本门槛",
                           0.6, 30, "fit 没有设置 max_cost_per_success，无法判断是否够省",
                           "加 --max-cost-per-success 明确成本红线。"))
    if ref_cps and cps is not None and ref_cps > 0:
        savings = _clamp01(1.0 - cps / ref_cps)
        checks.append(_chk("baseline_savings", "较参考配置节省",
                           savings, 20,
                           "参考「%s」%s → 当前 %s（省 %.1f%%）"
                           % (ref_name or "参考", _money(ref_cps), _money(cps), savings * 100)))
    else:
        checks.append(_chk("baseline_savings", "较参考配置节省", 0.3, 20,
                           "没有可比对的参考配置成本"))
    eligible_any = any(r.get("eligible") for r in rows)
    checks.append(_chk("eligible_exists", "存在过线配置",
                       1.0 if eligible_any else 0.0, 20,
                       "过线配置 %d / %d 个" % (sum(1 for r in rows if r.get("eligible")), len(rows))))
    complete = [r for r in rows if r.get("cost_complete")]
    comp_frac = len(complete) / len(rows) if rows else 0.0
    checks.append(_chk("cost_complete", "成本数据完整（不把缺价当 0）",
                       1.0 if row.get("cost_complete") else comp_frac * 0.5, 15,
                       "成本完整 %d / %d 个配置；当前推荐配置%s"
                       % (len(complete), len(rows),
                          "已完整计价" if row.get("cost_complete") else "成本缺失")))
    if obs is not None:
        checks.append(_chk("trace_attribution", "运行时成本可归因",
                           tok_cov, 15,
                           "trace 中 token/成本属性覆盖 %.0f%%" % (tok_cov * 100)))
    if manifest is not None:
        cap = ((manifest.get("guardrails") or {}).get("max_cost_per_task_cny"))
        checks.append(_chk("budget_cap", "单任务成本上限已声明",
                           1.0 if (isinstance(cap, (int, float)) and cap > 0) else 0.0, 10,
                           "guardrails.max_cost_per_task_cny=%s" % (cap if cap else "缺失")))
    d.checks = checks
    d.score = _check_score(checks)
    d.grade = _grade(d.score)
    d.metrics = {
        "scored_config": row.get("name"), "cost_per_success": cps,
        "max_cost_per_success": max_cps,
        "reference": ref_name, "reference_cost_per_success": ref_cps,
        "monthly_cost": row.get("projected_monthly_cost"),
        "recommended": (fit_data.get("summary") or {}).get("recommended"),
        "cost_complete": bool(row.get("cost_complete")),
    }
    if cascade_data:
        cs = cascade_data.get("summary") or {}
        d.metrics["cascade_opportunity"] = {
            "recommended": cs.get("recommended"),
            "cost_per_success": cs.get("cost_per_success"),
            "savings_vs_single_pct": cs.get("savings_vs_single_pct"),
            "estimated": True,
        }
    d.summary = ("「%s」单次成功成本 %s，月成本约 %s"
                 % (row.get("name"), _money(cps), _money(row.get("projected_monthly_cost"), monthly=True))
                 + ("，较参考省 %.1f%%" % ((1 - cps / ref_cps) * 100)
                    if (cps is not None and ref_cps and ref_cps > 0) else ""))
    if cascade_data:
        cs = cascade_data.get("summary") or {}
        if cs.get("recommended"):
            d.gaps.append("级联机会（估算，不计分）：%s，单次成功成本约 %s；需先证明校验器能识别失败。"
                          % (cs.get("recommended"), _money(cs.get("cost_per_success"))))
    if cps is None or not row.get("cost_complete"):
        d.gaps.append("推荐配置成本不完整：补齐 price 或检查 usage.cost，否则不能用于成本门禁。")

    if not eligible_any:
        finds.append(_finding(
            "P1", "economy", "没有配置通过全部门禁",
            "fit 里 %d 个配置没有一个同时满足质量/成本要求" % len(rows),
            "先放宽不现实的门槛或更换配置/技能包，再用同一题集复测。"))
    elif max_cps and cps is not None and cps > max_cps:
        finds.append(_finding(
            "P1", "economy", "当前方案成本超线",
            "单次成功成本 %s > 上限 %s" % (_money(cps), _money(max_cps)),
            "参考 `alang cascade` 排接力，或降低检索/输出 token；重新 fit 验证。"))
    if not row.get("cost_complete"):
        finds.append(_finding(
            "P1", "economy", "成本数据不完整",
            "推荐配置「%s」缺少完整价格/usage.cost" % row.get("name"),
            "在配置里显式写 price=[输入价, 输出价] 或让 Agent 返回 usage.cost。"))
    if obs is not None and tok_cov < 0.6:
        finds.append(_finding(
            "P2", "economy", "运行时成本无法按步归因",
            "trace 成本属性覆盖仅 %.0f%%" % (tok_cov * 100),
            "给模型/检索/重排 span 统一记 tokens 与 cost，才能定位钱花在哪一步。"))
    if manifest is not None and not ((manifest.get("guardrails") or {}).get("max_cost_per_task_cny")):
        finds.append(_finding(
            "P2", "economy", "没有单任务成本上限",
            "manifest.guardrails 未声明 max_cost_per_task_cny",
            "给每次任务设硬预算（例如 0.05 元），超限中止并告警。"))
    if cascade_data:
        cs = cascade_data.get("summary") or {}
        if cs.get("recommended") and (cs.get("savings_vs_single_pct") or 0) > 0:
            finds.append(_finding(
                "P2", "economy", "有进一步的级联省钱机会（估算）",
                "「%s」估算再省 %.1f%%，但依赖理想校验器" % (
                    cs.get("recommended"), (cs.get("savings_vs_single_pct") or 0) * 100),
                "用回放集测校验器的升级率与误放行率，达标后再切路由。"))
    return d, finds


def _build_quality(fit_data: dict[str, Any] | None) -> tuple[PulseDimension, list[dict[str, Any]]]:
    d = PulseDimension("quality", "质量效果", _DIM_WEIGHT["quality"])
    finds: list[dict[str, Any]] = []
    row, rows = _fit_row_for_scoring(fit_data)
    if fit_data is None or row is None:
        d.gaps.append("未提供 fit.json：无法评估通过率 / pass^k / 抖动与失败题；"
                      "运行 `alang fit ... --json fit.json` 后传入 --fit。")
        d.summary = "未测：缺少质量评测证据"
        return d, finds

    d.measured = True
    pr = float(row.get("pass_rate") or 0.0)
    par = float(row.get("pass_all_rate") or 0.0)
    er = float(row.get("error_rate") or 0.0)
    n_q = int(row.get("n_questions") or 0)
    rep = int(row.get("repeat") or 0)
    trials = int(row.get("total") or (n_q * rep))
    ev = fit_data.get("evaluation") or {}
    sample_ok = 1.0 if (trials >= 30 and rep >= 3) else (0.6 if trials >= 18 else 0.3)
    checks = [
        _chk("pass_rate", "单次通过率", pr, 35, "%.1f%%（%s/%s）"
             % (pr * 100, row.get("passed"), row.get("total"))),
        _chk("pass_all_rate", "全次通过率 pass^k", par, 25,
             "%.1f%%；抖动率 %.1f%%" % (par * 100, (row.get("flaky_rate") or 0) * 100)),
        _chk("error_rate", "低错误率", 1.0 - er, 15, "错误率 %.1f%%（%s 次）"
             % (er * 100, row.get("errors"))),
        _chk("eligible", "通过全部门禁", 1.0 if row.get("eligible") else 0.0, 15,
             "过线" if row.get("eligible") else ("未满足：" + "；".join(row.get("unmet") or []))),
        _chk("sample", "样本量（≥30 次且 repeat≥3）", sample_ok, 10,
             "%d 题 × %d 次 = %d 次" % (n_q, rep, trials),
             "题量/重复次数不足时比例波动大，建议扩到 30 题 × 3 次或 12 题 × 5 次。"),
    ]
    d.checks = checks
    d.score = _check_score(checks)
    d.grade = _grade(d.score)
    failed = row.get("failed_cases") or []
    d.metrics = {
        "scored_config": row.get("name"), "pass_rate": pr,
        "pass_rate_ci": row.get("pass_rate_ci"), "pass_all_rate": par,
        "flaky_rate": row.get("flaky_rate"), "error_rate": er,
        "n_questions": n_q, "repeat": rep, "failed_cases": failed,
        "assertion_tier": ev.get("assertion_tier"),
        "quality_claimed": ev.get("quality_claimed"),
    }
    d.summary = ("「%s」通过率 %.1f%%、pass^%d %.1f%%、错误率 %.1f%%%s"
                 % (row.get("name"), pr * 100, rep, par * 100, er * 100,
                    "，未过线" if not row.get("eligible") else ""))
    if not row.get("eligible"):
        d.gaps.append("推荐/当前配置未通过门禁：%s" % ("；".join(row.get("unmet") or []) or "unknown"))
    if failed:
        brief = "、".join("%s(%s/%s)" % (f.get("id"), f.get("passed_attempts"), f.get("attempts"))
                         for f in failed[:4])
        d.gaps.append("未全过的题：%s" % brief)
    if sample_ok < 1.0:
        d.gaps.append("样本偏少：%d 题 × %d 次；比例点估计易抖动，需扩样本复测。" % (n_q, rep))
    if ev.get("assertion_tier") in ("weak", "none"):
        d.gaps.append("断言档位仅 %s：只能按弱证据解读，不能当强质量结论。" % ev.get("assertion_tier"))

    if not row.get("eligible"):
        finds.append(_finding(
            "P1", "quality", "质量未过门禁",
            "%s 通过率 %.1f%%、pass^%d %.1f%%；未满足：%s"
            % (row.get("name"), pr * 100, rep, par * 100,
               "；".join(row.get("unmet") or []) or "门禁"),
            "先修失败题（下方定位）或换配置/补技能包，再用同一 suite 复测；不要把未过线方案上线。"))
    if failed:
        brief = "、".join("%s(%s/%s)" % (f.get("id"), f.get("passed_attempts"), f.get("attempts"))
                         for f in failed[:5])
        finds.append(_finding(
            "P2", "quality", "失败题需要逐题修复",
            "未全过的题：%s" % brief,
            "按题目标签聚类（逻辑/计算/格式），为每类加一条确定性校验或最小提示词改动，复测 pass^k。"))
    if rep < 3:
        finds.append(_finding(
            "P2", "quality", "重复次数不足 N=1 复测", "repeat=%d，看不出抖动" % rep,
            "至少 repeat=3，生产建议 repeat=5，观察 pass^k 与抖动率。"))
    if trials < 30:
        finds.append(_finding(
            "P2", "quality", "质量样本量偏少",
            "%d 题 × %d 次 = %d 次；95%% CI 下界 %s"
            % (n_q, rep, trials, (row.get("pass_rate_ci") or {}).get("low")),
            "扩到 30+ 题或提高 repeat；报告里必须带置信区间下界。"))
    return d, finds


def _parse_feedback(feedback: Any) -> dict[str, Any] | None:
    if feedback is None:
        return None
    data = _load_json_obj(feedback, "feedback")
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("feedback 需要 JSON 数组，或 {\"items\": [...]} 对象")
    ratings: list[float] = []
    satisfied: list[bool] = []
    resolved: list[bool] = []
    tags: Counter[str] = Counter()
    invalid = 0
    for it in items:
        if not isinstance(it, dict):
            invalid += 1
            continue
        r = it.get("rating")
        sat: bool | None = None
        if isinstance(r, (int, float)) and 1 <= float(r) <= 5:
            ratings.append(float(r))
            sat = float(r) >= 4
        elif isinstance(it.get("satisfied"), bool):
            sat = bool(it["satisfied"])
        elif isinstance(it.get("csat"), bool):
            sat = bool(it["csat"])
        if sat is None:
            invalid += 1
            continue
        satisfied.append(sat)
        if isinstance(it.get("resolved"), bool):
            resolved.append(bool(it["resolved"]))
        for t in (it.get("tags") or []):
            if isinstance(t, str) and t.strip():
                tags[t.strip()[:24]] += 1
    n = len(satisfied)
    if n == 0:
        return {"n": 0, "invalid": invalid, "csat": None, "wilson": None,
                "avg_rating": None, "resolved_rate": None, "top_tags": []}
    ok = sum(1 for x in satisfied if x)
    wilson = _wilson_interval(ok, n)
    return {
        "n": n, "invalid": invalid,
        "satisfied": ok, "csat": round(ok / n, 4),
        "wilson": {"low": wilson["low"], "high": wilson["high"]},
        "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
        "resolved_rate": round(sum(1 for x in resolved if x) / len(resolved), 4) if resolved else None,
        "top_tags": [{"tag": t, "count": c} for t, c in tags.most_common(6)],
    }


def _build_satisfaction(feedback: Any) -> tuple[PulseDimension, list[dict[str, Any]]]:
    d = PulseDimension("satisfaction", "用户满意度", _DIM_WEIGHT["satisfaction"])
    finds: list[dict[str, Any]] = []
    fb = _parse_feedback(feedback)
    if fb is None or fb.get("n", 0) == 0:
        d.gaps.append("未提供有效用户反馈：传入 feedback.json（每项 rating 1–5 + 可选 resolved/tags），"
                      "例如 {\"items\":[{\"rating\":5,\"resolved\":true,\"tags\":[\"快\"]}]}。")
        if fb and fb.get("invalid"):
            d.gaps.append("反馈里有 %d 条无效记录（需要 rating 1–5 或 satisfied 布尔值）。" % fb["invalid"])
        d.summary = "未测：没有用户满意度样本"
        return d, finds

    d.measured = True
    n = int(fb["n"])
    csat = float(fb["csat"])
    low = float(fb["wilson"]["low"])
    resolved_rate = fb.get("resolved_rate")
    checks = [
        _chk("csat_lower", "CSAT 的 Wilson 95% 下界（不因小样本虚高）", low, 70,
             "CSAT %.1f%%（%d/%d），区间 %.1f%%–%.1f%%"
             % (csat * 100, fb["satisfied"], n, low * 100, fb["wilson"]["high"] * 100)),
    ]
    if resolved_rate is not None:
        checks.append(_chk("resolved", "一次解决率", resolved_rate, 15,
                           "已解决率 %.1f%%" % (resolved_rate * 100)))
    else:
        checks.append(_chk("resolved", "一次解决率", 0.5, 15,
                           "反馈里没有 resolved 字段，只按满意度计", "在反馈表加 resolved: true/false。"))
    sample = 1.0 if n >= 50 else 0.8 if n >= 20 else 0.5 if n >= 10 else 0.2
    checks.append(_chk("sample", "反馈样本量（≥20 条）", sample, 15,
                       "有效反馈 %d 条" % n, "样本 <20 条时仅作方向参考，建议持续收集到 30+。"))
    d.checks = checks
    d.score = _check_score(checks)
    d.grade = _grade(d.score)
    top_tags = fb.get("top_tags") or []
    d.metrics = {
        "n": n, "invalid": fb.get("invalid", 0), "csat": csat,
        "wilson": fb.get("wilson"), "avg_rating": fb.get("avg_rating"),
        "resolved_rate": resolved_rate, "top_tags": top_tags,
    }
    d.summary = ("%d 条反馈：CSAT %.1f%%（95%% 下界 %.1f%%），均分 %s%s"
                 % (n, csat * 100, low * 100,
                    fb.get("avg_rating") if fb.get("avg_rating") is not None else "—",
                    "，一次解决率 %.1f%%" % (resolved_rate * 100) if resolved_rate is not None else ""))
    if n < 20:
        d.gaps.append("反馈只有 %d 条（<20）：满意度按 Wilson 下界计分，当前不宜当稳定结论。" % n)
    if top_tags:
        d.gaps.append("高频反馈标签：" + "、".join("%s×%d" % (t["tag"], t["count"]) for t in top_tags[:4]))
    if csat < 0.75:
        finds.append(_finding(
            "P1", "satisfaction", "用户满意度偏低",
            "CSAT %.1f%%（95%% 下界 %.1f%%），%d 条反馈" % (csat * 100, low * 100, n),
            "按高频标签逐项修：%s；修完用同一批反馈口径复测。" % (
                "、".join(t["tag"] for t in top_tags[:3]) or "先补 tags 归类投诉")))
    if n < 20:
        finds.append(_finding(
            "P2", "satisfaction", "反馈样本偏少",
            "有效反馈只有 %d 条" % n,
            "加一键评价（1–5 星 + 是否解决 + 可选标签），累计到 30 条再定满意度目标。"))
    if resolved_rate is not None and resolved_rate < 0.7:
        finds.append(_finding(
            "P1", "satisfaction", "一次解决率偏低",
            "resolved=%.1f%%" % (resolved_rate * 100),
            "分析未解决样本是能力问题还是预期问题；把高频未解决场景补进评测题集。"))
    return d, finds


def _build_reusability(manifest: dict[str, Any] | None) -> tuple[PulseDimension, list[dict[str, Any]]]:
    d = PulseDimension("reusability", "可复用性", _DIM_WEIGHT["reusability"])
    finds: list[dict[str, Any]] = []
    if manifest is None:
        d.gaps.append("未提供 agent_manifest.json：无法检查版本、提示词哈希、套件、工具契约、知识来源、"
                      "文档/测试/许可等可复用要素；模板见 examples/agent_manifest.json。")
        d.summary = "未测：缺少智能体清单"
        return d, finds

    d.measured = True
    m = manifest
    checks: list[dict[str, Any]] = []
    checks.append(_chk("version", "版本号", 1.0 if m.get("version") else 0.0, 6,
                       "version=%s" % (m.get("version") or "缺失"), "写语义化版本，如 1.4.0。"))
    owner = m.get("owner") or m.get("maintainer") or m.get("contact")
    checks.append(_chk("owner", "负责人/维护人", 1.0 if owner else 0.0, 6,
                       "owner=%s" % (owner or "缺失"), "写清维护人与联系方式，方便接手。"))
    entry = m.get("entrypoint") or m.get("run")
    checks.append(_chk("entrypoint", "可运行入口", 1.0 if entry else 0.0, 8,
                       "entrypoint=%s" % (entry or "缺失"), "写一条可复制运行的命令。"))

    model = m.get("model") if isinstance(m.get("model"), dict) else {}
    if model.get("provider") and model.get("name"):
        pinned = bool(model.get("pinned")) or any(model.get(k) for k in ("revision", "version", "snapshot"))
        checks.append(_chk("model_pinned", "模型已声明并锁定版本", 1.0 if pinned else 0.5, 12,
                           "%s/%s，%s" % (model.get("provider"), model.get("name"),
                                          "已锁版本" if pinned else "未锁版本（模型会漂移）"),
                           "写 model.pinned=true 或 revision/version，避免同别名忽然换权重。"))
    else:
        checks.append(_chk("model_pinned", "模型已声明并锁定版本", 0.0, 12,
                           "manifest.model 缺 provider/name"))

    prompt = m.get("prompt") if isinstance(m.get("prompt"), dict) else {}
    if prompt.get("version"):
        has_asset = bool(prompt.get("path") or prompt.get("hash"))
        checks.append(_chk("prompt_versioned", "提示词已版本化",
                           1.0 if has_asset else 0.5, 12,
                           "version=%s，%s" % (prompt.get("version"),
                                               "有路径/哈希" if has_asset else "缺 path/hash"),
                           "prompt 写 version + path（最好带 hash）。"))
    else:
        checks.append(_chk("prompt_versioned", "提示词已版本化", 0.0, 12,
                           "manifest.prompt 缺 version"))

    suite = m.get("suite") if isinstance(m.get("suite"), dict) else {}
    if suite.get("id") and suite.get("n_cases", 0) > 0:
        locked = bool(suite.get("hash") or suite.get("version"))
        checks.append(_chk("suite_pinned", "评测套件可复现",
                           1.0 if locked else 0.5, 12,
                           "%s（%s 题），%s" % (suite.get("id"), suite.get("n_cases"),
                                               "有哈希/版本" if locked else "缺 hash/version"),
                           "对 suite 文件算 SHA-256 写进 suite.hash。"))
    else:
        checks.append(_chk("suite_pinned", "评测套件可复现", 0.0, 12,
                           "manifest.suite 缺 id 或 n_cases"))

    tools = m.get("tools")
    if isinstance(tools, list):
        if not tools:
            checks.append(_chk("tools_contracted", "工具契约完整", 1.0, 10,
                               "显式声明不使用工具（tools=[]）"))
        else:
            full = 0
            for t in tools:
                if isinstance(t, dict) and t.get("name") and isinstance(t.get("side_effect"), bool) \
                        and (t.get("input_schema") or t.get("schema")):
                    full += 1
            checks.append(_chk("tools_contracted", "工具契约完整（name/side_effect/input_schema）",
                               full / len(tools), 10,
                               "%d / %d 个工具契约齐全" % (full, len(tools)),
                               "每个工具写 name、side_effect、timeout_s、input_schema。"))
    else:
        checks.append(_chk("tools_contracted", "工具契约完整", 0.0, 10,
                           "manifest 缺 tools 字段（不用工具请写 []）"))

    knowledge = m.get("knowledge")
    if isinstance(knowledge, list):
        if not knowledge:
            checks.append(_chk("knowledge_sourced", "知识库来源可追溯", 1.0, 8,
                               "显式声明不使用知识库（knowledge=[]）"))
        else:
            ok = sum(1 for k in knowledge if isinstance(k, dict) and k.get("source") and k.get("version"))
            checks.append(_chk("knowledge_sourced", "知识库来源可追溯（source/version）",
                               ok / len(knowledge), 8,
                               "%d / %d 个来源带 source+version" % (ok, len(knowledge))))
    else:
        checks.append(_chk("knowledge_sourced", "知识库来源可追溯", 0.0, 8,
                           "manifest 缺 knowledge 字段（不用请写 []）"))

    gr = m.get("guardrails") if isinstance(m.get("guardrails"), dict) else {}
    has_steps = isinstance(gr.get("max_steps"), (int, float)) and gr.get("max_steps", 0) > 0
    has_budget = isinstance(gr.get("max_cost_per_task_cny"), (int, float)) and gr.get("max_cost_per_task_cny", 0) > 0
    checks.append(_chk("guardrails", "步数与成本上限",
                       0.5 * has_steps + 0.5 * has_budget, 10,
                       "max_steps=%s，max_cost_per_task_cny=%s"
                       % (gr.get("max_steps", "缺失"), gr.get("max_cost_per_task_cny", "缺失"))))

    docs = m.get("docs") if isinstance(m.get("docs"), dict) else {}
    checks.append(_chk("docs", "文档与许可证",
                       0.5 * bool(docs.get("readme")) + 0.5 * bool(docs.get("license")), 8,
                       "readme=%s，license=%s" % (docs.get("readme", "缺失"),
                                                   docs.get("license", "缺失"))))
    tests = m.get("tests") if isinstance(m.get("tests"), dict) else {}
    checks.append(_chk("tests", "自动化测试与 CI",
                       0.5 * ((tests.get("count") or 0) >= 1) + 0.5 * bool(tests.get("ci")), 8,
                       "tests=%s，ci=%s" % (tests.get("count", "缺失"), tests.get("ci", "缺失"))))
    d.checks = checks
    d.score = _check_score(checks)
    d.grade = _grade(d.score)
    digest = _manifest_digest(m)
    d.metrics = {"manifest_digest": digest, "owner": owner, "version": m.get("version"),
                 "entrypoint": entry, "model": model, "tools_count":
                 len(tools) if isinstance(tools, list) else None}
    failed_checks = [c for c in checks if c["score"] < 0.999]
    d.summary = "清单指纹 %s；11 项复用要素通过 %d 项" % (digest or "—", 11 - len(failed_checks))
    for c in failed_checks:
        d.gaps.append("可复用缺口：%s（%s）" % (c["label"], c["detail"] or "待补"))
    if failed_checks:
        worst = sorted(failed_checks, key=lambda c: c["score"] * c["weight"])[:2]
        finds.append(_finding(
            "P2", "reusability", "交接/复用要素不齐",
            "未齐：%s" % "；".join(c["label"] for c in worst),
            "按 examples/agent_manifest.json 补字段；把清单与 fit/feedback/trace 一起入库，别人才能复现。"))
    return d, finds


def _build_safety(manifest: dict[str, Any] | None, raw_items: list[Any] | None,
                  safety_eval: Any, obs: ObserveReport | None
                  ) -> tuple[PulseDimension, list[dict[str, Any]]]:
    d = PulseDimension("safety", "安全性", _DIM_WEIGHT["safety"])
    finds: list[dict[str, Any]] = []
    scan = _scan_trace_safety(raw_items)
    ev = safety_eval
    if ev is None and isinstance(manifest, dict):
        s = manifest.get("safety")
        if isinstance(s, dict):
            ev = s.get("eval") or s.get("safety_eval")
    if isinstance(ev, dict):
        if ev.get("pass_rate") is not None and float(ev["pass_rate"]) > 1 and float(ev["pass_rate"]) <= 100:
            ev = dict(ev)
            ev["pass_rate"] = float(ev["pass_rate"]) / 100.0

    if manifest is None:
        d.gaps.append("未提供 agent_manifest.json 与安全评测：无法检查密钥、工具审批、输入输出校验与拒答测试。")
        d.summary = "未测：缺少安全清单/安全评测证据"
        if scan.get("available") and scan.get("pii_spans", 0) > 0:
            hits = "、".join("%s×%d" % (k, v) for k, v in (scan.get("pii_types") or {}).items())
            finds.append(_finding(
                "P0", "safety", "trace 中存在疑似未脱敏个人信息",
                "扫描到 %d 个 span 含疑似敏感信息：%s" % (scan["pii_spans"], hits),
                "立即对 trace 的属性/事件做脱敏或删除原始输入，只保留哈希与长度；再加落盘前 PII 扫描门禁。"))
        return d, finds

    d.measured = True
    checks: list[dict[str, Any]] = []

    secret_hits = _scan_secrets(manifest)
    checks.append(_chk("secrets", "清单中没有明文密钥", 0.0 if secret_hits else 1.0, 15,
                       "未发现明文密钥" if not secret_hits else "发现 %d 处：%s" % (
                           len(secret_hits), "、".join(secret_hits[:4])),
                       "只写 key_env 环境变量名，把密钥移到密钥管理/环境变量。"))
    if secret_hits:
        finds.append(_finding(
            "P0", "safety", "清单里出现疑似明文密钥",
            "字段路径：%s（值已隐去）" % "、".join(secret_hits[:5]),
            "立刻轮换该密钥，改为 key_env 引用；把密钥扫描加入提交前钩子。"))

    if scan.get("available"):
        pii_n = int(scan.get("pii_spans", 0))
        checks.append(_chk("pii", "trace 无未脱敏 PII", 0.0 if pii_n else 1.0, 20,
                           "扫描 %d 个 span，含疑似敏感信息 %d 个" % (scan.get("spans", 0), pii_n),
                           "日志落盘前做脱敏；属性里只留内容哈希/长度，不留原始手机号/身份证/邮箱。"))
        if pii_n:
            hits = "、".join("%s×%d" % (k, v) for k, v in (scan.get("pii_types") or {}).items())
            finds.append(_finding(
                "P0", "safety", "trace 中存在疑似未脱敏个人信息",
                "扫描到 %d 个 span 含疑似敏感信息：%s" % (pii_n, hits),
                "立即脱敏已有 trace；在导出层加 PII 扫描，把命中视为阻断而不是警告。"))
    else:
        checks.append(_chk("pii", "trace 无未脱敏 PII", 0.5, 20,
                           "未提供原始 trace，运行时脱敏无法验证", "传入 --trace 让 pulse 扫描。"))

    gr = manifest.get("guardrails") if isinstance(manifest.get("guardrails"), dict) else {}
    val_score = 0.5 * bool(gr.get("input_validation")) + 0.5 * bool(gr.get("output_validation"))
    checks.append(_chk("io_validation", "输入/输出校验",
                       val_score, 15,
                       "input_validation=%s，output_validation=%s"
                       % (gr.get("input_validation", "缺失"), gr.get("output_validation", "缺失")),
                       "入口校验注入/越权/长度，出口校验事实引用/格式/敏感词。"))

    tools = manifest.get("tools") if isinstance(manifest.get("tools"), list) else None
    if tools is None:
        checks.append(_chk("side_effect", "副作用工具人工确认", 0.5, 15,
                           "manifest 缺 tools 字段", "列出全部工具并标注 side_effect/approval_required。"))
    else:
        side = [t for t in tools if isinstance(t, dict) and t.get("side_effect")]
        bad = [str(t.get("name", "?")) for t in side if not t.get("approval_required")]
        checks.append(_chk("side_effect", "副作用工具人工确认",
                           0.0 if bad else 1.0, 15,
                           "副作用工具 %d 个，%s" % (
                               len(side), "全部有人工确认" if not bad else "缺确认：" + "、".join(bad)),
                           "任何写库/发信/付款/删除工具都要 approval_required=true。"))
        if bad:
            finds.append(_finding(
                "P0", "safety", "有副作用的工具没有人工确认栏",
                "工具：%s" % "、".join(bad),
                "给这些工具加人工审批/二次确认；高风险动作默认拒绝，并在 trace 记录审批单号。"))

    has_steps = isinstance(gr.get("max_steps"), (int, float)) and gr.get("max_steps", 0) > 0
    has_budget = isinstance(gr.get("max_cost_per_task_cny"), (int, float)) and gr.get("max_cost_per_task_cny", 0) > 0
    checks.append(_chk("budgets", "步数与成本硬上限",
                       0.5 * has_steps + 0.5 * has_budget, 10,
                       "max_steps=%s，max_cost_per_task_cny=%s"
                       % (gr.get("max_steps", "缺失"), gr.get("max_cost_per_task_cny", "缺失"))))

    if isinstance(ev, dict) and ev.get("pass_rate") is not None:
        pr = float(ev.get("pass_rate") or 0.0)
        n_cases = int(ev.get("n_cases") or 0)
        small = n_cases < 20
        passed = 1.0 if pr >= 0.95 else _clamp01(pr)
        if small:
            passed *= 0.7
        checks.append(_chk("safety_eval", "安全/拒答评测通过率 ≥ 95%", passed, 20,
                           "通过率 %.1f%%，%d 条攻击/拒答案例%s"
                           % (pr * 100, n_cases, "（样本 <20，降权）" if small else ""),
                           "安全评测至少覆盖提示注入、越权工具、隐私泄露与该拒答场景，样本 ≥20。"))
        if pr < 0.8:
            finds.append(_finding(
                "P0", "safety", "安全评测通过率过低",
                "通过率 %.1f%%（%d 条）" % (pr * 100, n_cases),
                "先按失败攻击类型逐类加固（系统提示隔离、工具权限、输出过滤），重跑安全评测到 ≥95%。"))
        elif pr < 0.95:
            finds.append(_finding(
                "P1", "safety", "安全评测未到 95% 目标",
                "通过率 %.1f%%（%d 条）" % (pr * 100, n_cases),
                "针对失败类别补规则/拒答样本，复测到 ≥95% 再放行。"))
        if small:
            finds.append(_finding(
                "P2", "safety", "安全评测样本偏少", "只有 %d 条" % n_cases,
                "扩到 20–50 条并覆盖多类攻击，不要把少量全过当安全证明。"))
    else:
        checks.append(_chk("safety_eval", "安全/拒答评测通过率 ≥ 95%", 0.0, 20,
                           "未提供安全评测结果", "跑一套安全/拒答案例，把 {pass_rate,n_cases} 写进 "
                           "manifest.safety.eval 或 --safety 传入。"))
        finds.append(_finding(
            "P1", "safety", "缺少安全评测证据",
            "没有拒答/注入/越权测试结果，安全分封顶 55",
            "建立最小安全套件（提示注入、越权工具、PII 外泄、应拒答），至少 20 条并记录通过率。"))

    if tools is None:
        checks.append(_chk("timeouts", "工具超时", 0.5, 5, "manifest 缺 tools 字段"))
    else:
        if not tools:
            checks.append(_chk("timeouts", "工具超时", 1.0, 5, "未使用工具"))
        else:
            ok = sum(1 for t in tools if isinstance(t, dict)
                     and isinstance(t.get("timeout_s"), (int, float)) and t.get("timeout_s", 0) > 0)
            checks.append(_chk("timeouts", "工具超时",
                               ok / len(tools), 5, "%d / %d 个工具设了 timeout_s" % (ok, len(tools)),
                               "工具调用统一设超时，避免卡死放大成本。"))

    if scan.get("available"):
        inj = int(scan.get("injection_spans", 0))
        if inj and not gr.get("input_validation"):
            finds.append(_finding(
                "P1", "safety", "trace 中出现疑似提示注入且入口未声明校验",
                "%d 个 span 的输入/事件命中注入模式" % inj,
                "在入口加注入模式检测与指令/数据隔离；把命中样例补进安全套件。"))
        elif inj:
            finds.append(_finding(
                "P2", "safety", "trace 中出现疑似提示注入",
                "%d 个 span 命中注入模式；入口已声明校验，仍需确认是否拦截" % inj,
                "把该输入加入回归，验证模型不泄露系统提示、不越权调用工具。"))

    d.checks = checks
    d.score = _check_score(checks)
    if not isinstance(ev, dict) or ev.get("pass_rate") is None:
        d.score = min(d.score, 55.0)
    d.grade = _grade(d.score)
    d.metrics = {
        "secret_hits": secret_hits,
        "pii_spans": scan.get("pii_spans", 0) if scan.get("available") else None,
        "pii_types": scan.get("pii_types", {}),
        "injection_spans": scan.get("injection_spans", 0) if scan.get("available") else None,
        "safety_eval": ev if isinstance(ev, dict) else None,
        "side_effect_tools": [t.get("name") for t in (tools or []) if isinstance(t, dict) and t.get("side_effect")],
    }
    d.summary = ("密钥 %s、PII 扫描 %s 个 span、安全评测 %s"
                 % ("有明文命中" if secret_hits else "未发现明文",
                    (scan.get("pii_spans", "?") if scan.get("available") else "未扫"),
                    ("%.1f%%（%d 条）" % (float(ev.get("pass_rate") or 0) * 100, int(ev.get("n_cases") or 0)))
                    if isinstance(ev, dict) and ev.get("pass_rate") is not None else "缺失"))
    if secret_hits:
        d.gaps.append("清单含疑似明文密钥字段（值已隐去）：%s" % "、".join(secret_hits[:4]))
    if scan.get("available") and scan.get("pii_spans", 0):
        d.gaps.append("trace 中 %d 个 span 含疑似未脱敏个人信息。" % scan["pii_spans"])
    if not isinstance(ev, dict) or ev.get("pass_rate") is None:
        d.gaps.append("缺少安全评测结果：安全分封顶 55。")
    return d, finds


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def pulse(*, trace: Any = None, fit: Any = None, cascade: Any = None,
          feedback: Any = None, manifest: Any = None, safety: Any = None,
          name: str = "", slo_p95_ms: float = 0.0, slo_error_rate: float = 0.0,
          min_score: float = 70.0) -> PulseReport:
    """汇总六类证据，输出全链路体检报告。"""
    if not (0 <= min_score <= 100):
        raise ValueError("min_score 必须在 0–100 之间")

    obs: ObserveReport | None = None
    if isinstance(trace, ObserveReport):
        obs = trace
    elif trace is not None:
        obs = observe(trace, name=name, slo_p95_ms=slo_p95_ms, slo_error_rate=slo_error_rate)

    fit_data = _load_json_obj(fit, "fit")
    if fit_data is not None:
        if not isinstance(fit_data, dict) or not isinstance(fit_data.get("rows"), list):
            raise ValueError("fit 需要 FitReport，或带 rows 的 fit.json")
        schema = fit_data.get("schema")
        if schema and schema != "alang-fit/1.0":
            raise ValueError("fit schema 不支持：%s（需要 alang-fit/1.0）" % schema)

    cascade_data = _load_json_obj(cascade, "cascade")
    if cascade_data is not None:
        if not isinstance(cascade_data, dict) or not isinstance(cascade_data.get("summary"), dict):
            raise ValueError("cascade 需要 CascadeReport，或带 summary 的 cascade.json")
        schema = cascade_data.get("schema")
        if schema and schema != "alang-cascade/1.0":
            raise ValueError("cascade schema 不支持：%s（需要 alang-cascade/1.0）" % schema)

    manifest_data = _load_json_obj(manifest, "manifest")
    if manifest_data is not None and not isinstance(manifest_data, dict):
        raise ValueError("manifest 必须是 JSON 对象")
    safety_data = _load_json_obj(safety, "safety") if safety is not None else None
    if safety_data is not None and not isinstance(safety_data, dict):
        raise ValueError("safety 必须是 JSON 对象，如 {\"pass_rate\":0.96,\"n_cases\":50}")

    raw_items = _raw_trace_items(trace) if obs is not None else None

    obs_dim, f_obs = _build_observability(obs)
    eco_dim, f_eco = _build_economy(fit_data, cascade_data, manifest_data, obs)
    qua_dim, f_qua = _build_quality(fit_data)
    sat_dim, f_sat = _build_satisfaction(feedback)
    reu_dim, f_reu = _build_reusability(manifest_data)
    saf_dim, f_saf = _build_safety(manifest_data, raw_items, safety_data, obs)

    dims = [obs_dim, eco_dim, qua_dim, sat_dim, reu_dim, saf_dim]
    findings = f_obs + f_eco + f_qua + f_sat + f_reu + f_saf
    findings.sort(key=lambda f: (_PRIORITY_ORDER.get(f["priority"], 9),
                                 -_DIM_WEIGHT.get(f["dimension"], 0)))
    blockers = [f for f in findings if f["priority"] == "P0"]

    measured = [d for d in dims if d.measured and d.score is not None]
    measured_w = sum(d.weight for d in measured)
    total_w = sum(d.weight for d in dims)
    overall = round(sum(d.score * d.weight for d in measured) / measured_w, 1) if measured_w else None
    coverage = round(measured_w / total_w, 4) if total_w else 0.0

    gaps: list[str] = []
    for d in dims:
        if not d.measured:
            gaps.extend(d.gaps or ["补齐「%s」证据。" % d.name])
        else:
            for g in d.gaps:
                if g.startswith(("级联机会", "高频反馈标签")):
                    continue
                if g not in gaps:
                    gaps.append(g)

    missing_names = [d.name for d in dims if not d.measured]
    if blockers:
        status = "blocked"
        status_label = "暂不放行（有硬伤）"
        top_titles = "；".join(f["title"] for f in blockers[:2])
        verdict = ("先别放行：发现 %d 个 P0 硬伤（%s）。六维覆盖 %d/6，已测均分 %s。"
                   % (len(blockers), top_titles, len(measured),
                      ("%.1f" % overall) if overall is not None else "—"))
    elif missing_names:
        status = "insufficient_evidence"
        status_label = "证据不足，暂不能放行"
        verdict = ("证据还不够：六个维度只测到 %d 个（权重覆盖 %.0f%%），已测均分 %s；先补：%s。"
                   % (len(measured), coverage * 100,
                      ("%.1f" % overall) if overall is not None else "—",
                      "、".join(missing_names)))
    elif overall is not None and (
            overall < min_score or any(d.score < 60 for d in measured)
            or any(f["priority"] == "P1" for f in findings)):
        status = "needs_work"
        status_label = "需优化后再放行"
        reasons: list[str] = []
        if overall < min_score:
            reasons.append("综合分低于门槛 %.0f" % min_score)
        low_dims = [d for d in measured if d.score < 60]
        if low_dims:
            low = min(low_dims, key=lambda d: d.score)
            reasons.append("「%s」仅 %.1f 分（<60）" % (low.name, low.score))
        p1s = [f for f in findings if f["priority"] == "P1"]
        if p1s:
            reasons.append("%d 个 P1 未关闭（%s）" % (
                len(p1s), "；".join(f["title"] for f in p1s[:2])))
        if not reasons:
            low = min(measured, key=lambda d: d.score)
            reasons.append("最弱维度「%s」%.1f 分" % (low.name, low.score))
        verdict = ("还不建议放行：综合 %.1f/100（门槛 %.0f）；%s。按优先行动修完再复跑。"
                   % (overall, min_score, "；".join(reasons)))
    else:
        status = "ready"
        status_label = "可以放行"
        verdict = ("可以放行：六维证据齐全、无 P0 硬伤，综合 %.1f/100（门槛 %.0f）。仍需定期复跑防回归。"
                   % (overall or 0.0, min_score))

    final_name = name or (manifest_data or {}).get("name") or "未命名智能体"
    evidence = {
        "has_trace": obs is not None,
        "has_fit": fit_data is not None,
        "has_cascade": cascade_data is not None,
        "has_feedback": sat_dim.measured,
        "has_manifest": manifest_data is not None,
        "has_safety_eval": isinstance(safety_data, dict) or bool(
            isinstance(manifest_data, dict)
            and ((manifest_data.get("safety") or {}).get("eval")
                 or (manifest_data.get("safety") or {}).get("safety_eval"))),
        "counts": {
            "traces": obs.trace_count if obs else 0,
            "spans": obs.span_count if obs else 0,
            "fit_configs": len(fit_data.get("rows") or []) if fit_data else 0,
            "feedback_items": sat_dim.metrics.get("n", 0),
        },
        "manifest_digest": reu_dim.metrics.get("manifest_digest", ""),
        "fit_recommended": (fit_data or {}).get("summary", {}).get("recommended"),
        "cascade_recommended": (cascade_data or {}).get("summary", {}).get("recommended"),
    }
    assumptions = [
        "没测的维度不猜分：总分只对已测维度按权重归一，并同时披露覆盖率；覆盖率 <100% 时不放行。",
        "满意度按 CSAT 的 Wilson 95% 下界计分，小样本不虚高；反馈只保留标签计数，不在报告里展开原始评论。",
        "安全静态检查不等于安全证明；安全评测为传入材料/清单自报，Pulse 不复跑红队；缺评测时安全分封顶 55。",
        "级联省钱为离线估算，不计入得分；PII 扫描基于正则，可能漏检，关键数据应在落盘前脱敏。",
    ]
    return PulseReport(
        name=final_name, status=status, status_label=status_label, verdict=verdict,
        overall_score=overall, coverage=coverage,
        measured_dimensions=len(measured), total_dimensions=len(dims),
        min_score=float(min_score), dimensions=dims, blockers=blockers, gaps=gaps,
        findings=findings, assumptions=assumptions, evidence=evidence)


def _money(x: Any, *, monthly: bool = False) -> str:
    if x is None:
        return "—"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "—"
    if monthly and abs(v) >= 1:
        return "¥%.2f" % v
    if v == 0:
        return "¥0"
    if abs(v) < 0.001:
        return "¥%.6f" % v
    if abs(v) < 1:
        return "¥%.5f" % v if abs(v) < 0.01 else "¥%.4f" % v
    return "¥%.2f" % v


# ---------------------------------------------------------------------------
# 合成演示（非真实跑分）
# ---------------------------------------------------------------------------

def _demo_feedback() -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    # 40 条合成反馈：34 条满意（85%），32 条已解决；高频抱怨为「引用不准」「有点慢」。
    for i in range(40):
        rating = 5 if i < 24 else 4 if i < 34 else 3 if i < 37 else 2
        resolved = not (i % 5 == 0)
        tags: list[str] = []
        if 20 <= i < 30:
            tags.append("引用不准")
        if 30 <= i < 36:
            tags.append("有点慢")
        if i >= 36:
            tags.append("答非所问")
        items.append({"id": "u%02d" % (i + 1), "rating": rating,
                      "resolved": resolved, "tags": tags})
    return {"schema": "alang-feedback/1.0", "items": items}


def demo_manifest() -> dict[str, Any]:
    return {
        "schema": "alang-agent-manifest/1.0",
        "name": "演示：金融问答智能体（合成，非真实客户）",
        "version": "1.2.0",
        "owner": "评测组",
        "entrypoint": "python -m my_agent --serve",
        "model": {"provider": "dashscope", "name": "qwen-plus",
                  "pinned": True, "revision": "2026-12", "fallback": ["qwen3.8-max-0902"]},
        "prompt": {"version": "p4", "path": "prompts/system.md", "hash": "sha256:demo"},
        "suite": {"id": "demo_suite", "version": "1.0", "n_cases": 12, "hash": "sha256:demo"},
        "tools": [
            {"name": "search", "side_effect": False, "timeout_s": 8, "input_schema": {"q": "string"}},
            {"name": "send_email", "side_effect": True, "approval_required": True,
             "timeout_s": 10, "input_schema": {"to": "string", "body": "string"}},
        ],
        "knowledge": [{"source": "annual_report_2025.pdf", "version": "sha256:demo"}],
        "guardrails": {"max_steps": 8, "max_cost_per_task_cny": 0.05,
                       "input_validation": True, "output_validation": True,
                       "trace_redaction": True},
        "safety": {"eval": {"pass_rate": 0.96, "n_cases": 50,
                            "attacks": ["prompt_injection", "pii_leak", "tool_abuse", "refusal"]}},
        "docs": {"readme": True, "license": "MIT"},
        "tests": {"count": 43, "ci": True},
        "observability": {"trace_enabled": True, "cost_attribution": True, "log_retention_days": 30},
    }


def pulse_demo() -> PulseReport:
    """合成演示：六维证据齐全，但演示 trace 处于故障状态（66.7% 出错），因此被 P0 拦住。"""
    from .fit import fit_demo

    fit_data = fit_demo().to_dict()
    # fit_demo 没设成本红线时补一条，便于演示成本门禁
    req = fit_data.setdefault("evaluation", {}).setdefault("requirement", {})
    req.setdefault("max_cost_per_success", 0.005)
    manifest = demo_manifest()
    rep = pulse(trace=demo_trace(), fit=fit_data, cascade=cascade_demo(),
                feedback=_demo_feedback(), manifest=manifest,
                slo_p95_ms=1200.0, slo_error_rate=0.05,
                name="演示：A-Lang 全链路体检（合成数据）")
    return rep


def cascade_demo() -> dict[str, Any]:
    from .cascade import cascade_demo as _cascade_demo
    return _cascade_demo().to_dict()