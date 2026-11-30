"""Embedding 工厂 —— 语义切片 / 向量检索的嵌入后端。

双后端（对应「本地小模型 + 云端大模型」的分工）：

1. ngrams —— 纯标准库的字符 n-gram hashing 向量：确定性、零依赖、可复现。
   作为「本地小模型」基线占位；后续可替换为用户在 A-Lang 上微调的 embedding 小模型
   （换的是 embed_fn，语言面不变）。
2. api —— OpenAI 兼容 /embeddings 端点（真实语义向量），需要 base_url + api_key + model。

make_embedding(backend="ngrams") 返回 embed_fn(text) -> list[float]（L2 归一化向量），
可直接喂给 alang.rag.retrieve / SemanticChunker。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import urllib.request
from typing import Any, Callable


def bag_of_ngrams(text: str, *, n: int = 2, dim: int = 256) -> list[float]:
    """字符 n-gram hashing 向量（确定性、L2 归一化）。

    对中文 char-bigram 近似词级特征；对英文 char-trigram 亦可用。
    用 md5 取模到 dim 桶，跨进程稳定（不依赖 Python 内置 hash 的随机化）。
    """
    t = re.sub(r"\s+", "", text.lower())
    vec = [0.0] * dim
    for i in range(len(t) - n + 1):
        g = t[i:i + n]
        h = int(hashlib.md5(g.encode("utf-8")).hexdigest(), 16) % dim
        vec[h] += 1.0
    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0:
        vec = [x / norm for x in vec]
    return vec


def _api_embed(texts: list[str], base_url: str, api_key: str, model: str,
               timeout: float) -> list[list[float]]:
    url = base_url.rstrip("/")
    if not url.endswith("/embeddings"):
        url += "/embeddings"
    body = json.dumps({"model": model, "input": texts}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + api_key,
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    items = sorted(data["data"], key=lambda d: d.get("index", 0))
    return [it["embedding"] for it in items]


def make_embedding(backend: str = "ngrams", *, base_url: str | None = None,
                   api_key: str | None = None, model: str | None = None,
                   n: int = 2, dim: int = 256,
                   timeout: float = 15.0) -> Callable[[str], list[float]]:
    """返回 embed_fn(text) -> list[float]。

    - backend="ngrams"：本地确定性向量（默认，零依赖，可复现）。
    - backend="api"：OpenAI 兼容 /embeddings（需 base_url + api_key + model）。
    """
    if backend == "api":
        if not (base_url and api_key and model):
            raise ValueError("api embedding 需要 base_url + api_key + model")
        def _api(text: str) -> list[float]:
            return _api_embed([text], base_url, api_key, model, timeout)[0]
        return _api
    if backend in ("ngrams", "bag", "local"):
        def _ng(text: str) -> list[float]:
            return bag_of_ngrams(text, n=n, dim=dim)
        return _ng
    raise ValueError("未知 embedding 后端 %r（可用：ngrams / api）" % backend)
