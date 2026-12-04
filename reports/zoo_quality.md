# 代码质量体检报告（2026-12-04）

**评分 99.1 / 100（A+ 级）**　扫描 10 个文件、758 行代码

拆开看：**正确性 100.0 / 100**（error 级，影响能否安装运行）、**可维护性 100.0 / 100**（warning 级，技术债）。

| 级别 | 数量 | 含义 |
|---|---|---|
| error | 0 | 会导致运行/导入失败或语义错误，必须修 |
| warning | 0 | 隐蔽 bug 或可维护性风险，建议修 |
| info | 6 | 风格/整洁度提示 |

## 问题分布

| 检查项 | 数量 |
|---|---|
| I201 | 6 |

## 最长的函数所在文件

| 文件 | 最长函数行数 | 最大分支数 | 文件行数 |
|---|---|---|---|
| alang-agent-zoo/launcher.py | 38 | 7 | 165 |
| alang-agent-zoo/run_eval.py | 26 | 5 | 235 |
| alang-agent-zoo/zoo/reliability.py | 21 | 3 | 69 |
| alang-agent-zoo/zoo/serve.py | 20 | 1 | 44 |
| alang-agent-zoo/zoo/grounding.py | 18 | 2 | 109 |
| alang-agent-zoo/zoo/base.py | 14 | 3 | 100 |
| alang-agent-zoo/zoo/tooling.py | 13 | 1 | 87 |
| alang-agent-zoo/zoo/degenerate.py | 12 | 1 | 80 |

## 问题明细（前 120 条）

| 级别 | 检查项 | 位置 | 说明 |
|---|---|---|---|
| info | I201 | alang-agent-zoo/run_eval.py:223 | 库模块里 print 到 stdout |
| info | I201 | alang-agent-zoo/run_eval.py:225 | 库模块里 print 到 stdout |
| info | I201 | alang-agent-zoo/run_eval.py:229 | 库模块里 print 到 stdout |
| info | I201 | alang-agent-zoo/run_eval.py:230 | 库模块里 print 到 stdout |
| info | I201 | alang-agent-zoo/zoo/serve.py:32 | 库模块里 print 到 stdout |
| info | I201 | alang-agent-zoo/zoo/serve.py:37 | 库模块里 print 到 stdout |
