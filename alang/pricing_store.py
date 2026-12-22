"""模型价格目录：读取/写入 `pricing_catalog.json`，供定时抓取脚本与 A-Lang 共用。

目录只保存「从固定官方站点抓到的模型价格快照」；`alang/agent.py` 启动时把目录
覆盖到内置价表上（不删除旧模型）。这样新增模型或调价只需要更新 JSON，不必改代码。
"""
from __future__ import annotations

import datetime as _dt
import json
import os
from pathlib import Path
from typing import Any

CATALOG_SCHEMA = "alang-pricing-catalog/1.0"
DEFAULT_FX_USD_CNY = 7.1


def catalog_path(path: str | Path | None = None) -> Path:
    if path:
        return Path(path)
    env = os.environ.get("ALANG_PRICING_CATALOG")
    if env:
        return Path(env)
    return Path(__file__).with_name("pricing_catalog.json")


def load_catalog(path: str | Path | None = None) -> dict[str, Any]:
    p = catalog_path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("models"), dict):
        return {}
    return data


def _fmt_num(x: Any) -> float | None:
    if x is None or isinstance(x, bool):
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return round(f, 6)


def _cny(entry: dict[str, Any], key: str, fx: float) -> float | None:
    cny = _fmt_num(entry.get(key + "_cny"))
    if cny is not None:
        return cny
    usd = _fmt_num(entry.get(key + "_usd"))
    if usd is not None:
        return round(usd * fx, 6)
    return None


def catalog_metrics(entry: dict[str, Any], fx: float) -> dict[str, Any]:
    """把目录条目归一成 agent.py 需要的 CNY 价格结构（缺失字段省略）。"""
    out: dict[str, Any] = {}
    pair = (_cny(entry, "input", fx), _cny(entry, "output", fx))
    if pair[0] is not None and pair[1] is not None:
        out["price"] = pair
    cached = _cny(entry, "cached_input", fx)
    if cached is not None:
        out["cached_input"] = cached
    lc = entry.get("long_context")
    if isinstance(lc, dict):
        l_in = _cny(lc, "input", fx)
        l_out = _cny(lc, "output", fx)
        threshold = _fmt_num(lc.get("threshold"))
        if l_in is not None and l_out is not None and threshold is not None:
            long_entry: dict[str, Any] = {
                "threshold": int(threshold),
                "price": (l_in, l_out),
            }
            l_cached = _cny(lc, "cached_input", fx)
            if l_cached is not None:
                long_entry["cached_input"] = l_cached
            out["long_context"] = long_entry
    return out


def build_entry(*, source: str, source_url: str, input_usd: float, output_usd: float,
                cached_input_usd: float | None = None,
                long_context_usd: dict[str, Any] | None = None,
                fx: float = DEFAULT_FX_USD_CNY,
                fetched_at: str | None = None,
                threshold: int | None = None) -> dict[str, Any]:
    """从美元原始价构造目录条目，同时写入 USD 与按汇率折算的 CNY。"""
    now = fetched_at or _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()
    entry: dict[str, Any] = {
        "source": source,
        "source_url": source_url,
        "fetched_at": now,
        "currency": "CNY",
        "fx_usd_cny": fx,
        "input_usd": round(float(input_usd), 6),
        "output_usd": round(float(output_usd), 6),
        "input_cny": round(float(input_usd) * fx, 6),
        "output_cny": round(float(output_usd) * fx, 6),
    }
    if cached_input_usd is not None:
        entry["cached_input_usd"] = round(float(cached_input_usd), 6)
        entry["cached_input_cny"] = round(float(cached_input_usd) * fx, 6)
    if long_context_usd:
        lc = {
            "threshold": int(long_context_usd.get("threshold") or threshold or 272_000),
            "input_usd": round(float(long_context_usd["input"]) * 1.0, 6),
            "output_usd": round(float(long_context_usd["output"]) * 1.0, 6),
            "input_cny": round(float(long_context_usd["input"]) * fx, 6),
            "output_cny": round(float(long_context_usd["output"]) * fx, 6),
        }
        if long_context_usd.get("cached_input") is not None:
            lc["cached_input_usd"] = round(float(long_context_usd["cached_input"]), 6)
            lc["cached_input_cny"] = round(float(long_context_usd["cached_input"]) * fx, 6)
        entry["long_context"] = lc
    return entry


def save_catalog(catalog: dict[str, Any], path: str | Path | None = None) -> Path:
    p = catalog_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8", newline="\n")
    os.replace(tmp, p)
    return p