"""A语言 评测中心（bench）—— 数据集 / 大模型标注 / 统一指标 / 可信度 / 代码可执行性验证。

对齐 docs/A_LANG_VISION.md §10「评测中心」：一站式评测数据与指标闭环。

核心能力：
1. Dataset —— 评测数据集管理：加载/保存 JSONL、统计、分层切分（train/dev/test）。
2. label_intents —— 用大模型（云端 API）给原始指令打意图标签（数据标注）。
3. evaluate_intent —— 用本地微调小模型跑已标注数据集，算准确率/各类 F1/混淆矩阵，
   「意图识别模型识别得怎么样」的可复现数字。
4. trust_report —— 评测可信度：准确率 + 置信度校准误差（ECE）+ 置信度-准确率缺口，
   回答「评测的可信度谁来保证」。
5. verify_code / verify_across_environments —— 大模型生成代码的可执行性验证：
   真跑一遍（子进程），跨多个 Python 环境验证「说得对 ≠ 跑得通」。

语言本体纯标准库；evaluate_intent 只在真正跑本地小模型时才惰性 import torch。
"""
from __future__ import annotations

import json
import random
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


# --------------------------------------------------------------------------
# 1. Dataset —— 评测数据集管理
# --------------------------------------------------------------------------
@dataclass
class Dataset:
    """评测数据集：行内规范字段 {id, text, label, meta}。"""

    rows: list[dict[str, Any]] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, i: int) -> dict[str, Any]:
        return self.rows[i]

    # ---- IO ----
    @classmethod
    def load(cls, path: str | Path) -> "Dataset":
        p = Path(path)
        rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()
                if l.strip()]
        return cls(rows)

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in self.rows)
                     + "\n", encoding="utf-8")
        return p

    @classmethod
    def from_texts(cls, texts: Iterable[str], labels: Iterable[str] | None = None,
                   *, source: str = "user") -> "Dataset":
        labels = list(labels) if labels is not None else [None] * len(list(texts))
        rows = [{"id": "r%04d" % i, "text": t, "label": lb,
                 "label_source": source, "meta": {}}
                for i, (t, lb) in enumerate(zip(texts, labels))]
        return cls(rows)

    # ---- 访问 ----
    def texts(self) -> list[str]:
        return [r["text"] for r in self.rows]

    def labels(self) -> list[str | None]:
        return [r.get("label") for r in self.rows]

    def stats(self) -> dict[str, Any]:
        from collections import Counter
        cnt = Counter(r.get("label") for r in self.rows)
        return {"n": len(self.rows), "labels": dict(cnt),
                "keys": sorted({k for r in self.rows for k in r})}

    # ---- 分层切分 ----
    def split(self, train: float = 0.8, dev: float = 0.1, test: float = 0.1,
              seed: int = 2027, stratify: str = "label") -> tuple["Dataset", "Dataset", "Dataset"]:
        """按 label 分层切分成 train/dev/test，保证各类比例一致（评测可信度前提）。"""
        assert abs(train + dev + test - 1.0) < 1e-6, "比例之和须为 1"
        rng = random.Random(seed)
        by_label: dict[str, list[dict]] = {}
        for r in self.rows:
            by_label.setdefault(str(r.get(stratify)), []).append(r)
        tr, dv, te = [], [], []
        for group in by_label.values():
            g = group[:]
            rng.shuffle(g)
            n = len(g)
            n_tr, n_dv = int(n * train), int(n * (train + dev))
            tr += g[:n_tr]
            dv += g[n_tr:n_dv]
            te += g[n_dv:]
        return Dataset(tr), Dataset(dv), Dataset(te)


# --------------------------------------------------------------------------
# 2. label_intents —— 大模型数据标注
# --------------------------------------------------------------------------
def label_intents(texts: Iterable[str], *, base_url: str | None = None,
                  api_key: str | None = None, model: str | None = None,
                  provider: str | None = None, timeout: float = 15.0,
                  limit: int | None = None) -> list[dict[str, Any]]:
    """用大模型给原始指令打意图标签（评测数据标注）。

    返回 [{text, label, source, confidence, raw|error}]；source 如实标注：
    - "llm"：云端大模型标注成功
    - "error"：标注失败（无 key / 网络错 / 超时），label=None，不虚报

    云端用 DeepSeek-V4-Pro 级别模型（config.resolve_diagnose 默认），
    可传 base_url/api_key/model/provider 覆盖。
    """
    from .config import resolve_diagnose
    from .nl import _api_intent

    b, k, m, _src = resolve_diagnose(base_url, api_key, model, provider)
    texts = list(texts)
    if limit:
        texts = texts[:limit]
    out: list[dict[str, Any]] = []
    for t in texts:
        try:
            it = _api_intent(t, b, k, m, timeout)
            out.append({"text": t, "label": it.action, "source": "llm",
                        "confidence": it.confidence, "raw": it.raw})
        except Exception as exc:  # noqa: BLE001
            out.append({"text": t, "label": None, "source": "error",
                        "confidence": 0.0,
                        "error": "%s: %s" % (type(exc).__name__, exc)})
    return out


