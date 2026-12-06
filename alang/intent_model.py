"""A语言 意图识别小模型 —— 任务规范 + 本地推理后端。

把 `parse_intent()` 的「评测指令 → 动作」这一层，交给本地微调小模型做：

    from alang import local_intent
    it = local_intent("帮我比较 langgraph 和 llamaindex",
                      model_path="D:/llm-finetune/models/Qwen3-0.6B",
                      adapter_path="D:/llm-finetune/out/alang-intent-0.6b-v1")
    it.action   # -> "compare"

设计约束（对齐 docs/A_LANG_VISION.md §9）：
- **语言本体纯标准库**：本模块顶部不 import torch / transformers / peft；
  `build_intent_prompt` / `parse_intent_label` 零依赖，任何环境都能用。
  只有 `local_intent()` 被真正调用、且需要跑本地模型时才**惰性** import 训练栈。
- **训练与推理共用同一份 prompt**：`build_intent_prompt` 是唯一提词来源，
  训练脚本（llm-finetune/train_intent.py）与这里 import 同一份，杜绝两侧措辞漂移。
- **标签空间显式声明**：7 个动作就是 7 个标签，生成后用 `parse_intent_label`
  做「最长标签优先」匹配校验，匹配不上返回 None（回退启发式，不猜）。
"""
from __future__ import annotations

import threading
from typing import Any

# --------------------------------------------------------------------------
# 标签空间：本地小模型训练时的 7 类动作。
# 0.19.1 起语言侧 nl.ACTIONS 多了一个 algos（「有哪些算法」），但本地模型没有该标签的
# 训练样本，所以**这里刻意不扩**：宁可如实承认「模型识别不了」，也不假装支持。
# 云端提示词与启发式均已支持 algos（见 nl.py），两条路径可覆盖这一意图。
# --------------------------------------------------------------------------
INTENT_ACTIONS: tuple[str, ...] = (
    "compare",   # 框架/后端对比
    "press",     # 并发压测
    "chunk",     # 文本切片
    "kb_eval",   # 知识库/图谱/本体论评测
    "eval",      # 套件评测
    "diagnose",  # 排错诊断
    "list",      # 列出资源
)

# 每个动作的一句话人话定义（进 prompt，也供数据卡/介绍复用）
INTENT_ACTION_DEFS: dict[str, str] = {
    "compare": "对比多个后端/框架的优劣（谁好、谁快、横向对比、PK、vs）",
    "press": "对后端施加并发压力，测吞吐/延迟（压测、并发、QPS、压力、吞吐）",
    "chunk": "把一段文本切成块（切片、切块、分块、切分、按句/按长度）",
    "kb_eval": "评测知识库/知识图谱/本体论/向量检索（知识库、图谱、RAG、向量、切片策略）",
    "eval": "跑评测套件、评估打分（评测、评估、打分、benchmark、用某套件）",
    "diagnose": "排错诊断（诊断、排错、定位、debug、报错、为什么失败）",
    "list": "列出可用资源（列出、有哪些、清单、list、show）",
}

# 每个动作的 1~2 个例句（进 prompt 消歧，尤其 kb_eval vs eval、compare vs press）
INTENT_ACTION_EXAMPLES: dict[str, str] = {
    "compare": "比较 A 和 B 谁快；LangGraph 和 LlamaIndex 横向对比",
    "press": "把 A 压到 500 QPS 测吞吐；对 mock 做并发压测",
    "chunk": "把这段话按句子切片；这段文本切成 512 字一块",
    "kb_eval": "评测这个知识库的检索质量；画一下这张知识图谱",
    "eval": "用 finance 套件跑一遍评测；给这个 agent 打个分",
    "diagnose": "帮我诊断这个报错；定位一下为什么压测失败",
    "list": "列出有哪些套件；看看有哪些适配器",
}


# --------------------------------------------------------------------------
# 提词（版本化）：训练与推理唯一来源
# --------------------------------------------------------------------------
_INTENT_PROMPT_V1 = (
    "把用户对「智能体评测」的需求识别为下面 7 个动作之一，只输出动作名，不要解释，不要复述。\n"
    "compare=对比多个框架/后端（谁好、谁快、PK、vs）\n"
    "press=并发压测（压测、并发、QPS、吞吐、压力）\n"
    "chunk=文本切片（切片、切块、分块、按句/按长度）\n"
    "kb_eval=评测知识库/知识图谱/向量检索（知识库、图谱、RAG）\n"
    "eval=跑评测套件打分（评测、benchmark、用某套件）\n"
    "diagnose=排错诊断（诊断、定位、debug、报错）\n"
    "list=列出资源（列出、有哪些、清单）\n"
    "\n"
    "用户的话：{text}\n"
    "动作："
)


