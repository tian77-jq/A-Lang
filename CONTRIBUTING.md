# 贡献指南 · Contributing to A-Lang

感谢愿意帮 A-Lang 变得更好。无论是 bug 反馈、文档修正、评测用例还是代码 PR 都欢迎。

## 快速开始（开发环境）

```bash
git clone https://github.com/tian77-jq/A-Lang.git
cd A-Lang
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -e .
python tests/smoke.py
```

项目核心零第三方依赖（纯标准库），Python 3.10+。

## 提交 Issue

- 使用仓库的 Issue 模板：**Bug report** 或 **Feature request**。
- 说清楚：你运行了什么命令 / 代码、期望结果、实际结果、Python 版本与操作系统；有 trace / 报告时请贴关键片段（注意脱敏密钥与业务数据）。
- 使用问题、想法交流可以到 [Discussions](https://github.com/tian77-jq/A-Lang/discussions)。

## 提交 PR

1. Fork 仓库并基于 `main` 建分支。
2. 改动尽量聚焦；功能新增请补测试（参考 `tests/smoke_v*.py`），修复请补回归断言。
3. 提交前至少跑：

```bash
python -m compileall -q alang
python tests/smoke_v02.py          # 全量 smoke 建议把 tests/smoke_v*.py 都跑一遍
python -m alang quality --strict   # 要求 error=0 warning=0
python tools/suite_gate_selftest.py
```

4. 文本文件使用 LF 行尾（`.gitattributes` 已配置）。
5. PR 描述里写清楚：动机、改了什么、怎么验证；如影响公开接口，请同步更新 `docs/API_FREEZE_v1.md` 相关说明与 CHANGELOG。

## 代码质量约定

- 库模块（`alang/`）不直接 `print`，输出走返回值或报告对象；允许的入口文件见质量规则。
- 不用裸 `except: pass`；确需忽略的异常要加注释说明「刻意忽略」的理由。
- 单函数 ≤ 80 行、分支尽量 ≤ 18、行宽 ≤ 120。
- 对外错误给可操作的一句话提示，CLI 参数/输入错误退出码 2，不甩 traceback。

## 报告安全问题

涉及密钥泄露、任意代码执行等安全问题，请不要公开开 Issue，直接通过 GitHub 私信维护者或邮件联系作者。