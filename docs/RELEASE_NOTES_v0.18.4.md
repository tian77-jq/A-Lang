# A-Lang v0.18.4 — 代码质量 67.40(D) → 95.40(A+)

**主题：不靠豁免，把技术债还掉。** 本版没有新功能，改的全是「读不下去、改不敢改」的地方。

## 一、问题是什么

`alang quality` 自己体检自己，报的是：

```text
评分 67.40（D）  正确性 100.00 / 可维护性 58.40  error=0 warning=31 info=34
```

31 条 warning 全在用户真正会用的模块里：最长函数 173 行、单函数最多 76 个分支、
`webui.py` 有 14 行超长、`compare.py` 的表格渲染逻辑复制了两遍。
当时的选择是「先发功能、债记账」；这一版把账还了。

## 二、改了什么（逐模块）

| 模块 | 改前 | 改后 |
|---|---|---|
| `alang/quality.py` | `check_file()` 173 行 / 76 分支 | `_FileCheck` 类：行级 → 模块级 → 节点级三组规则 |
| `alang/checkpoint.py` | `checkpointed_press()` 105 / 26 | `_plan_total` / `_restore` / `_one_record` / `_aggregate` |
| `alang/compare.py` | `compare()` 101 / 26，`to_markdown()` 22 | `_build_qset` / `_press_one` / `_serial_one`；`_md_press` / `_md_serial` |
| `alang/config.py` | `resolve_diagnose()` 31 分支 | `_pick()` 优先级列表 + `_provider_env_key()` |
| `alang/nl.py` | `run()` 20 分支 | `_ACTIONS` 动作分发表，一动作一函数 |
| `alang/suite.py` | `_compare()` 19 分支 | `_COMPARATORS` 注册表，一类型一判定函数 |
| `alang/report.py` | `compare_html()` 21 分支 | 表头 / 单元格 / 胜出 / P95 四个 helper |
| `alang/webui.py` | 14 行超长、表格 HTML 重复两遍 | `renderTable()` 统一处理 `_win`，去重 |
| `tools/tracking/daily_report.py` | `render()` 124 行 / 33 分支 | 概览 / GitHub / PyPI / 小结 四节独立函数 |

拆法的共同点：**按语义分层，不按行数切**。例如 `_FileCheck` 的三组方法对应三类规则，
以后加一条规则只需加一个方法；`_ACTIONS` / `_COMPARATORS` 是注册表，加动作加类型不必改 if 链。

## 三、结果

```text
代码质量体检：39 个文件 / 12600 行代码
  评分 95.40（A+）  正确性 100.00 / 可维护性 100.00  error=0 warning=0 info=34
```

`info` 34 条保留未动，它们不是缺陷：24 条是库模块里的 `print`（CLI 输出路径）、
10 条是「已注明理由的刻意忽略」。

动物园自己的体检维持 **99.10（A+）**，未受影响。

## 四、行为等价的证据

重构最容易出的事是「分数变好了，行为悄悄变了」。本版用两道闸挡：

1. **逐字节对照**：`daily_report.render()` 与 `Leaderboard.to_markdown()`（无断言 / 弱 / 计数型 / 强
   四档）在重构前后各渲染一次做 diff。日报**完全一致**；排行榜除名次与延迟数字（实时测量）外，
   结构、文案、并列说明全部一致。
2. **回归测试**：`smoke_v22` 6 组 / `smoke_v23` 7 组 / `smoke_v24` 4 组 / `smoke_v25` 9 组，26 组全绿。

## 五、顺带修掉一个真 bug

`CheckSpec` 的 `lte` / `gte` 判定在阈值不是数字时（例如误写成 `"快"`），原实现会
`float(...)` 返回 `None` 后直接比较，抛 `TypeError` 把整轮评测打断。现在返回 `False`，
该条断言判为未通过，其余用例继续跑完——评测工具不该被一条写错的断言搞崩。

## 六、升级

```bash
pip install -U alang-dsl
alang quality          # 期望：95.40（A+），0 warning
```

公开 API 无变更；`_` 开头的辅助函数属内部实现，不承诺稳定。
