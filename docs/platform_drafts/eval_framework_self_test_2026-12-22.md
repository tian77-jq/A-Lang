# 真实 trace 只有 7 个 span，96 分也不敢直接信：评测框架最该先被评测的 4 个地方

> 先说结论：我把两个真实 Agent 运行接进 A-Lang 后，**OpenAI Agents SDK 0.29.0 的 7 个 span 和 LangGraph 1.3.5 的 9 个 span 都能被 `--trace-format auto` 自动识别，`alang observe` 都给出 96.0 / A、0 个错误 span**。但同一天，我给评测框架补了 54 个离线测试，才发现 4 个比分数更值得写出来的坑：**空输入会造出假 span、坏 JSON 不该让程序崩、适配器会改原数据、发布版本会漂移。**

评测框架总在评测别人。可如果它自己接到一段脏 trace 就崩溃，或者把空对象当成一条合法运行，那它给出的 96 分也只是“看起来很美”。

这次我把这套“评测框架先评测自己”的过程完整摊开，所有数字都来自本地真实运行和仓库里的测试。

## 实验：两个真实 trace，同一道题

这次不是手写假 span，而是真的跑了两个开源 Agent 框架：

| 项目 | OpenAI Agents SDK | LangGraph |
|---|---:|---:|
| 版本 | 0.29.0 | 1.3.5 |
| 模型 / 端点 | qwen-plus / DashScope 兼容端点 | qwen-plus / DashScope 兼容端点 |
| 任务 | 查西夏陵学生票价格并给出引用 | 同一道题 |
| 捕获 span 数 | 7 | 9 |
| `observe --trace-format auto` | 96.0 / A | 96.0 / A |
| 错误 span | 0 | 0 |

两份 trace 都已脱敏放进仓库：

- `tests/fixtures/real_traces/openai-agents_raw.json`
- `tests/fixtures/real_traces/langgraph_raw.json`

最直接的复现：

```python
from alang.observe import observe

rep = observe(
    "tests/fixtures/real_traces/openai-agents_raw.json",
    trace_format="auto",
)
print(rep.observability_score, rep.grade, rep.span_count, rep.error_spans)
# 96.0 A 7 0
```

注意：**96.0 是可观测性分数，不是“这个 Agent 的答案一定对”**。它说明这段 trace 的关联、完整性、错误可见性、延迟和失败归因等维度表现好；其中成本维度只有 60 分，因为 token/成本属性覆盖只有 29%，P95 延迟与成本还不能完整按步归因。把 96 分当成“上线许可证”，是另一个坑。

## 坑 1：空输入会“造”出一个假 span

这是补测试时最值得记的一个。

原来的 `adapt_langgraph` 里有一行：

```python
runs = list(data.get("runs") or data.get("traces") or data.get("spans") or [data])
```

如果传进来的是空字典 `{}`，前面的 `or` 全部落空，最后就会把 `[data]` 当成一条 run，于是**凭空生成一个空 span**。对一个评测工具来说，这很危险：调用方传错文件，框架不报错，反而给你一个“有 span、有分数”的结果。

修复后的判断更严格：只有确实出现 `runs/traces/spans`，或者像单条 run 一样带 `run_type/start_time/parent_run_id`，或者带 `id + name/trace_id`，才当成有效运行；否则返回空列表。

这类边界不靠“看代码觉得没问题”是发现不了的，必须拿坏输入去打它。

## 坑 2：坏 JSON、空文件、非对象数组，应该给 warning，而不是崩

真实世界里 trace 文件至少有四种坏法：写了一半的 JSON、0 字节空文件、`[1,2,3]` 这种数组、`{"spans":[{}]}` 这种空壳。

这次把它们全部写进 `tests/smoke_v54.py`，要求是：**不崩溃、能说出哪里不对、结果不要假装正常**。实际行为：

| 坏输入 | `observe` 的行为 |
|---|---|
| `not json` | 0 span，warning：第 1 行不是合法 JSON，已跳过 |
| 空文件 | 0 span，warning：trace 文件为空 |
| `[1, 2, 3]` | 0 span，warning：JSON 数组里有 3 个非对象元素，已跳过 |
| `{"spans": [{}]}` | 1 span，0 错误，分数 18.5——不是崩溃，但会明确暴露信息不足 |

