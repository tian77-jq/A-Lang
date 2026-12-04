# 代码质量体检报告（2026-12-04）

**评分 67.4 / 100（D 级）**　扫描 39 个文件、10297 行代码

拆开看：**正确性 100.0 / 100**（error 级，影响能否安装运行）、**可维护性 58.4 / 100**（warning 级，技术债）。

| 级别 | 数量 | 含义 |
|---|---|---|
| error | 0 | 会导致运行/导入失败或语义错误，必须修 |
| warning | 31 | 隐蔽 bug 或可维护性风险，建议修 |
| info | 34 | 风格/整洁度提示 |

## 问题分布

| 检查项 | 数量 |
|---|---|
| I201 | 24 |
| I202 | 10 |
| W104 | 4 |
| W105 | 10 |
| W106 | 17 |

## 最长的函数所在文件

| 文件 | 最长函数行数 | 最大分支数 | 文件行数 |
|---|---|---|---|
| alang/quality.py | 173 | 76 | 475 |
| tools/tracking/daily_report.py | 124 | 33 | 326 |
| alang/checkpoint.py | 105 | 26 | 167 |
| alang/compare.py | 101 | 26 | 268 |
| alang/rw_split.py | 75 | 11 | 255 |
| alang/algos.py | 72 | 17 | 955 |
| alang/press.py | 71 | 12 | 347 |
| alang/suitedsl.py | 71 | 11 | 482 |

## 问题明细（前 120 条）

| 级别 | 检查项 | 位置 | 说明 |
|---|---|---|---|
| warning | W104 | alang/checkpoint.py:63 | 函数 checkpointed_press 过长（105 行 > 80） |
| warning | W105 | alang/checkpoint.py:63 | 函数 checkpointed_press 分支过多（26 > 18） |
| warning | W105 | alang/compare.py:106 | 函数 to_markdown 分支过多（22 > 18） |
| warning | W104 | alang/compare.py:168 | 函数 compare 过长（101 行 > 80） |
| warning | W105 | alang/compare.py:168 | 函数 compare 分支过多（26 > 18） |
| warning | W105 | alang/config.py:109 | 函数 resolve_diagnose 分支过多（31 > 18） |
| warning | W105 | alang/leaderboard.py:292 | 函数 to_markdown 分支过多（19 > 18） |
| warning | W105 | alang/nl.py:340 | 函数 run 分支过多（20 > 18） |
| warning | W104 | alang/quality.py:227 | 函数 check_file 过长（173 行 > 80） |
| warning | W105 | alang/quality.py:227 | 函数 check_file 分支过多（76 > 18） |
| warning | W105 | alang/report.py:195 | 函数 compare_html 分支过多（21 > 18） |
| warning | W105 | alang/suite.py:315 | 函数 _compare 分支过多（19 > 18） |
| warning | W106 | alang/webui.py:222 | 行过长（129 列 > 120） |
| warning | W106 | alang/webui.py:223 | 行过长（134 列 > 120） |
| warning | W106 | alang/webui.py:251 | 行过长（224 列 > 120） |
| warning | W106 | alang/webui.py:253 | 行过长（124 列 > 120） |
| warning | W106 | alang/webui.py:271 | 行过长（162 列 > 120） |
| warning | W106 | alang/webui.py:314 | 行过长（198 列 > 120） |
| warning | W106 | alang/webui.py:317 | 行过长（138 列 > 120） |
| warning | W106 | alang/webui.py:318 | 行过长（158 列 > 120） |
| warning | W106 | alang/webui.py:342 | 行过长（140 列 > 120） |
| warning | W106 | alang/webui.py:343 | 行过长（160 列 > 120） |
| warning | W106 | alang/webui.py:345 | 行过长（136 列 > 120） |
| warning | W106 | alang/webui.py:347 | 行过长（157 列 > 120） |
| warning | W106 | alang/webui.py:358 | 行过长（129 列 > 120） |
| warning | W106 | alang/webui.py:379 | 行过长（142 列 > 120） |
| warning | W104 | tools/tracking/daily_report.py:162 | 函数 render 过长（124 行 > 80） |
| warning | W105 | tools/tracking/daily_report.py:162 | 函数 render 分支过多（33 > 18） |
| warning | W106 | tools/tracking/daily_report.py:184 | 行过长（122 列 > 120） |
| warning | W106 | tools/tracking/daily_report.py:185 | 行过长（130 列 > 120） |
| warning | W106 | tools/tracking/daily_report.py:219 | 行过长（121 列 > 120） |
| info | I202 | alang/_bridge.py:73 | 已注明理由的静默忽略 |
| info | I202 | alang/_bridge.py:81 | 已注明理由的静默忽略 |
| info | I201 | alang/compare.py:164 | 库模块里 print 到 stdout |
| info | I202 | alang/diagnose.py:175 | 已注明理由的静默忽略 |
| info | I201 | alang/eval.py:136 | 库模块里 print 到 stdout |
| info | I201 | alang/eval.py:140 | 库模块里 print 到 stdout |
| info | I201 | alang/eval.py:166 | 库模块里 print 到 stdout |
| info | I201 | alang/eval.py:170 | 库模块里 print 到 stdout |
| info | I201 | alang/graph.py:109 | 库模块里 print 到 stdout |
| info | I202 | alang/intent_model.py:119 | 已注明理由的静默忽略 |
| info | I201 | alang/leaderboard.py:229 | 库模块里 print 到 stdout |
| info | I201 | alang/leaderboard.py:426 | 库模块里 print 到 stdout |
| info | I202 | alang/mcp_client.py:330 | 已注明理由的静默忽略 |
| info | I201 | alang/modelcard.py:78 | 库模块里 print 到 stdout |
| info | I202 | alang/nl.py:224 | 已注明理由的静默忽略 |
| info | I201 | alang/press.py:137 | 库模块里 print 到 stdout |
| info | I202 | alang/press.py:147 | 已注明理由的静默忽略 |
| info | I202 | alang/press.py:244 | 已注明理由的静默忽略 |
| info | I201 | alang/quality.py:439 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:444 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:446 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:450 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:453 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:461 | 库模块里 print 到 stdout |
| info | I201 | alang/quality.py:467 | 库模块里 print 到 stdout |
| info | I201 | alang/rw_split.py:120 | 库模块里 print 到 stdout |
| info | I202 | alang/server.py:419 | 已注明理由的静默忽略 |
| info | I202 | alang/server.py:428 | 已注明理由的静默忽略 |
| info | I201 | alang/suite.py:426 | 库模块里 print 到 stdout |
| info | I201 | alang/suitedsl.py:235 | 库模块里 print 到 stdout |
| info | I201 | alang/swarm.py:249 | 库模块里 print 到 stdout |
| info | I201 | alang/swarm.py:283 | 库模块里 print 到 stdout |
| info | I201 | alang/swarm.py:315 | 库模块里 print 到 stdout |
| info | I201 | alang/tooling.py:133 | 库模块里 print 到 stdout |
