# v0.19.7 发版说明 —— 回归门禁（diff）

> 主题：**"这次改动是变好还是变坏"，要能自动判，而不是靠人看两份报告。**
> 顺带修掉一个由"自己和自己比"才暴露的缺陷：`to_dict()` 返回内部引用。

## 一、新增 `alang/diff.py`

```python
from alang import diff_runs, load_result

base = load_result("runs/<base>/result.json")
cand = load_result("runs/<cand>/result.json")
rep = diff_runs(base, cand)          # DiffReport
print(rep.to_markdown())
```

`DiffReport` 包含：可比较性判定（`comparable` / `reason`）、通过率与区间、
逐用例状态迁移（`fixed` / `broken` / `same`）、结论句。

## 二、CLI

```bash
alang diff runs/<base>/result.json runs/<cand>/result.json
alang eval --suite agent_baseline --agent http://127.0.0.1:8800 --diff runs/<base>/result.json
```

退出码：

| 码 | 含义 | CI 该怎么处理 |
|---|---|---|
| 0 | 无回归 | 放行 |
| 4 | 两份结果**不可比**（指纹不同：套件、Python、平台、版本不一致） | 先修尺子，别读分数 |
| 5 | 有回归（基线通过、候选失败） | 拦 |
| 2 | 结果文件读不了 / 不是 result.json | 修路径 |

"不可比"单独成码是关键设计：把"换套件"混进"变差了"，会让团队开始无视这个门禁。

## 三、报告说两件事，不合并成一句

- **区间视角**：两次的 Wilson 区间是否重叠（统计上分不出差别时，不该喊回归）；
- **用例视角**：哪几条从通过变失败（具体到用例 id 与失败断言）。

两句都写，因为它们回答不同问题：前者防"噪声当回归"，后者防"真回归被区间掩盖"。

## 四、修复：`to_dict()` 的共享引用

`RunResult.to_dict()` 与 `Case.to_dict()` 原来返回内部对象的引用。调用方（包括 `diff`
自己）一改返回值，就把内存里的结果对象改坏了。

暴露方式很直接：拿**同一份结果**既当基线又当候选跑 `diff`，居然报出"回归 2 条"。
改为深拷贝后自比为 0 回归。

## 五、测试

- `verify_0197.py` 25/25（可比性、退出码、逐用例迁移、区间重叠、深拷贝）
- 示例 `demo_diff_0197/`：同套件、两个 agent 的真实两次运行，产出"回归 2 条 + 区间重叠"

## 六、已知边界

- 只比较同一套件；跨套件（改了题）一律判不可比，不做"近似对齐"。
- 逐用例比较依赖用例 id 稳定；改 id 会被视为"新增 + 删除"。
- 未 commit / 未打 tag / 未上传 PyPI。

## 七、产物

`alang_dsl-0.19.7-py3-none-any.whl`（262,022 B）、`alang_dsl-0.19.7.tar.gz`（263,533 B）。
