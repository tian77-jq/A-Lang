# v0.19.8 发版说明 —— JUnit 出口铺到"多后端跑分"和"全流程"

> 主题：**一口井一口井接上 CI。** 0.19.6 只让套件评测能出 JUnit，这一版把
> `leaderboard`（多参赛者）和 `pipeline`（多阶段）也接上，三种出口共用一份文档骨架。

## 一、多后端跑分 → JUnit

```bash
alang leaderboard --target http://127.0.0.1:8802 --label 检索增强 \
                  --target http://127.0.0.1:8806 --label 编造型 \
                  --target http://127.0.0.1:8816 --label 必崩 \
                  --preset qa_cited --questions qs.txt --qps 20 --duration 2 \
                  --junit board.xml
```

一位参赛者一个 `testcase`：

| 情况 | 写法 | 为什么 |
|---|---|---|
| 调用出错（`errors > 0`） | `<error type="BackendError">` | 端点崩了，不是答错 |
| 断言未过（`passed < total`） | `<failure type="AssertionFailure">`，正文写"通过 n/N + 得分/上限/档位" | 答错，是可行动的信息 |
| 全部通过 | 空标签 | 绿 |

分数不参与判定，只进 `properties`（`score.<name>`）、`questions`、`agents`、`preset_tier`。
榜单本来是"打分"，JUnit 只回答一件事：**这一批里有没有跑不通或断言不过的**。

## 二、全流程 → JUnit

`alang pipeline --agent ... --junit pipe.xml`：一个阶段一个 `testcase`，
阶段失败写 `<failure>`，原因取该阶段第一条 `notes` / `suggestions`。

总分门禁（0.6）仍留在**退出码**上；JUnit 只表达"哪个阶段挂了"——阶段名
（大脑 / 工具 / 知识 / 压测 / 自愈）才是能直接派活的信息。

## 三、内部：三个出口共用一份骨架

新增 `report._junit_doc(suite_name, body, kinds, total_s, props, timestamp)` 与
`_prop(name, value)`，`junit_xml` / `junit_leaderboard` / `junit_pipeline` 都走它：
`tests` / `failures` / `errors` / `skipped` / `time` 只算一次，属性转义只写一处。
`junit_xml` 顺带重构为复用同一骨架（行为不变，`verify_0196` 30 项仍全过）。

## 四、测试

- `verify_0198.py` 15/15（三个出口的结构、计数、`error` / `failure` 区分、CLI 落盘）
- 真实后端验证：3 个 ALP 服务（检索增强 / 编造型 / 必崩）跑 `qa_cited`，产出
  `tests=3 failures=1 errors=1`，用例名互不重复，`time` 累加与三例之和一致（0.153 s）
- 质量 94.90（A）/ error 0 / warning 0；wheel 39 模块与源码哈希一致

## 五、已知边界

- `compare` / `press` / `intent` 等出口仍无 JUnit（它们不是"用例制"的，需要先约定用例粒度）。
- 外置评测中心（`core` 包）路径仍只写 `report.md`，统一需先约定 result shape。
- 未 commit / 未打 tag / 未上传 PyPI。

## 六、产物

`alang_dsl-0.19.8-py3-none-any.whl`（263,234 B）、`alang_dsl-0.19.8.tar.gz`（264,754 B）。
