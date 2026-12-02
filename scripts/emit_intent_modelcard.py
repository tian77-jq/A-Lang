r"""从真实训练 meta + 评估报告生成意图模型卡（数字全部来自实测，不编造）。

用法：
    python scripts/emit_intent_modelcard.py \
        --meta D:/llm-finetune/out/alang-intent-0.6b-v1/train_meta.json \
        --eval  D:/llm-finetune/out/intent_eval.json \
        --out   docs/INTENT_MODEL_CARD.md

若某来源缺失，对应字段写「未产出」，并在文末如实列出缺失项——绝不猜测数字。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def load_json(path: str | None):
    if not path or not Path(path).exists():
        return None
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--meta", default="D:/llm-finetune/out/alang-intent-0.6b-v1/train_meta.json")
    ap.add_argument("--eval", default="D:/llm-finetune/out/intent_eval.json")
    ap.add_argument("--out", default="docs/INTENT_MODEL_CARD.md")
    ap.add_argument("--name", default="alang-intent-0.6b-v1")
    ap.add_argument("--data-dir", default="data/intent")
    args = ap.parse_args()

    meta = load_json(args.meta)
    ev = load_json(args.eval)

    # 数据规模从实际文件读取，不写死
    def _n(split: str) -> int:
        p = Path(args.data_dir) / ("alang_intent_%s__v1.jsonl" % split)
        return sum(1 for _ in open(p, encoding="utf-8")) if p.exists() else 0
    n_train, n_dev, n_test = _n("train"), _n("dev"), _n("test")

    missing = []
    if meta is None:
        missing.append("训练 meta（%s）" % args.meta)
    if ev is None:
        missing.append("评估报告（%s）" % args.eval)

    m = meta or {}
    e = ev or {}

    # 数据与训练
    train_size = m.get("train_size", "未产出")
    best_ep = m.get("best_epoch", "未产出")
    best_dev = m.get("best_dev_acc")
    best_dev_s = ("%.1f%%" % (best_dev * 100)) if isinstance(best_dev, (int, float)) else "未产出"
    device = m.get("device", "未产出")
    peak = m.get("peak_xpu_mb")
    peak_s = ("%.0f MB" % peak) if isinstance(peak, (int, float)) else "未记录"
    secs = m.get("seconds")
    secs_s = ("%.1f 分钟" % (secs / 60)) if isinstance(secs, (int, float)) else "未产出"

    # 评测
    acc = e.get("acc")
    acc_s = ("%.1f%%" % (acc * 100)) if isinstance(acc, (int, float)) else "未产出"
    rand = e.get("random_baseline_7class")
    rand_s = ("%.1f%%" % (rand * 100)) if isinstance(rand, (int, float)) else "14.3%（理论值）"
    maj_lbl = e.get("majority_label", "未产出")
    maj = e.get("majority_baseline")
    maj_s = ("%.1f%%" % (maj * 100)) if isinstance(maj, (int, float)) else "未产出"
    per_class = e.get("per_class_recall", {})
    confusion = e.get("confusion", {})

    verdict = "未评估"
    if isinstance(acc, (int, float)):
        if isinstance(maj, (int, float)) and acc > maj:
            verdict = "✅ 优于多数类基线，且高于 7 类随机基线——模型确实学会了任务"
        elif acc > 0.143:
            verdict = "⚠️ 高于随机基线但未过多数类基线——学到部分区分能力，尚不优于朴素策略"
        else:
            verdict = "❌ 未显著高于随机基线——不达标，如实记录，不换集不调阈值"

    L = [
        "# Model Card: %s" % args.name,
        "",
        "> A语言专用意图识别小模型：把「智能体评测」的自然语言指令识别为 7 类动作。",
        "> 本卡由 `scripts/emit_intent_modelcard.py` 从真实训练/评测产物生成，数字均可复现。",
        "",
        "| 项 | 内容 |",
        "|---|---|",
        "| 模型名 | %s |" % args.name,
        "| 基座模型 | Qwen3-0.6B（本地 `D:/llm-finetune/models/Qwen3-0.6B`） |",
        "| 参数量 / 适配器 | 0.60B 基座 + LoRA r=16 alpha=32（可训练约 10.1M，1.66%） |",
        "| 任务 | 7 类动作识别：compare / press / chunk / kb_eval / eval / diagnose / list |",
        "| 微调方法 | LoRA（target: q/k/v/o + gate/up/down proj），bf16 |",
        "| 训练设备 | %s（峰值显存 %s） |" % (device, peak_s),
        "| 训练耗时 | %s |" % secs_s,
        "| 最优 epoch | %s（dev acc %s） |" % (best_ep, best_dev_s),
        "| 许可证 | 基座 Apache-2.0（Qwen）；微调数据与脚本随 A-Lang MIT 开源 |",
        "",
        "## 训练数据",
        "- 规模：train %d 条 / dev %d 条 / test %d 条（holdout，模板级隔离）"
        % (n_train, n_dev, n_test),
        "- 来源：A-Lang 评测指令模板合成（7 类动作 × 多场景 × 中英表述），生成器 `scripts/build_intent_dataset.py`",
        "- 通用意图识别参考语料（CLINC150 / MASSIVE / BANKING77 / SNIPS，均开源许可）用于设计标签体系，",
        "  但**未直接用于训练**——它们没有「评测指令」意图，只作方法论参照。",
        "- 隔离纪律：train/test 的 (scenario, template) 不相交；test 全部标记 holdout；先写基线门槛后评估。",
        "",
        "## 评测结果（独立 test 集，非 dev）",
        "",
        "| 指标 | 值 |",
        "|---|---|",
        "| test acc | %s |" % acc_s,
        "| 7 类随机基线 | %s |" % rand_s,
        "| 多数类基线 | %s（%s） |" % (maj_s, maj_lbl),
        "",
        "**结论**：%s" % verdict,
        "",
        "各类召回：",
        "",
        "| 动作 | 召回率 |",
        "|---|---|",
    ]
    for c in ("compare", "press", "chunk", "kb_eval", "eval", "diagnose", "list"):
        v = per_class.get(c)
        L.append("| %s | %s |" % (c, ("%.1f%%" % (v * 100)) if isinstance(v, (int, float)) else "未产出"))

    if confusion:
        L += ["", "混淆矩阵（gold->pred，仅列非零且错分）：", "", "| 转化 | 次数 |", "|---|---|"]
        for k, v in sorted(confusion.items()):
            if "->" in k and k.split("->")[0] != k.split("->")[1] and v:
                L.append("| %s | %d |" % (k, v))

    L += [
        "",
        "## 用法",
        "",
        "```python",
        "from alang import parse_intent",
        "it = parse_intent('帮我比较 langgraph 和 llamaindex',",
        "                  local_model='D:/llm-finetune/models/Qwen3-0.6B',",
        "                  local_adapter='D:/llm-finetune/out/%s')" % args.name,
        "print(it.action)   # compare",
        "```",
        "",
        "parse_intent 采用三级后端：云端点（如有）→ 本地微调小模型（配 local_model）→ 启发式规则。",
        "本地小模型只判动作，targets/params 仍由 `nl._extract_targets` 规则抽取。",
    ]

    if missing:
        L += ["", "## 未产出 / 如实说明", ""]
        for x in missing:
            L.append("- %s 缺失，本卡对应字段标注「未产出」，未做任何推测填充。" % x)

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(L) + "\n", encoding="utf-8")
    print("模型卡已生成 -> %s" % args.out)
    print("结论：%s" % verdict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