这比“直接抛异常”或者“静默吞掉返回空报告”都好：**调用方知道数据坏了，且知道坏在哪。**

## 坑 3：适配器不能修改原始输入

trace 适配器的作用是“把别的框架的格式翻译成 A-Lang 的 span”。它不应该顺手把原始数据改掉。

原因很实际：同一份 raw trace 可能要分别跑 `auto` 和显式格式、跑多次评测、留档做回归。如果第一次 `adapt_trace()` 改了原始对象，第二次结果就可能不同——那你的“复现”是假的。

所以 `smoke_v54` 里做了 `deepcopy` 对比：适配前后原始 JSON 必须完全相等，并且每个适配后的 span 都要有 `span_id` 和 `name`。这看起来是小事，但它是评测可复现性的底线。

## 坑 4：版本漂移会让“看文档安装”变成另一套东西

补发布契约测试时，我把几个地方强制对齐：

- `pyproject.toml` 的版本
- `alang.__version__`
- `CITATION.cff` 的版本
- README 顶部版本徽章
- ALP / A2P / AER / 协议边界 / A2P schema 在 `docs/` 与 `alang/specs/` 的两份副本

因为真实踩过一次：GitHub 最新 Tag 是 `v0.19.10`，而 PyPI 上的 `alang-dsl` 还是 `0.19.9`。读者照着 README 执行 `pip install alang-dsl`，拿到的不是文章里说的版本。后来查发布日志，原因是 PyPI 的 Trusted Publisher 没配好（`invalid-publisher`）。这不是代码 bug，但用户感知上就是“你文档写的和装到的不一样”。

所以现在有 `tests/smoke_v53.py`：**只要版本或规范副本一漂移，测试直接红。** 当前修复进度是：0.19.10 先走 GitHub Release wheel 安装，PyPI 同步等 Trusted Publisher 配好后再补。

## 这些测试现在怎么跑？

新增了一个零依赖的总入口：

```bash
python tests/run_smoke_all.py
# Smoke summary: 54/54 passed, 0 failed, 约 135 秒
```

它自动设置 `PYTHONPATH`，所以早期没有自己处理导入路径的 `smoke_v09`～`smoke_v21` 也能一起跑；还支持 `--only`、`--fail-fast`、`--timeout`。另外：

```bash
python -m alang quality --strict
# error=0（仍有 63 条可维护性 warning，后续继续还）
```

本次还修掉了两个未使用导入和一个静默 `pass`，质量门禁从 `error=2` 变成 `error=0`。当前全套 smoke 是 54 个，其中 `smoke_v54` 专门守真实 trace 夹具和坏输入边界。

## 边界：别把这篇文章读成“96 分=全面可靠”

必须说清楚：

- 真实 trace 只有 **2 个框架版本 × 1 个模型 × 1 个端点 × 1 道题**；
- 96.0 是可观测性评分，不等于回答正确率，也不代表跨模型稳定；
- 坏输入测试是本地构造的合成样例，不代表覆盖了所有线上异常；
- 0.19.10 目前仍从 GitHub Release 安装，PyPI 还是 0.19.9；
- 单次运行结果不能外推成“某框架比某框架强”，框架对比请看同一天的三框架实测文章。

## 一句话

**评测框架最该先被评测的，不是它能打多少分，而是它在坏数据、空输入、版本漂移面前，会不会安静地骗你。**

---

**复现与反馈**

- 本仓库：<https://github.com/tian77-jq/A-Lang>
- 安装（0.19.10 从 GitHub Release；PyPI 待同步）：`pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl`
- 单测真跑：`python tests/run_smoke_all.py --only smoke_v54.py`
- 真实 trace 夹具：`tests/fixtures/real_traces/`
- 真实问题/想接入的框架：<https://github.com/tian77-jq/A-Lang/issues/1>

如果这篇帮你少踩一次评测的坑，欢迎给仓库一个 Star，或把你遇到过的脏 trace 发到 Issue——被采纳的案例会进入下一版回归集。