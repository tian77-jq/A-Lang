"""smoke_v16 —— A语言 意图识别小模型（任务规范 + 数据集 + 三级后端）。

覆盖（纯标准库，不依赖 torch）：
- INTENT_ACTIONS 7 类动作定义
- build_intent_prompt 提词（含全部动作名）
- parse_intent_label 解析（含 kb_eval 子串陷阱、垃圾输出返回 None）
- parse_intent 三级后端回退（local_model 不存在 → 回退启发式并记录错误）
- 意图数据集（data/intent/*.jsonl）标签空间、切分、模板隔离
"""
import json
import os
from collections import Counter
from pathlib import Path

os.environ.setdefault("ALANG_LOCAL_ONLY", "1")  # 测试确定性：不依赖真实网络/云端

import alang
from alang.intent_model import (INTENT_ACTIONS, build_intent_prompt,
                                parse_intent_label)

DATA = Path(__file__).resolve().parents[1] / "data" / "intent"


def test_actions():
    assert INTENT_ACTIONS == ("compare", "press", "chunk", "kb_eval",
                              "eval", "diagnose", "list"), INTENT_ACTIONS
    # 语言侧在 0.19.1 新增 algos（「有哪些算法」原被 list 抢走）；
    # 本地 7 类小模型没有该标签的训练样本，故模型标签空间**刻意不扩**——
    # 不假装「能识别」，只如实记录这条差异。
    # 0.19.10 又新增 tune（调参扫描）与 review（架构与产品评审），
    # observe（可观测性体检），同样不在本地 7 类标签空间内。
    assert [a for a in alang.ACTIONS if a not in INTENT_ACTIONS] == [
        "algos", "tune", "review", "observe"], alang.ACTIONS
    assert all(a in alang.ACTIONS for a in INTENT_ACTIONS), alang.ACTIONS


def test_prompt():
    p = build_intent_prompt("帮我比较 A 和 B")
    for a in INTENT_ACTIONS:
        assert a in p, "提词缺动作 %s" % a
    assert "帮我比较 A 和 B" in p


def test_parse():
    for a in INTENT_ACTIONS:
        assert parse_intent_label(a) == a
        assert parse_intent_label("  %s  " % a) == a
    # kb_eval 含 eval 子串，必须解析成 kb_eval
    assert parse_intent_label("kb_eval") == "kb_eval"
    assert parse_intent_label("  kb_eval\n") == "kb_eval"
    # 垃圾输出 / 空 → None（不猜）
    assert parse_intent_label("") is None
    assert parse_intent_label("不知道") is None
    assert parse_intent_label("随机文本") is None


def test_parse_intent_fallback():
    import alang.nl as nl

    # 隔离：屏蔽云端点（本机配置了 api key），只测本地小模型回退
    orig = nl.resolve_diagnose
    nl.resolve_diagnose = lambda *a, **k: (None, None, "deepseek-chat", "test")
    try:
        # local_model 指向不存在路径 → 回退启发式，错误如实记录
        it2 = alang.parse_intent("压测一下 mock", local_model="D:/nonexistent-model")
        assert it2.action in INTENT_ACTIONS
        assert "local_model_error" in it2.raw, it2.raw
        assert it2.source.startswith("heuristic")
    finally:
        nl.resolve_diagnose = orig


def test_dataset():
    train = [json.loads(l) for l in (DATA / "alang_intent_train__v1.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    dev = [json.loads(l) for l in (DATA / "alang_intent_dev__v1.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    test = [json.loads(l) for l in (DATA / "alang_intent_test__v1.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]

    assert len(train) > 500, "训练集过小 %d" % len(train)
    # 7 类齐全
    for rows, name in ((train, "train"), (dev, "dev"), (test, "test")):
        labels = Counter(r["label"] for r in rows)
        assert set(labels) == set(INTENT_ACTIONS), "%s 缺类 %s" % (name, labels)
    # 每类 train 至少 50 条
    tr = Counter(r["label"] for r in train)
    assert min(tr.values()) >= 50, "train 类不均衡 %s" % dict(tr)
    # 字段完整性 + 标签合法性
    for r in train[:50] + test[:20]:
        assert r["label"] in INTENT_ACTIONS
        assert r["text"].strip()
        assert r["label_source"] == "rule"
    # 模板级隔离：train 与 test 的 (scenario, template) 不相交
    def tmpl(rows):
        return {(r["meta"]["scenario"], r["meta"].get("template")) for r in rows}
    assert not (tmpl(train) & tmpl(test)), "train/test 模板泄漏"
    # test 全部是 holdout
    assert all("holdout" in r["tags"] for r in test)


def test_local_intent_real():
    """真实本地小模型推理：adapter + torch 就绪才测，否则明确跳过（不假装通过）。

    用 XPU 解释器运行本脚本才会执行（标准库 python 无 torch，会 skip）。
    """
    adapter = "D:/llm-finetune/out/alang-intent-0.6b-v2"
    base = "D:/llm-finetune/models/Qwen3-0.6B"
    if not Path(adapter, "adapter_config.json").exists():
        print("  [skip] adapter 未产出，跳过真实推理")
        return
    try:
        import torch  # noqa: F401
    except ImportError:
        print("  [skip] 无 torch，跳过真实推理（用 XPU 解释器可测）")
        return
    from alang.intent_model import local_intent
    it = local_intent("帮我比较 langgraph 和 llamaindex",
                      model_path=base, adapter_path=adapter)
    assert it.action in INTENT_ACTIONS, it.action
    assert it.source == "local_model"
    assert it.raw.get("reply") is not None
    print("  真实推理: %r -> %s (source=%s)" %
          ("帮我比较 langgraph 和 llamaindex", it.action, it.source))


def main():
    test_actions()
    test_prompt()
    test_parse()
    test_parse_intent_fallback()
    test_dataset()
    test_local_intent_real()
    print("smoke_v16: PASS (5 组 + 真实推理按环境执行)")


if __name__ == "__main__":
    main()
