# A-Lang v0.17.2

**一句话**：把智能体当 Python 值来写、来测、来压、来诊断——纯标准库、零第三方依赖、MIT 开源。

本版本把「默认接入大模型」补回默认路径，并把本地工作台补齐为 8 个可操作面板；同时发布中文宣传册、5 分钟上手与项目官网，使 A-Lang 从「能跑」走到「能被别人用起来」。

---

## 一、本次变更

### 1. 云端大模型恢复为默认路径（保留熔断兜底）

- `parse_intent()` / `run()` / `diagnose()` 默认优先走云端（DeepSeek-V4-Pro，OpenAI 兼容），
  失败自动回退本地微调小模型，再回退启发式规则。
- 新增**熔断器**：云端连续失败后 120s 内直接走本地，避免每次请求都卡满超时。
- 无 API key 时自动本地运行、不联网——不算「回退失败」，`source` 如实标注
  （`api` / `local_model` / `heuristic` / 带 `(fallback)` 后缀表示确实尝试过并失败）。
- 新增离线开关：环境变量 `ALANG_LOCAL_ONLY=1`，或 CLI `--local-only` / `--use-cloud` 三态。

实测（本机 32GB / 无独显）：云端意图识别 4.27s，本地强制模式 0.0015s——差三个数量级，
故**测试与批量任务建议显式本地**。

### 2. 工作台 A-Lang Studio 补齐为 8 个面板

新增「排行榜」与「排错诊断」两个可视化面板，现共 8 个：
压测 / 对比 / 切片 / 知识库 / 检索 benchmark / 意图 / 算法库 / **排行榜** / **诊断**。

```bash
python -m alang serve
```

排行榜面板支持多参赛者同题集、同限速对比，按公开公式 `100 × base × (1 − error_rate)²` 打分；
诊断面板支持粘贴 trace span JSON 或直接诊断当前进程内 trace。

### 3. 宣传与文档

- `docs/PRODUCT_BRIEF_CN.md` —— 中文产品宣传册（能力矩阵、真实数据、设计亮点、适用人群）
- `docs/QUICKSTART_CN.md` —— 5 分钟上手（全部命令经实跑验证）
- 项目官网：<https://tian77-jq.github.io/A-Lang/>
- 意图模型开源：<https://github.com/tian77-jq/alang-intent-0.6b-v2>（Qwen3-0.6B + LoRA，test 98.7%）

### 4. 稳定性补丁（继承 v0.17.1）

预热参数 `warmup`、入参守卫、`eval_suite` 缺少外置评测中心时抛出带指引的 `RuntimeError`、
`list_agents()` 目录缺失返回空列表、`eval_knowledge_base()` 本体无 terms 时降级为固定长度分块、
新增 CLI `python -m alang run "自然语言"`。

---

## 二、安装

```bash
# 方式一：PyPI（推荐）
pip install alang-dsl

# 方式二：本 Release 的 wheel（离线 / 内网 / 镜像未同步时）
pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.17.2/alang_dsl-0.17.2-py3-none-any.whl

# 方式三：源码包
pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.17.2/alang_dsl-0.17.2.tar.gz
```

> 包名是 `alang-dsl`（`alang` 在 PyPI 已被占用），导入名仍是 `alang`。

## 三、验证

```bash
python -c "import alang; print(alang.__version__)"   # 0.17.2
python -m alang run "压测一下 mock" --local-only      # 不联网也能跑通
python -m alang serve                                # 打开本地工作台
```

## 四、附件 SHA256

| 文件 | SHA256 |
|---|---|
| `alang_dsl-0.17.2-py3-none-any.whl` | `2d696598ea3f8295dfca200e396479c8410dbf8e09f9377845c1c12c1f600e3e` |
| `alang_dsl-0.17.2.tar.gz` | `6bfb5d0c7584e354070afaa0d56ac189deabd7ba1eb90d9cfbd579ef7a69ef79` |

## 五、已知边界（如实说明）

- `tests/smoke_v04` / `v05` / `v06` 依赖外置评测中心 `core` 包，未随包分发；其余 18 套纯标准库
  用例全绿（含稳定性专项 `smoke_v22`）。
- 云端能力需要自备 `DEEPSEEK_API_KEY`（或任意 OpenAI 兼容端点）；未配置时全部功能仍可本地运行，
  只是失去「复杂/模糊表述」的深度推理。
- 意图小模型只做**动作判定**，`targets` / `params` 由规则抽取，复杂表述仍建议走云端。
- 排错专用大模型仍为方案阶段，本版本不含其实训权重。
- PyPI 下载量含镜像同步与自动化请求，不等同于真实用户数。

## 六、许可证

MIT。意图模型基座为 Qwen3-0.6B，遵循其上游许可证。
