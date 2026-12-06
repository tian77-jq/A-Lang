# v0.19.9 发版说明 —— 命令行出错时说人话

> 主题：**参数写错，就该看起来像参数写错。**
> 只动 CLI 的输入输出路径，判分链路一行没改（24 体动物园 8 套口径重跑，档位完全一致）。

## 一、起因：一次真实踩坑

跑动物园时把 `--questions` 指到一个不存在的文件：

```text
$ alang leaderboard --target ... --questions no_such.txt
Traceback (most recent call last):
  ...
FileNotFoundError: [Errno 2] No such file or directory: 'no_such.txt'
$ echo $?
1
```

两处不对：

1. **给用户看的是一段 Python 堆栈**，看不出是哪个参数错了；
2. **退出码 1**——而 1 在本项目里表示"被测对象没达标"。CI 里"我脚本写错了"和
   "这批智能体不行"撞在同一个码上，等于把误报伪装成结论。

## 二、改成什么

```text
$ alang leaderboard --target ... --questions no_such.txt
读不了题集文件 no_such.txt：[Errno 2] No such file or directory: 'no_such.txt'
$ echo $?
2
```

| 场景 | 现在 |
|---|---|
| `--questions` 路径不存在 / 无权限 | 一行提示 + 退出 2 |
| `--questions` 指向空文件 | `题集文件是空的：<路径>` + 退出 2 |
| `--expect` 不是合法 JSON | `--expect 不是合法 JSON：<解析原因>` + 退出 2 |
| `--junit` 目录不可写（盘符不存在 / 只读） | `JUnit XML 写入失败 <路径>：<原因>` + 退出 2，榜单照常打印 |
| `eval --junit` 写失败 | 提示"评测结果本身有效，只是这份 JUnit 没落盘"，**不改评测退出码** |

最后一条是有意的：`eval` 的 0/1/2/3 已经分别表示达标 / 未达标 / 降级 / 无效，
导出文件没写成功不该被读成"测量降级"。

## 三、内部

- 新增 `__main__._read_questions(path)`：`run` 与 `leaderboard` 共用的读题集入口，
  读不到或读成空表返回 `None`，由调用方统一报错（原来两处各写一遍 `Path.read_text`）。
- 新增 `__main__._write_export(path, text, label)`：`leaderboard` / `eval` / `pipeline`
  三处 JUnit 落盘合并，`mkdir -p` + 写入 + 失败提示收口。
- 清掉 `_cmd_leaderboard` 里因改动失效的 `from pathlib import Path`。

## 四、测试

- `verify_0199.py` 24/24（三种错误路径的 stdout 与退出码、正常落盘、eval 语义保持、
  空文件、`_read_questions` / `_write_export` 单测）
- 旧回归：`verify_0198.py` 15/15、`verify_0197.py` 25/25、`verify_0196.py` 30/30、
  `patch_verify.py` 14/14
- 24 体动物园 × 8 套口径全量重跑：档位、封顶、`quality_claimed` 与 0.19.8 完全一致，
  榜首分差 ≤ 0.3（延迟归一化噪声）
- wheel 39 模块与源码逐一哈希一致；质量 94.90（A）/ error 0 / warning 0

## 五、已知边界

- 只处理"路径/格式"类错误；`--target` 不可达仍是运行时错误（退出 3，测量无效），
  这是对的——那是被测对象的问题，不是参数问题。
- `leaderboard` 的 `2` 与 `diff` 的 `2` 都表示"输入不可用"，但 `diff` 的 `2` 专指
  结果文件读不了；两者文档里已分别写明。
- 未 commit / 未打 tag / 未上传 PyPI。

## 六、产物

`alang_dsl-0.19.9-py3-none-any.whl`（263,835 B）、`alang_dsl-0.19.9.tar.gz`（265,357 B）。
