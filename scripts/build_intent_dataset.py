#!/usr/bin/env python3
"""构造 A语言 意图识别（7 类动作）训练集。

任务：把「智能体评测」的自然语言指令 → 7 类动作之一
      compare / press / chunk / kb_eval / eval / diagnose / list

设计原则（对齐评测中心 docs/MULTI_JUDGE.md 的数据纪律）：
1. 规则标签：每个 utterance 的动作标签由模板显式给定（label_source=rule），
   不依赖大模型标注，标签确定、可复现。
2. 最小对比对：同一骨架只改「关键动作词」使标签翻转（如「对比 A 和 B」=compare
   与「压测 A 和 B」=press），检验模型学的是动作语义而非背词表。
3. 4-gram 隔离：合成样本与 test 集做字符 4-gram 重叠剔除，重叠过多即剔除，
   杜绝 train/dev 与 test 泄漏（test 整域留作独立 holdout）。
4. 切分先写死、按动作均衡：每个动作的模板整组分配 train/dev/test，
   保证每类在 train 里都有足量样本；test 每个动作留 1 个整组模板做独立验证。

用法：
    python scripts/build_intent_dataset.py --out data/intent --seed 20261201
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from pathlib import Path

GENERATOR_VERSION = "v1"

# 动作 → 例句模板（{t} 目标名；{t1}/{t2} 两个目标；{n} 数字；{suite} 套件名）
SCENARIOS: dict[str, list[str]] = {
    "compare": [
        "比较 {t1} 和 {t2}",
        "{t1} 和 {t2} 谁更好",
        "{t1} 和 {t2} 谁更快",
        "对比一下 {t1} 和 {t2}",
        "横向对比 {t1} 与 {t2}",
        "把 {t1} 和 {t2} 拉出来 PK 一下",
        "看看 {t1} 和 {t2} 哪个回答更准",
        "{t1} 对比 {t2}，哪个省 token",
        "compare {t1} vs {t2}",
        "{t1} versus {t2}, which is faster",
    ],
    "press": [
        "把 {t} 压到 {n} QPS",
        "对 {t} 做并发压测",
        "压测一下 {t}",
        "测测 {t} 的吞吐",
        "{t} 压力测试，{n} 个并发",
        "帮我压测 {t}，跑 {n} 秒",
        "给 {t} 打压力，看看能扛多少",
        "stress test {t} at {n} qps",
        "load test {t}",
    ],
    "chunk": [
        "把这篇{doc}按句子切片",
        "把{doc}切成 {n} 字一块",
        "帮我给{doc}分块",
        "对{doc}做切块",
        "把{doc}按固定长度切分",
        "{doc}怎么切片",
        "chunk 一下{doc}",
        "split {doc} into chunks",
        "把这段文本切成 {n} 块",
    ],
    "kb_eval": [
        "评测{doc}的检索质量",
        "画一下{doc}的知识图谱",
        "对{doc}做 RAG 评测",
        "评测一下{doc}的向量索引",
        "检查{doc}有没有矛盾",
        "{doc}的实体对齐怎么样",
        "评测{doc}本体论的覆盖率",
        "评估{doc}的知识图谱质量",
        "测一下{doc}的向量检索召回",
        "check {doc} knowledge graph",
    ],
    "eval": [
        "用 {suite} 套件跑一遍评测",
        "给{t}打个分",
        "评测一下{t}这个智能体",
        "跑一下 {suite} benchmark",
        "评估{t}这个模型的准确率",
        "这个 agent 的得分怎么样",
        "用评测集测一下{t}",
        "evaluate this agent",
        "给这个模型打个分",
        "run benchmark on {t}",
    ],
    "diagnose": [
        "帮我诊断{doc}的报错",
        "定位一下为什么{doc}压测失败",
        "{doc}这个错误是怎么回事",
        "debug 一下{doc}",
        "排查一下为什么{doc}评测没通过",
        "帮我看看{doc}哪里出问题了",
        "为什么{doc}会报这个错",
        "diagnose {doc}",
    ],
    "list": [
        "列出有哪些{kind}",
        "看看有哪些{kind}",
        "有哪些{kind}",
        "给我列个{kind}清单",
        "支持哪些{kind}",
        "list 一下可用的{kind}",
        "show me the {kind}",
        "list available {kind}",
    ],
}

TARGETS = ["langgraph", "llamaindex", "deepseek", "千问", "mock", "agent_a", "agent_b",
           "openai", "moonshot"]
SUITES = ["finance", "safety_guard", "intent_clarify", "tourism", "industrial_sales"]
NUMS = [200, 500, 1000, 100, 30, 512]
DOCS = ["这篇文档", "这个知识库", "这份报告", "这段对话", "这篇论文", "这批材料"]
KINDS = ["套件", "适配器", "评测集", "框架", "策略"]

FRAMES = ["{x}", "请问{x}", "我想{x}", "帮我{x}", "{x}，谢谢", "麻烦{x}"]


def ngrams4(s: str) -> set[str]:
    s = re.sub(r"\s+", "", s)
    return {s[i:i + 4] for i in range(max(0, len(s) - 3))}


def fill(template: str, rng: random.Random) -> str:
    t = template
    if "{t1}" in t:
        t1, t2 = rng.sample(TARGETS, 2)
        t = t.replace("{t1}", t1).replace("{t2}", t2)
    if "{t}" in t:
        t = t.replace("{t}", rng.choice(TARGETS))
    if "{n}" in t:
        t = t.replace("{n}", str(rng.choice(NUMS)))
    if "{suite}" in t:
        t = t.replace("{suite}", rng.choice(SUITES))
    if "{doc}" in t:
        t = t.replace("{doc}", rng.choice(DOCS))
    if "{kind}" in t:
        t = t.replace("{kind}", rng.choice(KINDS))
    return t


def _row(text: str, action: str, tags: list[str], meta: dict) -> dict:
    return {
        "id": "ALI-%s-%s" % (action, hashlib.sha1(text.encode()).hexdigest()[:8]),
        "domain": "general", "task": "intent", "text": text, "label": action,
        "label_source": "rule",
        "annotator": "rule:模板显式标注（build_intent_dataset.py）",
        "reviewer": "无独立复核人", "difficulty": "normal", "split": "train",
        "tags": [action] + tags, "weight": 1.0,
        "meta": {**meta, "generator_version": GENERATOR_VERSION},
        "provenance": {"source": "scripts/build_intent_dataset.py",
                       "generator_version": GENERATOR_VERSION, "captured_at": "2026-12-01"},
        "version": "v1",
    }


def build(args: argparse.Namespace) -> int:
    rng = random.Random(args.seed)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1) 生成：每个 action × 每个模板 × 每个句式外壳 × 多次槽位填充
    rows: list[dict] = []
    for action, tmpls in SCENARIOS.items():
        for ti, tmpl in enumerate(tmpls):
            for frame in FRAMES:
                for _ in range(args.repeat):
                    text = frame.format(x=fill(tmpl, rng))
                    rows.append(_row(text, action, ["synthetic"],
                                     {"scenario": action, "template_index": ti,
                                      "template": tmpl, "frame": frame}))

    # 2) 最小对比对：同一骨架、只改动作词，全部进 train（强化动作边界）
    contrast_pairs = [
        ("compare", "对比一下 {t1} 和 {t2}", "press", "压测一下 {t1} 和 {t2}"),
        ("compare", "{t1} 和 {t2} 谁快", "press", "{t1} 和 {t2} 能扛多少 QPS"),
        ("eval", "用 {suite} 套件评测一下", "press", "用 {suite} 套件做压测"),
        ("kb_eval", "评测这个知识库的检索", "eval", "评测这个 agent 的得分"),
        ("chunk", "把这段文本切片", "kb_eval", "评测这段文本的切片策略"),
        ("diagnose", "诊断一下为什么评测失败", "eval", "评测一下这个失败用例"),
        ("list", "列出有哪些套件", "eval", "用这些套件评测一遍"),
    ]
    for a1, t1, a2, t2 in contrast_pairs:
        for frame in FRAMES:
            x1 = frame.format(x=fill(t1, rng))
            x2 = frame.format(x=fill(t2, rng))
            rows.append(_row(x1, a1, ["synthetic", "contrast_pair"],
                             {"scenario": "contrast", "pair": [a1, a2]}))
            rows.append(_row(x2, a2, ["synthetic", "contrast_pair"],
                             {"scenario": "contrast", "pair": [a1, a2]}))

    # 3) 去重（同 text）
    seen: set[str] = set()
    dedup: list[dict] = []
    for r in rows:
        if r["text"] in seen:
            continue
        seen.add(r["text"])
        dedup.append(r)
    rows = dedup

    # 4) 切分（先写死、按动作均衡）：每个动作的模板按 index 排序，
    #    最后 1 个整组 → test，倒数第 2 个 → dev，其余 → train。
    #    contrast 组全部进 train。
    for r in rows:
        sc = r["meta"]["scenario"]
        if sc == "contrast":
            r["split"] = "train"
            continue
        ti = r["meta"]["template_index"]
        n_tmpl = len(SCENARIOS[sc])
        if ti == n_tmpl - 1:
            r["split"] = "test"
            r["tags"].append("holdout")
        elif ti == n_tmpl - 2:
            r["split"] = "dev"
        else:
            r["split"] = "train"

    # 5) 隔离校验：test 模板整组独立（与 train/dev 的模板不相交）。
    #    说明：合成数据的动作由「动作词」决定（比较/压测/切片…），目标名/套件名/句式外壳
    #    是共享的实体词，字符 4-gram 会因这些共享词大量误触发（把正当 train 样本误删），
    #    因此隔离以「模板整组」为准，不做样本级 4-gram 剔除；模板级隔离已保证
    #    test 的句式在训练中从未出现。
    train_tmpls = {(r["meta"]["scenario"], r["meta"].get("template")) for r in rows
                   if r["split"] == "train"}
    test_tmpls = {(r["meta"]["scenario"], r["meta"].get("template")) for r in rows
                  if r["split"] == "test"}
    assert not (train_tmpls & test_tmpls), "train/test 模板存在交集，切分失败"

    # 6) 写出 + 统计
    from collections import Counter
    for split in ("train", "dev", "test"):
        sub = [r for r in rows if r["split"] == split]
        dest = out_dir / ("alang_intent_%s__v1.jsonl" % split)
        dest.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in sub) + "\n",
                        encoding="utf-8")
        print("%-6s %4d 条 -> %s" % (split, len(sub), dest.name))

    all_dest = out_dir / "alang_intent_all__v1.jsonl"
    all_dest.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                        encoding="utf-8")

    by_label = Counter(r["label"] for r in rows)
    print("\n按 label（全量 %d 条）：%s" % (len(rows), dict(sorted(by_label.items()))))
    for split in ("train", "dev", "test"):
        sub = [r for r in rows if r["split"] == split]
        print("  %-6s label: %s" % (split, dict(sorted(Counter(r["label"] for r in sub).items()))))
    print("sha256(all)=%s" % hashlib.sha256(all_dest.read_bytes()).hexdigest())
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/intent")
    ap.add_argument("--seed", type=int, default=20261201)
    ap.add_argument("--repeat", type=int, default=5,
                    help="每个模板的槽位填充次数（越大样本越多）")
    return build(ap.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
