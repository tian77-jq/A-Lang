"""A语言 本地配置 —— 排错云端点等设置的一次性持久化。

解决「每次都要手动 export 环境变量」的痛点：`alang configure` 配一次，
之后 diagnose() 自动从配置文件读取，零配置调用。

配置解析链（优先级从高到低）：
    1. 函数参数（显式传入）
    2. 环境变量 ALANG_DIAGNOSE_BASE_URL / ALANG_DIAGNOSE_API_KEY / ALANG_DIAGNOSE_MODEL
    3. 项目级配置文件 .alangrc（当前目录向上找）
    4. 用户级配置文件 ~/.alang/config.json
    5. provider 快捷名 → 内置端点表（只补 base_url / model，不补 key）
    6. 通用 key 环境变量（DEEPSEEK_API_KEY / OPENAI_API_KEY / MOONSHOT_API_KEY）
    7. 内置默认端点（DeepSeek 官方 OpenAI 兼容端点）

语言本体纯标准库；api_key 永不内置（任何真实端点都需要鉴权），
只能由用户提供（参数 / env / 配置文件）。没有 key 时 diagnose() 自动降级本地启发式。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

# 内置端点表：provider 快捷名 → (base_url, 默认模型, 对应通用 key 环境变量)
# 默认模型取 DeepSeek-V4-Pro（2026-08 GA，1M 上下文，OpenAI 兼容），
# 需要更省可显式传 model="deepseek-flash"（V4.1-Flash）。
# 本地部署：把 base_url 指到自己的 vLLM/SGLang 服务（如 http://127.0.0.1:8000）即可，
# 此时 api_key 可为空（本地服务通常无鉴权）。
BUILTIN_ENDPOINTS: dict[str, dict[str, str]] = {
    "deepseek": {"base_url": "https://api.deepseek.com",
                 "model": "deepseek-v4-pro",
                 "key_env": "DEEPSEEK_API_KEY"},
    "openai": {"base_url": "https://api.openai.com/v1",
               "model": "gpt-4o-mini",
               "key_env": "OPENAI_API_KEY"},
    "moonshot": {"base_url": "https://api.moonshot.cn/v1",
                 "model": "moonshot-v1-8k",
                 "key_env": "MOONSHOT_API_KEY"},
}

DEFAULT_PROVIDER = "deepseek"


# --------------------------------------------------------------------------
# 配置文件定位
# --------------------------------------------------------------------------
def user_config_path() -> Path:
    """用户级配置：默认 ~/.alang/config.json；可用 ALANG_HOME 改根目录。

    ALANG_HOME 的意义：CI / 单元测试 / 多账号切换时，把配置隔离到临时目录，
    避免读到开发者本机的真实 key（既防测试误连云端，也防把 key 写进不该写的地方）。
    """
    home = os.environ.get("ALANG_HOME")
    root = Path(home) if home else Path.home() / ".alang"
    return root / "config.json"


def project_config_path(start: str | Path | None = None) -> Path | None:
    """从 start 向上找第一个 .alangrc；找不到返回 None。"""
    cur = Path(start).resolve() if start else Path.cwd()
    for p in [cur, *cur.parents]:
        rc = p / ".alangrc"
        if rc.is_file():
            return rc
    return None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def load_user_config() -> dict[str, Any]:
    return _read_json(user_config_path())


def load_project_config() -> dict[str, Any]:
    rc = project_config_path()
    return _read_json(rc) if rc else {}


def load_config() -> dict[str, Any]:
    """合并配置：项目级 .alangrc 覆盖用户级 ~/.alang/config.json（浅合并）。"""
    cfg: dict[str, Any] = {}
    cfg.update(load_user_config())
    cfg.update(load_project_config())
    return cfg


def save_user_config(diagnose: dict[str, Any]) -> Path:
    """把 diagnose 段写入用户级配置（保留其它字段），返回写入路径。"""
    p = user_config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    cfg = load_user_config()
    diag = dict(cfg.get("diagnose") or {})
    diag.update({k: v for k, v in diagnose.items() if v})
    cfg["diagnose"] = diag
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


# --------------------------------------------------------------------------
# 排错配置解析
# --------------------------------------------------------------------------
def resolve_diagnose(base_url: str | None = None, api_key: str | None = None,
                     model: str | None = None,
                     provider: str | None = None) -> tuple[str | None, str | None, str, str]:
    """解析排错云端点配置，返回 (base_url, api_key, model, source)。

    source 标注实际生效来源：param / env / project-config / user-config / builtin，
    用于 Diagnosis.raw 溯源，不虚报。
    """
    src_base = src_key = src_model = "builtin"

    # 1. 函数参数
    if base_url:
        src_base = "param"
    if api_key:
        src_key = "param"
    if model:
        src_model = "param"

    # 2. 环境变量 ALANG_DIAGNOSE_*
    if not base_url and os.environ.get("ALANG_DIAGNOSE_BASE_URL"):
        base_url, src_base = os.environ["ALANG_DIAGNOSE_BASE_URL"], "env"
    if not api_key and os.environ.get("ALANG_DIAGNOSE_API_KEY"):
        api_key, src_key = os.environ["ALANG_DIAGNOSE_API_KEY"], "env"
    if not model and os.environ.get("ALANG_DIAGNOSE_MODEL"):
        model, src_model = os.environ["ALANG_DIAGNOSE_MODEL"], "env"

    # 3. 配置文件（项目 .alangrc 覆盖用户 ~/.alang/config.json）
    if not (base_url and api_key and model):
        diag = load_config().get("diagnose") or {}
        if not base_url and diag.get("base_url"):
            base_url, src_base = str(diag["base_url"]), "config"
        if not api_key and diag.get("api_key"):
            api_key, src_key = str(diag["api_key"]), "config"
        if not model and diag.get("model"):
            model, src_model = str(diag["model"]), "config"

    # 4. provider 快捷名 → 内置端点（只补 base_url / model）
    ep = BUILTIN_ENDPOINTS.get((provider or "").lower()) if provider else None
    if ep:
        if not base_url:
            base_url, src_base = ep["base_url"], "builtin"
        if not model:
            model, src_model = ep["model"], "builtin"

    # 5. 内置默认端点（base_url / model 兜底；api_key 无默认）
    if not base_url:
        base_url, src_base = BUILTIN_ENDPOINTS[DEFAULT_PROVIDER]["base_url"], "builtin"
    if not model:
        model, src_model = BUILTIN_ENDPOINTS[DEFAULT_PROVIDER]["model"], "builtin"

    # 6. 通用 key 环境变量（base_url 命中内置 provider 时自动复用）
    #    必须在 base_url 兜底之后：否则默认端点场景下 base_url 仍为 None，永远匹配不上。
    if not api_key:
        for info in BUILTIN_ENDPOINTS.values():
            if base_url and base_url.rstrip("/") == info["base_url"].rstrip("/"):
                env_key = os.environ.get(info["key_env"])
                if env_key:
                    api_key, src_key = env_key, "env"
                break

    source = "+".join(sorted({src_base, src_key, src_model}))
    return base_url, api_key, model or "deepseek-v4-pro", source


# --------------------------------------------------------------------------
# 云端 api 熔断器（circuit breaker）
# --------------------------------------------------------------------------
# 「有 api_key 但网络不通」是稳定性杀手：每次调用都会卡满 timeout 才回退。
# 熔断器在 api 失败后短时间内直接走本地，避免连续调用反复卡顿。
_api_fail_until: float = 0.0         # 熔断截止（monotonic 秒）
API_BACKOFF_SECONDS: float = 120.0   # 一次失败后熔断 120 秒


def api_circuit_open() -> bool:
    """云端 api 是否处于熔断期（前次失败后短时间内直接走本地，不反复卡 timeout）。"""
    return time.monotonic() < _api_fail_until


def api_circuit_trip() -> None:
    """记录一次云端 api 失败，进入熔断期。"""
    global _api_fail_until
    _api_fail_until = time.monotonic() + API_BACKOFF_SECONDS


def cloud_preferred(use_cloud: bool | None = None) -> bool:
    """是否优先走云端大模型（DeepSeek-V4-Pro 默认接入）。

    优先级：显式参数 > 环境变量 ALANG_LOCAL_ONLY > 默认 True。
      - use_cloud=True/False：调用方显式指定，最高优先级；
      - use_cloud=None（默认）：跟随环境，未设置 ALANG_LOCAL_ONLY 时云端优先；
      - ALANG_LOCAL_ONLY=1：强制本地（离线/测试/CI 零延迟，不联网）。

    注意：即使返回 True，实际是否走云端仍取决于是否解析到 api_key——
    无 key 时 resolve_diagnose 拿不到 key，调用方自动降级本地，不联网、不报错。
    """
    if use_cloud is not None:
        return bool(use_cloud)
    if os.environ.get("ALANG_LOCAL_ONLY"):
        return False
    return True


def configure_diagnose(base_url: str | None = None, api_key: str | None = None,
                       model: str | None = None, provider: str | None = None) -> dict[str, Any]:
    """持久化排错配置到用户级 ~/.alang/config.json（配一次全局生效）。

    不传 base_url/model 时，用 provider（缺省 deepseek）的内置默认值填充。
    返回写入后的 diagnose 段。
    """
    ep = BUILTIN_ENDPOINTS.get((provider or DEFAULT_PROVIDER).lower(), {})
    merged = {
        "base_url": base_url or ep.get("base_url"),
        "api_key": api_key,
        "model": model or ep.get("model"),
    }
    save_user_config(merged)
    return {k: v for k, v in merged.items() if v}


def persist_from_env(provider: str | None = None) -> dict[str, Any] | None:
    """从通用 key 环境变量导入并持久化到用户配置（避免依赖环境变量一直存在）。

    优先取 provider（缺省 deepseek）对应的 key_env；未指定或该 provider 无 key 时，
    遍历内置端点表取第一个有值的通用 key 环境变量。持久化 base_url + api_key + model。
    返回写入后的 diagnose 段；没有任何可用 key 时返回 None。
    """
    ep = BUILTIN_ENDPOINTS.get((provider or DEFAULT_PROVIDER).lower())
    if ep:
        env_key = os.environ.get(ep["key_env"])
        if env_key:
            merged = {"base_url": ep["base_url"], "api_key": env_key,
                      "model": ep["model"]}
            save_user_config(merged)
            return {k: v for k, v in merged.items() if v}
    for info in BUILTIN_ENDPOINTS.values():
        env_key = os.environ.get(info["key_env"])
        if env_key:
            merged = {"base_url": info["base_url"], "api_key": env_key,
                      "model": info["model"]}
            save_user_config(merged)
            return {k: v for k, v in merged.items() if v}
    return None
