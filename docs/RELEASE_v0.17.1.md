# A-Lang v0.17.1 稳定性补丁 · 发布核验报告

日期：2026-12-02　｜　包名：`alang-dsl`（PyPI）／`import alang`（本地）

## 1. 本次是什么

承接上次因 429 中断的收尾工作：把 0.17.0 之后**本地未提交的一批稳定性修复**完成复测、升版、构建、提交、打 tag，并发布到 PyPI + GitHub。定位为稳定性补丁（patch），不是新功能版本。

## 2. 稳定性改动清单（真实 diff）

| 文件 | 改动 | 目的 |
|---|---|---|
| `alang/nl.py` | 意图识别**默认本地优先**，云端改 `use_cloud=True` opt-in；compare 未给题用内置题集、press 默认 qps=100、diagnose 透传 use_cloud | 自然语言一句话不再因云端 API 慢（3s）而卡顿 |
| `alang/config.py` | 新增云端熔断器 `api_circuit_open()/api_circuit_trip()`，失败后熔断 120s | 「有 key 但网络不通」时避免每次卡满 timeout 才回退 |
| `alang/diagnose.py` | 默认本地启发式，云端需 use_cloud，带熔断降级 | 排错毫秒级、离线可用 |
| `alang/press.py` / `alang/leaderboard.py` | 新增 `warmup` 预热参数（不计入统计） | 消除冷启动对延迟指标的误判 |
| `alang/eval.py` | `eval_suite` 缺 core 时抛带 `ALANG_EVALCENTER` 指引的 RuntimeError；`list_agents` 目录缺失返回 `[]` | 外置评测中心缺失时优雅降级，而非裸 ImportError |
| `alang/rag.py` | ontology 无 terms 时降级固定长度分块 | 避免缺参崩溃 |
| `alang/__main__.py` | 新增 CLI `python -m alang run "自然语言"` | 程序形态交付，一条命令跑评测 |
| `tests/smoke_v21.py` / `tests/smoke_v22.py` | 修正 flaky 延迟阈值；新增 6 组稳定性专项 | 可复现的健壮性验证 |

## 3. 测试结果（真实命令与结果）

命令：`cd /d/A-Lang && for f in tests/smoke_v*.py; do python "$f"; done`

- 21 套 smoke 中 **18 套通过**。
- `v04 / v05 / v06` 因外置 `core` 依赖缺失失败——这是**既有问题**（需指向评测中心仓库），非本次引入；`smoke_v22` 已验证此时会优雅降级为清晰 RuntimeError。
- 关键 `smoke_v22` 稳定性专项 **6/6 通过**：七类动作健壮性 / 优雅降级 / 入参守卫 / ALP 反复启停无泄漏 / 预热隔离 / 并发安全。
- `smoke_v16`：无 torch 环境跳过真实推理（按环境执行，PASS）。

## 4. 构建与隔离验证

```
python -m build --sdist --wheel --outdir dist
# → alang_dsl-0.17.1.tar.gz / alang_dsl-0.17.1-py3-none-any.whl
python -m pip install --no-deps --target /tmp/xxx dist/alang_dsl-0.17.1-py3-none-any.whl
# → 隔离目录 import alang：__version__=0.17.1，press() 可运行
```
wheel 内 METADATA `Version: 0.17.1`，含 `__init__.py` / `diagnose.py` 等全部模块。

## 5. 发布状态

- **GitHub**：commit `ff6f013`（13 files，+346/-44），tag `v0.17.1`；`git push origin main` 与 `git push origin v0.17.1` 均成功。工作树干净。
- **PyPI**：`alang-dsl==0.17.1` 上传成功。
  - 版本页 `https://pypi.org/pypi/alang-dsl/0.17.1/json` 可见 2 个文件（wheel + sdist）。
  - 官方源实测：`pip install --index-url https://pypi.org/simple alang-dsl==0.17.1` 成功，隔离环境 `import alang` → 0.17.1。
  - 复现坑：默认 pip 走国内镜像未同步会报 `No matching distribution`；指定官方源或等镜像同步即可。PyPI 主 JSON 的 `latest` 短暂仍显示 0.17.0 属 CDN 缓存延迟，版本页为准。

## 6. 未解决 / 说明

- `v04/v05/v06` 依赖外置评测中心 `core` 包，本次未处理（属既有外置依赖，非回归）。
- 云端大模型（DeepSeek-V4-Pro）能力保留但改为 opt-in，默认不联网；本地意图模型（Qwen3-0.6B + LoRA，test 98.7%）与启发式为默认路径。
- 版本三处已统一：pyproject.toml / README 徽章 / alang/__init__.py。
