# v0.18.2 独立复核记录（2026-12-04 10:30–10:55）

> 复核对象：提交 `374b3f7`（feat(v0.18.2): 内置 20 体 Agent 动物园 + 两处评分修复）
> 复核方式：不采信报告结论，全部从代码与运行结果重新取得。
> 执行者：WorkBuddy（独立于产出方）

## 一、静态核实

| 声明 | 核实结果 | 证据 |
|---|---|---|
| 提交 `374b3f7` 存在 | 属实 | `git log -1` 返回该哈希，父提交 `1abf1d6` |
| 本地领先远程 1 个提交 | 属实 | `git rev-list --count origin/main..main` = 1 |
| 版本 0.18.2 | 属实 | `pyproject.toml:7`、`alang/__init__.py:68` 均为 0.18.2 |
| `citation_contains` 已实现 | 属实 | `alang/agent.py:210` 定义 `_chk_citation_contains`，`:232` 注册进断言表 |
| 零通过封零 | 属实 | `alang/leaderboard.py:317` `if w.asserted and w.pass_rate == 0.0` |
| 动物园 20 体、8 套口径 | 属实 | `registry.json` + `zoo/` 六模块 + `questions.json` 8 组 |

## 二、运行核实

```
python tests/smoke_v25.py   → 8 组全过
python tests/smoke_v24.py   → 4 组全过
python tests/smoke_v23.py   → 7 组全过
python tests/smoke_v22.py   → 6 组全过
python -m alang quality --path alang-agent-zoo → 99.10（A+），0 error / 0 warning / 6 info
```

服务起停：`launcher.py start` 起 20/20 成功；`launcher.py stop` 后在线 0/20，8801–8820 端口无残留监听。

## 三、关键结论复现（inline 模式，与产出方 HTTP 模式交叉验证）

| 口径 | 产出方报告（HTTP） | 本次复核（inline） | 是否一致 |
|---|---|---|---|
| `qa_grounded` 榜首 | 假引用 99.66 / 100% | 假引用 99.64 / 100% | 一致（延迟分随负载波动 ±0.1） |
| `qa_citation` 榜首 | 检索增强 100% | 检索增强 99.33 / 100%，假引用跌出前 5 | 一致 |
| `structure`（弱断言）榜首 | 复读机 72.00，标「性能榜首」 | 复读机 72.00，标「性能榜首」，编造型 72.00 第 2 | 一致 |
| 编造型在强断言下 | 0% 通过、0 分 | 0 分（原始分留痕） | 一致 |

三条产品缺陷判断因此成立：

1. 默认 `qa_grounded` 只数引用条数，假引用能拿榜首——这是可复现的口径漏洞，不是偶发。
2. 弱断言下「复读机」能拿 72 分并列第一，榜面必须靠「性能榜首」标注才不会误导。
3. 零通过封零已生效：编造型、空答、必崩等均落到 0.00，速度不再能替代正确性。

## 四、本次复核的边界与遗留

- **HTTP 全量未能跑通**：`run_eval.py --all --mode http` 在本机沙箱被中断（SIGTERM，无输出），20 并发连接触发了执行环境限制，非代码异常。小规模 HTTP 端到端由 `smoke_v25` 第 8 组覆盖并通过（2 名参赛者按 `/manifest` 取名，分数与进程内一致）。
- 因该中断，`reports/zoo/` 下 `qa_grounded`、`qa_citation`、`structure` 三套的 HTTP 原始产物保持产出方版本未改动；本文件的三行复核数字来自 inline 复跑。
- **`alang-agent-zoo` 不在 wheel 内**：构建产物的 43 个文件中只有 `alang/suites/agent_baseline/suite.json`，无 zoo。`pip install alang-dsl` 的用户拿不到动物园，只能从源码仓库取。文档中「内置」一词据此需要限定为「随源码仓库附带」。
- **`alang quality` 行数口径不一致**：终端输出 1003 行，同次生成 Markdown 写 761 行，两处统计口径不同，属报告渲染缺陷，不影响评分。

## 五、复跑命令

```bash
cd alang-agent-zoo
python launcher.py start
python run_eval.py --all --mode http      # 完整 HTTP 端到端（需本机允许 20 并发本地连接）
python run_eval.py --set qa_citation --mode inline   # 单口径快速复核
python launcher.py stop
```