# --------------------------------------------------------------------------
# 3. evaluate_intent —— 意图识别小模型评测（指标 + 混淆矩阵）
# --------------------------------------------------------------------------
@dataclass
class IntentEvalReport:
    """意图识别评测报告：准确率 + 各类 P/R/F1 + 混淆矩阵 + 错误样例。"""

    accuracy: float = 0.0
    n: int = 0
    per_class: dict[str, dict[str, float]] = field(default_factory=dict)
    confusion: dict[str, int] = field(default_factory=dict)
    errors: list[dict[str, Any]] = field(default_factory=list)
    model_path: str = ""
    adapter_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"accuracy": self.accuracy, "n": self.n,
                "per_class": self.per_class, "confusion": self.confusion,
                "errors": self.errors, "model_path": self.model_path,
                "adapter_path": self.adapter_path}


def evaluate_intent(dataset: Dataset, *, model_path: str,
                    adapter_path: str | None = None, device: str = "auto",
                    limit: int | None = None) -> IntentEvalReport:
    """用本地微调小模型跑一遍已标注数据集，产出可复现指标。

    - dataset: Dataset（rows 含 text + label，label 为 7 类动作之一）
    - 惰性 import torch；无 torch 或模型缺失时抛异常（如实，不假装通过）。
    """
    from .intent_model import INTENT_ACTIONS, local_intent

    rows = dataset.rows if isinstance(dataset, Dataset) else dataset
    if limit:
        rows = rows[:limit]

    golds: list[str] = []
    preds: list[str | None] = []
    errors: list[dict[str, Any]] = []
    for r in rows:
        gold = str(r.get("label"))
        golds.append(gold)
        try:
            it = local_intent(r["text"], model_path=model_path,
                              adapter_path=adapter_path, device=device)
            preds.append(it.action)
        except Exception as exc:  # noqa: BLE001
            preds.append(None)
            errors.append({"id": r.get("id"), "text": r["text"], "gold": gold,
                           "error": "%s: %s" % (type(exc).__name__, exc)})

    correct = sum(1 for g, p in zip(golds, preds) if g == p)
    n = len(rows)
    acc = correct / n if n else 0.0

    # 各类 P/R/F1
    per_class: dict[str, dict[str, float]] = {}
    for a in INTENT_ACTIONS:
        tp = sum(1 for g, p in zip(golds, preds) if g == a and p == a)
        fp = sum(1 for g, p in zip(golds, preds) if g != a and p == a)
        fn = sum(1 for g, p in zip(golds, preds) if g == a and p != a)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        per_class[a] = {"precision": round(prec, 4), "recall": round(rec, 4),
                        "f1": round(f1, 4), "n": sum(1 for g in golds if g == a)}

    # 混淆矩阵（gold->pred，仅非对角非零）
    confusion: dict[str, int] = {}
    for g, p in zip(golds, preds):
        if p is not None and g != p:
            confusion["%s->%s" % (g, p)] = confusion.get("%s->%s" % (g, p), 0) + 1

    return IntentEvalReport(accuracy=round(acc, 4), n=n, per_class=per_class,
                            confusion=confusion, errors=errors,
                            model_path=model_path, adapter_path=adapter_path)


# --------------------------------------------------------------------------
# 4. trust_report —— 评测可信度（准确率 + 校准 + 置信度缺口）
# --------------------------------------------------------------------------
def trust_report(predictions: list[str], labels: list[str],
                 confidences: list[float] | None = None,
                 n_bins: int = 10) -> dict[str, Any]:
    """评测可信度报告：回答「评测的数字可信吗」。

    - accuracy：整体准确率
    - ece：期望校准误差（Expected Calibration Error），置信度与准确率越一致越小
    - confidence_gap：平均置信度 - 准确率（>0 表示模型过度自信）
    - bins：每档置信度的样本数、实际准确率（供校准曲线）
    """
    n = len(labels)
    if n == 0:
        return {"accuracy": 0.0, "ece": 0.0, "confidence_gap": 0.0, "bins": []}
    if confidences is None:
        confidences = [1.0] * n

    correct = [1.0 if p == g else 0.0 for p, g in zip(predictions, labels)]
    acc = sum(correct) / n
    avg_conf = sum(confidences) / n

    # 分箱计算 ECE
    pairs = sorted(zip(confidences, correct))
    bins: list[dict[str, Any]] = []
    ece = 0.0
    for i in range(n_bins):
        lo = i / n_bins
        hi = (i + 1) / n_bins
        seg = [c for conf, c in pairs if lo <= conf < hi] or (
            [c for conf, c in pairs if conf >= hi] if i == n_bins - 1 else [])
        if not seg:
            continue
        conf_mean = statistics.fmean([conf for conf, c in pairs if lo <= conf < hi]) \
            if i < n_bins - 1 else statistics.fmean([conf for conf, c in pairs if conf >= lo])
        acc_bin = sum(seg) / len(seg)
        bins.append({"lo": round(lo, 2), "hi": round(hi, 2), "n": len(seg),
                     "conf_mean": round(conf_mean, 4), "acc": round(acc_bin, 4)})
        ece += (len(seg) / n) * abs(conf_mean - acc_bin)

    return {"accuracy": round(acc, 4), "ece": round(ece, 4),
            "confidence_gap": round(avg_conf - acc, 4), "n": n, "bins": bins}


