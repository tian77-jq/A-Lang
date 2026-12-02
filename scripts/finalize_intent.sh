#!/usr/bin/env bash
# 意图微调训练完成后的一键收尾：评估 base/tuned → 生成模型卡 → XPU 环境真实推理验证。
# 从 /d/A-Lang 运行：bash scripts/finalize_intent.sh
set -euo pipefail
PY=/d/llm-finetune/.venv-xpu/Scripts/python.exe
ADAPTER=D:/llm-finetune/out/alang-intent-0.6b-v2
BASE=D:/llm-finetune/models/Qwen3-0.6B
TEST=D:/A-Lang/data/intent/alang_intent_test__v1.jsonl
export PYTHONPATH='D:\A-Lang'${PYTHONPATH:+:$PYTHONPATH}

echo "===== 1/4 评估基座（base-only） ====="
cd /d/llm-finetune
"$PY" evaluate_intent.py --base-only --data "$TEST" --out out/intent_eval_base.json

echo "===== 2/4 评估微调（tuned） ====="
"$PY" evaluate_intent.py --adapter "$ADAPTER" --data "$TEST" --out out/intent_eval.json

echo "===== 3/4 生成模型卡 ====="
cd /d/A-Lang
python scripts/emit_intent_modelcard.py \
  --meta /d/llm-finetune/out/alang-intent-0.6b-v2/train_meta.json \
  --eval /d/llm-finetune/out/intent_eval.json \
  --out docs/INTENT_MODEL_CARD.md \
  --name alang-intent-0.6b-v2

echo "===== 4/4 XPU 环境真实推理验证 ====="
cd /d/A-Lang
"$PY" tests/smoke_v16.py

echo "===== 全部完成 ====="
