# 代码质量体检报告（2026-12-04）

**评分 95.4 / 100（A+ 级）**　扫描 39 个文件、10441 行代码

拆开看：**正确性 100.0 / 100**（error 级，影响能否安装运行）、**可维护性 100.0 / 100**（warning 级，技术债）。

| 级别 | 数量 | 含义 |
|---|---|---|
| error | 0 | 会导致运行/导入失败或语义错误，必须修 |
| warning | 0 | 隐蔽 bug 或可维护性风险，建议修 |
| info | 34 | 风格/整洁度提示 |

## 问题分布

| 检查项 | 数量 |
|---|---|
| I201 | 24 |
| I202 | 10 |

## 最长的函数所在文件

| 文件 | 最长函数行数 | 最大分支数 | 文件行数 |
|---|---|---|---|
| alang/rw_split.py | 75 | 11 | 255 |
| alang/algos.py | 72 | 17 | 955 |
| alang/press.py | 71 | 12 | 347 |
| alang/suitedsl.py | 71 | 11 | 482 |
| alang/tooling.py | 67 | 15 | 203 |
| tools/release_github.py | 66 | 11 | 180 |
| alang/__main__.py | 65 | 13 | 534 |
| alang/rag.py | 64 | 15 | 623 |

## 问题明细（前 120 条）

| 级别 | 检查项 | 位置 | 说明 |
|---|---|---|---|
| info | I202 | alang/_bridge.py:73 | 已注明理由的静默忽略 |
| info | I202 | alang/_bridge.py:81 | 已注明理由的静默忽略 |
| info | I201 | alang/compare.py:174 | 库模块里 print 到 stdout |
| info | I202 | alang/diagnose.py:175 | 已注明理由的静默忽略 |
| info | I201 | alang/eval.py:136 | 库模块里 print 到 stdout |
| info | I201 | alang/eval.py:140 | 库模块里 print 到 stdout |
| info | I201 | alang/eval.py:166 | 库模块里 print 到 stdout |
| info | I201 | alang/eval.py:170 | 库模块里 print 到 stdout |
| info | I201 | alang/graph.py:109 | 库模块里 print 到 stdout |
| info | I202 | alang/intent_model.py:119 | 已注明理由的静默忽略 |
| info | I201 | alang/leaderboard.py:229 | 库模块里 print 到 stdout |
| info | I201 | alang/leaderboard.py:444 | 库模块里 print 到 stdout |
| info | I202 | alang/mcp_client.py:330 | 已注明理由的静默忽略 |
| info | I201 | alang/modelcard.py:78 | 库模块里 print 到 stdout |
| info | I202 | alang/nl.py:224 | 已注明理由的静默忽略 |
| info | I201 | alang/press.py:137 | 库模块里 print 到 stdout |
| info | I202 | alang/press.py:147 | 已注明理由的静默忽略 |
| info | I202 | alang/press.py:244 | 已注明理由的静默忽略 |
| info | I201 | alang/quality.py:499 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:504 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:506 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:510 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:513 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:521 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:527 | 库模块里 print 到 stdout |
| info | I201 | alang/rw_split.py:120 | 库模块里 print 到 stdout |
| info | I202 | alang/server.py:419 | 已注明理由的静默忽略 |
| info | I202 | alang/server.py:428 | 已注明理由的静默忽略 |
| info | I201 | alang/suite.py:465 | 库模块里 print 到 stdout |
| info | I201 | alang/suitedsl.py:235 | 库模块里 print 到 stdout |
| info | I201 | alang/swarm.py:249 | 库模块里 print 到 stdout |
| info | I201 | alang/swarm.py:283 | 库模块里 print 到 stdout |
| info | I201 | alang/swarm.py:315 | 库模块里 print 到 stdout |
| info | I201 | alang/tooling.py:133 | 库模块里 print 到 stdout |