# --------------------------------------------------------------------------
# 5. 代码可执行性验证（大模型生成代码「跑一遍是否真的能跑通」）
# --------------------------------------------------------------------------
@dataclass
class ExecReport:
    """一次代码执行的验证结果。"""

    ran: bool
    exit_code: int | None
    stdout: str
    stderr: str
    elapsed_ms: float
    python: str
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"ran": self.ran, "exit_code": self.exit_code,
                "stdout": self.stdout[-2000:], "stderr": self.stderr[-2000:],
                "elapsed_ms": self.elapsed_ms, "python": self.python,
                "error": self.error}


def verify_code(code: str, *, python: str | None = None, timeout: int = 30,
                cwd: str | Path | None = None) -> ExecReport:
    """把一段代码写到临时文件，用子进程真跑一遍，验证可执行性。

    - ran=True 且 exit_code==0 才算「跑得通」。
    - 会捕获 stdout/stderr，跑不通时如实记录退出码与报错（大模型「胡说」的代码现原形）。
    """
    python = python or sys.executable
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "_alang_check.py"
        f.write_text(code, encoding="utf-8")
        t0 = time.perf_counter()
        try:
            proc = subprocess.run([python, str(f)], capture_output=True,
                                  text=True, timeout=timeout, cwd=str(cwd) if cwd else None)
            ran = proc.returncode == 0
            return ExecReport(ran=ran, exit_code=proc.returncode,
                              stdout=proc.stdout or "", stderr=proc.stderr or "",
                              elapsed_ms=round((time.perf_counter() - t0) * 1000, 2),
                              python=python)
        except subprocess.TimeoutExpired as exc:
            return ExecReport(ran=False, exit_code=None,
                              stdout=(exc.stdout or "") if isinstance(exc.stdout, str) else "",
                              stderr="超时（>%ds）" % timeout,
                              elapsed_ms=round((time.perf_counter() - t0) * 1000, 2),
                              python=python, error="timeout")
        except Exception as exc:  # noqa: BLE001
            return ExecReport(ran=False, exit_code=None, stdout="", stderr="",
                              elapsed_ms=round((time.perf_counter() - t0) * 1000, 2),
                              python=python, error="%s: %s" % (type(exc).__name__, exc))


def verify_across_environments(code: str, pythons: Iterable[str] | None = None,
                               *, timeout: int = 30,
                               cwd: str | Path | None = None) -> list[ExecReport]:
    """跨多个 Python 环境验证代码可执行性（适配「不同环境跑不通」的坑）。

    pythons：可执行文件列表；缺省自动探测当前解释器 + 常见版本。
    返回每个环境的 ExecReport（哪个环境跑不通一目了然）。
    """
    if pythons is None:
        pythons = _discover_pythons()
    return [verify_code(code, python=p, timeout=timeout, cwd=cwd) for p in pythons]


def _discover_pythons() -> list[str]:
    """探测本机可用的 Python 解释器（用于跨环境可执行性验证）。"""
    found: list[str] = [sys.executable]
    import shutil
    for name in ("python3", "python", "py"):
        p = shutil.which(name)
        if p and p not in found:
            found.append(p)
    return found


# --------------------------------------------------------------------------
# 6. latency_stats —— 统一延迟指标（评测「延迟」类指标）
# --------------------------------------------------------------------------
def latency_stats(latencies: Iterable[float]) -> dict[str, Any]:
    """把一组延迟样本（ms）汇总为统一指标：n/min/max/mean/p50/p95/p99。

    百分位用线性插值（与 numpy.percentile 默认一致，业界标准）。
    """
    xs = sorted(float(x) for x in latencies)
    if not xs:
        return {"n": 0}
    def pct(p: float) -> float:
        if len(xs) == 1:
            return round(xs[0], 3)
        pos = (len(xs) - 1) * p
        lo = int(pos)
        hi = min(lo + 1, len(xs) - 1)
        frac = pos - lo
        return round(xs[lo] + (xs[hi] - xs[lo]) * frac, 3)
    return {"n": len(xs), "min": round(xs[0], 3), "max": round(xs[-1], 3),
            "mean": round(statistics.fmean(xs), 3),
            "p50": pct(0.50), "p95": pct(0.95), "p99": pct(0.99)}
