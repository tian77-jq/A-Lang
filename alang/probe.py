# -*- coding: utf-8 -*-
"""probe_agent —— 把离线探针子进程包装成 A-Lang Agent（环境白名单 + 结构化结果解析）。

上游实测案例的通用形态：`probe.py` 在固定 commit 的源码上跑一个最小复现，
用 `OPENAI_AGENTS_DISABLE_TRACING=1` 之类环境变量控制被测框架行为，把观测值
以一行 `RESULT=<json>` 打到 stdout；`run_eval.py` 再把这条 JSON 包成 Answer。

过去每个案例都手写一遍 subprocess 后端，且 `os.environ.copy()` 会把外层 shell
的 API key、框架开关（例如 `*_DISABLE_TRACING`）原样继承给子进程——曾实测
一个 tracing 开关让上游 6 条 pytest 静默报错。这里把该形态沉淀成公开 API：

- **默认不继承全量环境**：只透传少量与运行有关的系统变量（PATH / TEMP 等），
  `OPENAI_API_KEY`、`*_DISABLE_TRACING` 等一律不继承；需要什么用 `env=` 显式写；
- **用例输入走环境变量**：`input_env="SCENARIO"` 时把 case 的输入写进 `SCENARIO`；
- **结果 fail-closed**：退出码非零、超时、没有结果行、JSON 解析失败都返回
  `decision="ERROR"` 并带原因，由 `eval_suite` 记为执行错误，绝不静默通过。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

from .agent import Agent, Answer

#: 子进程默认可见的环境变量（跨平台并集，存在才透传）。
DEFAULT_INHERIT_ENV: tuple[str, ...] = (
    # POSIX
    "PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "USER", "LOGNAME",
    # Windows
    "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP",
    "USERPROFILE", "APPDATA", "LOCALAPPDATA", "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE", "OS",
)

#: 默认结果行前缀。探针脚本只需 `print("ALANG_RESULT=" + json.dumps(...))`。
DEFAULT_RESULT_PREFIX = "ALANG_RESULT="


def build_probe_env(
    *,
    inherit: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    input_env: str | None = None,
    input_value: str | None = None,
) -> dict[str, str]:
    """构造探针子进程环境：白名单继承 + 显式追加 + 用例输入。"""
    keys = DEFAULT_INHERIT_ENV if inherit is None else tuple(inherit)
    out: dict[str, str] = {k: os.environ[k] for k in keys if k in os.environ}
    if env:
        out.update({str(k): str(v) for k, v in env.items()})
    if input_env:
        out[input_env] = "" if input_value is None else str(input_value)
    return out


def _tail(text: str, limit: int = 300) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else "…" + text[-limit:]


def probe_agent(
    cmd: Sequence[str],
    *,
    name: str = "probe",
    version: str = "0.0.0",
    input_env: str | None = "ALANG_INPUT",
    result_prefix: str = DEFAULT_RESULT_PREFIX,
    env: Mapping[str, str] | None = None,
    inherit: Sequence[str] | None = None,
    timeout_s: float = 120.0,
    cwd: str | Path | None = None,
    thread_safe: bool = True,
) -> Agent:
    """把一条探针命令包装成可交给 `run_suite` / `eval_suite` 的 Agent。

    Args:
        cmd: 子进程命令（argv 列表，如 `[PYTHON, "probe.py"]`；不经 shell）。
        input_env: 把 case 输入写进哪个环境变量；None 表示不传。
        result_prefix: 结果行前缀，默认 `ALANG_RESULT=`；该行后必须是合法 JSON。
        env: 显式追加给子进程的环境变量（例如 `{"OPENAI_AGENTS_DISABLE_TRACING": "1"}`）。
        inherit: 覆盖默认白名单（默认见 `DEFAULT_INHERIT_ENV`）。
        timeout_s: 单次子进程超时秒数。
        cwd: 子进程工作目录。
    """
    if isinstance(cmd, (str, bytes)):
        raise TypeError("probe_agent 的 cmd 需要 argv 列表（不经过 shell）")
    argv = [str(x) for x in cmd]
    if not argv:
        raise ValueError("probe_agent 的 cmd 不能为空")
    if not isinstance(result_prefix, str) or not result_prefix:
        raise ValueError("probe_agent 的 result_prefix 不能为空")
    workdir = str(cwd) if cwd is not None else None

    def backend(question: str, turns: list[str] | None = None,
                session: str | None = None, **_: Any) -> Answer:
        child_env = build_probe_env(
            inherit=inherit, env=env, input_env=input_env, input_value=question,
        )
        started = time.perf_counter()
        try:
            proc = subprocess.run(
                argv, cwd=workdir, env=child_env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            return Answer(
                text="", decision="ERROR",
                error="probe_timeout: %.1fs 内未结束：%s" % (timeout_s, argv[0]),
                latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )
        except OSError as exc:
            return Answer(
                text="", decision="ERROR",
                error="probe_spawn_failed: %s: %s" % (type(exc).__name__, exc),
                latency_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )
        latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
        if proc.returncode != 0:
            return Answer(
                text=(proc.stdout or "").strip(), decision="ERROR",
                error="probe_exit_%d: %s" % (proc.returncode, _tail(proc.stderr or proc.stdout or "")),
                latency_ms=latency_ms,
            )
        line = next(
            (ln for ln in reversed((proc.stdout or "").splitlines())
             if ln.startswith(result_prefix)),
            None,
        )
        if line is None:
            return Answer(
                text=(proc.stdout or "").strip(), decision="ERROR",
                error="probe_no_result: 未找到 %s 结果行；stderr=%s"
                      % (result_prefix, _tail(proc.stderr or "")),
                latency_ms=latency_ms,
            )
        raw_text = line[len(result_prefix):].strip()
        try:
            observed = json.loads(raw_text)
        except ValueError as exc:
            return Answer(
                text=raw_text, decision="ERROR",
                error="probe_invalid_json: %s" % exc,
                latency_ms=latency_ms,
            )
        raw: dict[str, Any]
        if isinstance(observed, dict):
            raw = observed
        else:
            raw = {"value": observed}
        return Answer(
            text=json.dumps(observed, ensure_ascii=False),
            decision="ANSWER",
            raw=raw,
            latency_ms=latency_ms,
        )

    return Agent(backend, name=name, version=version, thread_safe=thread_safe)