def build_intent_prompt(text: str, version: str = "v1") -> str:
    """把一句话需求渲染成意图识别模型的输入（训练/推理唯一提词来源）。

    - text: 用户原话（评测指令的自然语言表述）
    - version: 提词版本（v1）；改提词必须升版并登记，保证历史检查点可复现。
    """
    if version != "v1":
        raise ValueError("未知意图提词版本 %r（可用：v1）" % version)
    return _INTENT_PROMPT_V1.format(text=text)


def parse_intent_label(text: str) -> str | None:
    """把模型生成的动作名解析回 7 类之一；解析不出返回 None（不猜）。

    按「最长标签优先」匹配：`kb_eval` 包含子串 `eval`，必须先匹配长标签，
    否则生成 `kb_eval` 时会被误判成 `eval`。
    """
    t = (text or "").strip().lower()
    for a in sorted(INTENT_ACTIONS, key=len, reverse=True):
        if a in t:
            return a
    return None


# --------------------------------------------------------------------------
# 本地推理后端（惰性加载 torch / transformers / peft）
# --------------------------------------------------------------------------
_lock = threading.Lock()
_loaded: dict[tuple[str, str | None], tuple[Any, Any, Any]] = {}


def _resolve_device(device: str) -> str:
    if device != "auto":
        return device
    try:
        import torch
        if hasattr(torch, "xpu") and torch.xpu.is_available():
            return "xpu"
        if torch.cuda.is_available():
            return "cuda"
    except Exception:  # noqa: BLE001  # 刻意忽略：无加速器就回退 cpu
        pass
    return "cpu"


def _load(model_path: str, adapter_path: str | None, device: str):
    key = (model_path, adapter_path)
    with _lock:
        if key in _loaded:
            return _loaded[key]
        import torch  # noqa: F401  惰性导入，保持语言本体零依赖
        from transformers import AutoModelForCausalLM, AutoTokenizer

        dtype = torch.bfloat16 if device != "cpu" else torch.float32
        tok = AutoTokenizer.from_pretrained(model_path, trust_remote_code=True)
        model = AutoModelForCausalLM.from_pretrained(
            model_path, dtype=dtype, trust_remote_code=True)
        if adapter_path:
            from peft import PeftModel
            model = PeftModel.from_pretrained(model, adapter_path)
        model.to(device)
        model.eval()
        _loaded[key] = (model, tok, device)
        return _loaded[key]


def _generate(model, tok, device, prompt: str, max_new_tokens: int = 8) -> str:
    import torch
    text = tok.apply_chat_template(
        [{"role": "user", "content": prompt}], tokenize=False,
        add_generation_prompt=True, enable_thinking=False)
    ids = tok(text, return_tensors="pt").to(device)
    with torch.no_grad():
        out = model.generate(**ids, max_new_tokens=max_new_tokens, do_sample=False,
                             pad_token_id=tok.eos_token_id)
    return tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)


def local_intent(text: str, *, model_path: str, adapter_path: str | None = None,
                 device: str = "auto", version: str = "v1") -> "NLIntent":
    """用本地微调小模型做意图识别。

    只识别动作（7 类）；targets/params 仍由 nl 层的规则抽取（见 nl._extract_targets）。
    模型不存在或推理失败时抛异常，由调用方（nl.parse_intent）回退启发式。

    - model_path: Qwen3 基座目录（如 D:/llm-finetune/models/Qwen3-0.6B）
    - adapter_path: 可选，LoRA 适配器目录；None 表示用未微调基座
    - device: auto / xpu / cuda / cpu
    """
    from .nl import NLIntent, _extract_targets  # 局部导入避免循环

    dev = _resolve_device(device)
    model, tok, dev = _load(model_path, adapter_path, dev)
    prompt = build_intent_prompt(text, version=version)
    reply = _generate(model, tok, dev, prompt)
    action = parse_intent_label(reply)
    if action is None:
        # 不猜：无法映射到 7 类时抛异常，交给 parse_intent 回退启发式并如实记录。
        raise ValueError("本地模型输出无法解析为 7 类动作：%r" % reply)
    targets = _extract_targets(text, action)
    return NLIntent(
        action=action, targets=targets, params={}, confidence=0.8,
        source="local_model", raw={"model": model_path, "adapter": adapter_path,
                                   "reply": reply, "device": dev})
