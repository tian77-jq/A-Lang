# v0.19.4 发版说明 —— `--version` 与 `py.typed`

> 主题：**装上了，要能问出装的是哪版；写代码，要能被类型检查器看懂。**
> 两条都是"别人的工程习惯"，缺了不致命，但每次外部验收都会被记一条。

## 一、`alang --version` / `alang -V`

原来只能 `python -c "import alang; print(alang.__version__)"`。现在：

```text
$ alang --version
alang 0.19.4
```

- 走 argparse 的 `action="version"`，不触发任何模型/网络初始化；
- 与 `alang.__version__`、`pyproject.toml` 三处同源（打包时以 `pyproject.toml` 为准）。

## 二、`py.typed`（PEP 561）

源码本来就有完整类型注解，但没有 `py.typed` 标记，下游 `mypy` 一律按"无类型包"处理，
注解等于白写。现在：

- 新增 `alang/py.typed`（空文件）；
- `pyproject.toml` 的打包配置显式包含它；
- 装完之后 `mypy` 能读到 `Agent` / `Answer` / `Suite` 等类型。

验证：干净 venv 装 wheel → `mypy -c "from alang import load_agent"` 不再报
"skipping analyzing ... (no py.typed)"。

## 三、一处更正

上一轮曾报"`press_html` 不渲染题干"。复核结论：**它一直渲染**，是探针没设 `expect`，
把空断言当成了渲染缺失——测试方误判，代码未改。留档以免重复排查。

## 四、测试

- `verify_0194_recheck.py` 全项通过（`--version` 退出码、输出格式、`py.typed` 随 wheel 分发）
- 质量 94.90（A）/ error 0 / warning 0

## 五、已知边界

- 未 commit / 未打 tag / 未上传 PyPI。
