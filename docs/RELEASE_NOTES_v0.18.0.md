# A-Lang v0.18.0 — 从「一套工具」到「一条流水线」

> 上一版（v0.17.x）解决的是**分发**：pip / GitHub Release / 一键脚本 / 双击启动。
> 这一版解决的是**自洽**：装完不依赖任何外置组件就能把智能体从头测到尾，
> 并且这条链路每一段的数字都是真实跑出来的。

- 版本：`0.18.0`（PyPI `alang-dsl`）
- 协议：ALP `alp/1` **冻结发布**，规范见 [`docs/ALP_SPEC.md`](ALP_SPEC.md)
- 兼容性：Python 3.10+，零第三方依赖，无破坏性 API 变更

---

## 1. 修掉的真实缺陷（不是重构，是 bug）

| 问题 | 现象 | 修法 |
|---|---|---|
| 套件评测硬依赖外置 `core` 包 | `pip install alang-dsl` 后调用 `s.to_suite()` / `eval_suite()` 直接 `ModuleNotFoundError`，违背「装完即用」承诺 | 新增 `alang/suite.py` 原生评测引擎；`to_suite()` / `suite_from_json()` / `verify_roundtrip()` / `eval_suite()` 统一「优先 core，缺失回退原生」 |
| `retrieve()` 在分数并列时崩溃 | `sorted((score, chunk))` 元组比较退化成对象比较，抛 `TypeError: '<' not supported between instances of 'Chunk'` | 改为只按分数排序（稳定排序保留语序） |
| ALP 服务遇坏 JSON 返回 500 | 压测侧看到的是连接/协议错误，真实错误率被污染 | 坏 JSON / 非对象 body 一律 `200 + decision=ERROR`，符合协议第 3.1 节 |
| 测试会读到开发者本机真实 key | 单元测试可能误连云端并计费 | 新增 `ALANG_HOME` 环境变量，配置根目录可隔离到临时目录 |
| 意图启发式把「列出所有套件」判成评测 | `list` 规则优先级低于 `eval` 的「套件」关键词 | 调整规则顺序，并补齐「切成小块 / 套件 / 用例」等表达 |
| 11 处未使用导入、9 处无说明的静默异常 | 死代码误导读者；吞异常让排障无迹可寻 | 全部清理；静默异常补「刻意忽略：原因」 |
| 内置套件没被打进 wheel | 装完 `alang eval --suite agent_baseline` 报「找不到套件」 | 套件移入 `alang/suites/`，`package-data` 打包；安装后用干净 venv 实测通过 |
| `alang quality` 在安装态崩溃 | 默认路径包含源码树才有的 `tools/`，安装后不存在直接 FileNotFoundError | 路径不存在时跳过，兜底体检包目录 |

## 2. 新增能力

### 2.1 一体化评测引擎（`alang/suite.py`）

```python
from alang import suite, run_suite, mock_agent, save_suite, load_suite

with suite("cement_qa", version="1.0") as s:
    s.case("3 月销售额是多少？", decision="ANSWER", tags=["sales"])
    s.case("帮我订酒店", contains="酒店")

agent = mock_agent()
run_suite(s.to_suite(), agent, out_dir="runs")   # 出 result.json + report.md
```

- 判分规则 10 种：`equals / contains / not_contains / truthy / is_null / exists /
  len_gte / lte / gte / regex`，路径支持 `resp.* / expect.* / case.*`。
- 门禁：`thresholds` 不达标会如实标「未达标」并列出未达标项。
- 稳定性：`repeat>1` 时全部通过才算通过，并单独统计 `flaky` 用例数。
- 指标：通过率 / 错误率 / 平均·P50·P95·最大延迟 / 分组（tag）通过率。

### 2.2 全流程编排（`alang/pipeline.py`）

```bash
alang pipeline --agent mock --qps 20 --duration 2 --out reports/pipeline
```

六段链路，每段都有独立得分与改进建议：

| 环节 | 度量 | 实现要点 |
|---|---|---|
| 大脑 | 意图准确率（8 条标注集） | 本地启发式，离线确定 |
| 手脚 | 工具调用通过率 / 参数准确率 / 故障回退率 | 内置可控工具环境 + 故障工具 |
| 知识 | 召回率 − 上下文成本，RSI 自动搜切片×top_k | UCB1 搜索，记录学习曲线 |
| 压力 | 实际 QPS / P50·P95·max / 错误率 | 令牌桶定速 + 线程池 |
| 自愈 | 注入故障 → 诊断根因 → 加重试 → 复测恢复率 | `FaultInjector` + `diagnose` + retry 包装 |
| RSI | 基线分 vs 最优分、提升幅度、最优参数 | 对并发/重试旋钮做 UCB1 搜索 |

实测（mock 后端，Windows / Python 3.13）：

```
总分 99.2 / 100   结论：可上线（各项均衡，建议灰度）
大脑 100 | 手脚 100 | 知识 95 | 压力 100 | 自愈 100 | RSI 100
```

### 2.3 ALP v1 规范冻结 + 一致性检查

```bash
alang alp serve  --agent mock --port 8800     # 参考服务
alang alp verify --endpoint http://127.0.0.1:8800
alang alp spec                                 # 打印规范全文
```

