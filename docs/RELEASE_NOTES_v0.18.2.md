# A-Lang v0.18.2 发布说明

**主题：把「榜上的差别」变成可复现的事实——随仓库附带的动物园 + 两处评分修复。**

---

## 一、新增 `alang-agent-zoo/`（20 个智能体）

仓库根目录新增一个独立子项目：20 个行为可一句话说清的智能体，每个只做一件事，
专门用来检验评测口径能不能分辨它。

```bash
cd alang-agent-zoo
python launcher.py start        # 20 个 ALP 服务（8801–8820），走真实 HTTP
python run_eval.py --all --findings
```

- 五大家族：有出处（5）· 幻觉（3）· 退化（5）· 可靠性（3）· 工具（4）
- 八套口径：`qa_grounded` / `qa_citation` / `qa_content` / `tool_flow` /
  `tool_args` / `abstain` / `structure` / `perf`
- 产出 `reports/zoo/*.{md,json,html}` 与 `EVAL-FINDINGS.md`，**所有数字来自真实运行**
- 边界说明：动物园是仓库子项目，**没有打进 wheel**。`pip install alang-dsl` 的用户取不到它，
  需从源码仓库（`git clone`）运行；库本体不依赖动物园。

同一批智能体、同一批题，只换断言：

| 口径 | 档位 | 编造型 |
|---|---|---|
| `structure`（只查答了没） | weak / 72 | 100% 通过、第 1 名 |
| `qa_grounded`（要引用） | strong / 100 | 0% 通过、第 14 名、0 分 |
| `qa_citation`（引用要指到具体文档） | strong / 100 | 0% 通过、第 12 名、0 分 |

## 二、修复：`citation_contains` 只写在文档里，没实现

`alang/assertions.py` 把 `citation_contains` 归入强断言（GROUNDED_CHECKS），
但 `alang/agent.py` 的断言表里没有这个名字。用户照建议写上去，每条都判
「未知断言名」→ 全榜全错。

现在真正实现：至少一条引用包含给定子串才算过，`ASSERT_NAMES` 同步收录。
它与 `citations_gte` 的差别在动物园里是实测的：假引用在 `citations_gte=1` 下
拿 99.67 分排第一，在 `citation_contains="doc#xixia"` 下 0% 通过。

## 三、修复：0 通过也能拿约 50 分的保底漏洞

旧公式 `0.5×通过率 + 0.3×延迟分 + 0.2` 在「有断言但一条没过」时仍有 0.2 保底 +
最高 0.3 的延迟分，于是**一个满口编造但飞快的智能体拿 49.8 分，压过答对但慢的 70 分**。
分数低是相对的，但它不该有「及格线附近」的绝对值。

规则：**有断言且通过率为 0 → 0 分**；原始分保留在 `score_raw`，`notes` 里写明原因。
`perf`（无断言）不受影响，仍按吞吐/延迟给分并封顶 55。

## 四、验证

```bash
python tests/smoke_v24.py     # 4 组，v0.18.1 的防线仍在
python tests/smoke_v25.py     # 8 组，动物园 + 两处修复
python tests/smoke_v23.py     # 7 组
python -m tests.smoke_v22     # 6 组（必须 -m 方式跑）
```

`smoke_v25` 覆盖：零通过封零、`citation_contains` 生效、花名册 20 个 id/端口/构建、
强断言挡编造、弱断言只算性能、拒答可测、工具次数与参数、真实 ALP HTTP 端到端。

## 五、已知边界（写在动物园 README 里）

- 20 个智能体是确定性替身，证明「口径能分辨行为」，不证明「谁家模型更强」。
- 延迟人工注入（0.3–150ms），不能当性能基准。
- `qa_grounded` 这类「只数引用条数」的强断言仍可被伪造引用骗过；
  需要出处可信时用 `citation_contains`（`preset("qa_grounded", citation_contains="…")`）。
