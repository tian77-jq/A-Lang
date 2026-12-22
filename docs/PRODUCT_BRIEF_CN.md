# A-Lang 产品宣传册

> **一句话**：把智能体当成一个 Python「值」来写、来测、来压、来诊断——一门寄生在 Python 上的内嵌 DSL。
>
> 版本 v0.17.2 · MIT 开源 · 核心零依赖（纯标准库）· PyPI：`alang-dsl` · GitHub：`tian77-jq/A-Lang`

---

## 一、它解决什么问题

做智能体的人都有这个痛点：**搭一个 agent 很快，但要科学地测它、压它、诊断它，得自己写几百行并发、打分、判官、报告的胶水代码**——而且框架之间各搞一套，没法横向比较。

A-Lang 把这件事收敛成一个统一的、可组合的内嵌 DSL：

```python
from alang import *

agent = load("mock")                       # 加载任意智能体（mock / 函数 / MCP / HTTP / 本地模型）
press(agent, questions, qps=500, fault_rate=0.3)   # 一行：500 QPS 压测 + 30% 故障注入
compare(agent_a, agent_b, questions)       # 一行：通过率 / 延迟 / token 成本横向对比
diagnose(tracer.export())                  # 一行：trace → 根因 → 最小修复建议
run("帮我比较 LangGraph 和 LlamaIndex")     # 一行自然语言，驱动上面所有动作
```

**没有编译器、没有新语法、不需要学一门新语言——就是 Python。**

---

## 二、六大核心能力

| 能力 | 一句话 | 关键 API |
|---|---|---|
| 🧪 **评测中心** | 数据集、意图标注、P/R/F1、可信度(ECE)、代码可执行验证 | `Dataset` / `evaluate_intent` / `trust_report` / `verify_code` |
| 🔥 **压力与混沌** | 精确令牌桶限速、并发压测、5 类故障注入、断点续跑 | `press` / `inject_faults` / `checkpointed_press` |
| 🏆 **排行榜** | 多智能体同题同限速跑分，公开打分公式，"秒崩"服务无法靠快取胜 | `Leaderboard` / `leaderboard` |
| 🔌 **ALP 评测协议** | 自创纯 HTTP 协议，第三方无需 import A-Lang 即可接入被评测（问答面） | `alp_serve` / `load_agent` |
| 🧭 **A2P 状态上报协议** | 长程运行的 JSON/JSONL 状态报告：中断/恢复/步数预算/跨轮状态检查（过程面） | `alang.horizon` / `A2PRecorder` / `alang a2p validate` |
| 🩺 **AER 评测单** | 评测后的指标、发现、改进建议与复跑命令，交接给下游（诊断面） | `eval_record` / `alang evalcard` |
| 🧠 **意图识别小模型** | Qwen3-0.6B + LoRA 微调，98.7% test 准确率，本地零成本 | `local_intent` / `parse_intent` |
| 🤖 **自然语言驱动** | 一句话驱动评测/压测/切片/诊断/列表，云端+本地三级回退 | `run` / `parse_intent` |

另有：知识库/RAG 评测、知识图谱评测、工具调用评测、多智能体拓扑评测、读写分离压测、降维/聚类/检索加速算法库、HTML 单文件报告导出、MCP 客户端、本地可视化工作台。

---

## 三、真实数据（不掺水）

| 指标 | 数值 | 来源 |
|---|---:|---|
| 意图微调模型 test 准确率 | **98.7%** | Qwen3-0.6B+LoRA 实测，dev 97.3%，7/7 动作 |
| 核心代码规模 | **8549 行 / 30 个模块** | `wc -l alang/*.py` |
| 自动化测试 | **21 套 smoke，18 套开箱通过** | `tests/smoke_v02`~`v22` |
| 运行时依赖 | **0** | 纯 Python 标准库，可选 `qrcode` 仅为二维码 PNG |
| 默认大模型 | **DeepSeek-V4-Pro**（1M 上下文） | OpenAI 兼容，峰谷定价，支持本地 vLLM/SGLang |
| 支持 Python | **3.10+** | — |

> 说明：3 套 smoke（v04–v06）依赖外置评测中心的 `core` 包，属于可选集成，非核心回归。

---

## 四、设计亮点（为什么不是又一个玩具库）

1. **零依赖、可离线**：核心纯标准库。云端 DeepSeek 带熔断器，失败或无 key 时**毫秒级回退本地**，不联网、不报错。设 `ALANG_LOCAL_ONLY=1` 可强制全程离线。
2. **自创协议三件套：ALP / A2P / AER**：ALP（`alp/1`）是纯 HTTP 的问答面（`/manifest` + `/eval`），第三方用任意语言写一个 HTTP 服务就能被评测，**不需要 import A-Lang**（见 `docs/ALP_QUICKSTART.md`）；A2P（`a2p/1`）是过程面，用 JSON/JSONL 状态报告记录长程运行的中断、恢复与状态检查；AER（`aer/1`）是诊断面，把评测结果与可执行改进建议交接给下游。边界见 `docs/PROTOCOL_BOUNDARIES.md`。
3. **排行榜防作弊**：打分 `100 × base × (1−error)²`，错误率平方惩罚——一个"秒崩"的服务无法靠低延迟登顶；延迟做 min-max 归一化和噪声容差，避免微秒抖动拉开虚假差距。
4. **可信度可核验**：`trust_report()` 给出 ECE 校准误差与置信度差距，不只报一个准确率数字；`verify_code()` 真的把大模型生成的代码跑起来验证。
5. **双驱动**：Python DSL 与自然语言等价——命令行 `python -m alang run "帮我压测 mock"` 一句话即可跑。

---

## 五、30 秒上手

```bash
pip install alang-dsl          # 安装（导入名是 alang）
python -m alang serve          # 打开本地可视化工作台（浏览器点选式，无需写代码）
```

```python
from alang import *
agent = load("mock")
press(agent, ["宁夏三日游怎么安排？", "帮我切一段文本"], qps=100, duration=3).report()
```

- 📘 5 分钟上手（中文）：[docs/QUICKSTART_CN.md](QUICKSTART_CN.md)
- 🔌 第三方接入指南：[docs/ALP_QUICKSTART.md](ALP_QUICKSTART.md)
- 🧠 意图模型卡：[docs/INTENT_MODEL_CARD.md](INTENT_MODEL_CARD.md)
- 🏁 竞品全景：[docs/A_LANG_COMPETITIVE.md](A_LANG_COMPETITIVE.md)

---

## 六、适合谁

- **智能体开发者**：一行代码拿到压测/对比/诊断能力，不再手搓胶水。
- **算法/平台团队**：统一团队内部的智能体评测标准，用 ALP 接入异构框架。
- **求职者 / 学生**：一个有真实代码、真实微调模型、真实发布闭环（PyPI + GitHub）的硬核项目。
- **研究者**：可信度(ECE)、代码可执行验证、故障注入——可复现的实验基础设施。

---

_A-Lang · Write agents like Python. Test them like a production system._
