"""动物园包：20 个智能体按家族分五个模块，registry.json 是唯一花名册。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import (calibration, degenerate, discriminative, failure_modes, grounding,
               hallucination, reliability, tooling)

ZOO_ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = ZOO_ROOT / "registry.json"

FAMILIES: dict[str, dict[str, Any]] = {
    "grounded": grounding.AGENTS,
    "hallucination": hallucination.AGENTS,
    "degenerate": degenerate.AGENTS,
    "reliability": reliability.AGENTS,
    "tool": tooling.AGENTS,
    "calibration": calibration.AGENTS,
    "discriminative": discriminative.AGENTS,
    "failure_modes": failure_modes.AGENTS,
}

ALL: dict[str, Any] = {k: v for fam in FAMILIES.values() for k, v in fam.items()}


def registry() -> list[dict[str, Any]]:
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))["agents"]


def entry(agent_id: str) -> dict[str, Any]:
    for row in registry():
        if row["id"] == agent_id:
            return row
    raise KeyError("动物园没有这个智能体：%s" % agent_id)


def build(agent_id: str) -> Any:
    """按 id 造一个可跑的 Agent。未知 id 直接报错，不静默兜底。"""
    if agent_id not in ALL:
        raise KeyError("未注册的智能体 %r；可用：%s"
                       % (agent_id, ", ".join(sorted(ALL))))
    return ALL[agent_id]()