- 规范：传输层、`/manifest`、`/eval` 字段表、错误语义、版本演进、合规基线。
- 一致性检查 12 项，实测 **12/12 合规**：manifest 自描述、字段齐全、字段类型、
  `decision` 合法性、`latency_ms` 非负、多轮可用、未知路径 404、坏 JSON 不崩等。
- 结论回答：**协议已发布**，第三方可不装 `alang` 实现，用 `alp verify` 自证合规。

### 2.4 算法目录扩到智能体全链路（23 个 / 9 类）

```bash
alang algos                       # 按分类列出，带「所属环节」
alang algos --describe hybrid_rrf # 人话讲解 + 实现状态
alang algos --bench               # 检索算法横向对比
```

| 环节 | 算法 |
|---|---|
| 知识 | 切片 5 种（固定/句子/递归/语义/父子/本体论）、BM25、RRF 混合、RP/PCA 降维、k-means、IVF、PQ |
| 手脚 | UCB1 工具选择、贪心基线 |
| 协作 | 星型、辩论式 |
| 自我优化 | RSI（UCB 搜索）、随机搜索 |
| 模型 | SFT / LoRA / QLoRA / DPO / 蒸馏（标注 `impl=guide`：方法论条目，本包不含训练代码） |

实现状态字段是刻意加的：方法论文档不能冒充可运行代码。

检索对比实测（同一语料 1290 字 / 7 条查询 / top_k=1）：

| 算法 | 召回率 | MRR | 平均上下文(字) | 平均耗时(ms) |
|---|---|---|---|---|
| bigram 词法 | 100.0% | 1.000 | 238 | 0.20 |
| BM25 | 100.0% | 1.000 | 238 | 0.01 |
| 向量(ngram) | 85.7% | 0.857 | 238 | 1.22 |
| RRF 混合 | 85.7% | 0.857 | 238 | 1.32 |

结论如实：这组语料上 BM25 最强，向量在「短码能省多少内存」这类字面查询上掉分，
RRF 融合没有自动变好——融合不是万能药，需要按语料验证。

### 2.5 代码质量自检（`alang/quality.py`）

```bash
alang quality --md reports/quality/quality.md --json reports/quality/quality.json
```

纯 AST 静态检查，13 类问题：语法错误、缺 docstring、`__all__` 悬空引用、未使用导入、
重名定义、可变默认参数、裸 except、静默 except、超长函数、高分支、超长行、
模块级重量级导入、`eval/exec`、TODO 残留、库内 print。

评分拆成两维：**正确性**（只看 error 级）与**可维护性**（warning 级技术债），
避免一个「长函数」把整体分数打到 0 而看不出到底能不能用。

当前（38 文件 / 11,975 行）：**正确性 100 / 可维护性 59.6**，0 error / 31 warning / 33 info。
剩余 warning 是可核对的既有技术债（`checkpointed_press` 105 行、`compare()` 101 行、
`resolve_diagnose` 31 分支等），本版未做行为改动，全部列在报告里。

### 2.6 CLI 一览（新增 5 个命令）

```
eval       跑套件（不再需要外置评测中心）
pipeline   全流程六段
alp        serve / verify / spec
algos      列目录 / 讲解 / 对比
quality    代码质量体检
```

`__main__.py` 的 argparse 注册按「智能体本体 / 小模型 / 评测运维」三组拆分，
新增命令不再堆在一个函数里。

## 3. 验证（可复现）

| 项 | 命令 | 结果 |
|---|---|---|
| 全量测试 | `for f in tests/smoke_v*.py tests/smoke.py tests/acceptance.py; do python "$f"; done` | **24/24 通过**（v0.17.1 时为 18/21，3 套因缺 `core` 失败） |
| 套件评测 | `alang eval --suite agent_baseline --agent mock --repeat 2` | 5 例 100%，门禁达标 |
| 全流程 | `alang pipeline --agent mock --qps 20 --duration 2` | 总分 99.2，六段全绿 |
| 协议一致性 | `alang alp verify --endpoint <参考服务>` | 12/12 合规 |
| 算法对比 | `alang algos --bench` | 4 路检索，BM25 100% / 向量 85.7% |
| 质量体检 | `alang quality` | 0 error，正确性 100 |

测试从 21 套增加到 24 套；新增 `tests/smoke_v23.py` 覆盖本版全部新能力。

## 4. 已知边界（不吹）

- 意图启发式对「你好」这类寒暄仍会落到默认动作 `eval`：动作枚举里暂无 `chat`，
  加动作属于契约变更，留到下个小版本。
- 报告里的 RSI 段在 mock 后端上「提升 +0%」：基线已满分，确实没有优化空间；
  真实服务（有长尾/错误）才看得出收益。
- 知识段默认语料只有 1290 字，切片的差异被压缩；上业务语料才具备参考价值。
- `impl=guide` 的微调条目只有方法说明，训练脚本不随包分发。
- 远程 `git push` 在本机网络下仍可能 502（需等网络恢复后 `git fetch && git reset --hard origin/main`）。

## 5. 升级

```bash
pip install -U alang-dsl==0.18.0
python -c "import alang; print(alang.__version__)"   # 0.18.0
alang pipeline --agent mock --qps 20 --duration 2   # 一条命令自检
```
