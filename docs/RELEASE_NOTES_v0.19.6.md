# v0.19.6 发版说明 —— 区间、指纹、CI 门禁（含一条 P0 修复）

> 主题：**"5/5 全过"到底有多硬？两次运行到底能不能比？CI 到底能不能接？**
> 顺带撞出一个真 P0：全部用例失败时退出码仍是 0。

## 一、通过率带区间（Wilson 95%）

`metrics.pass_rate_ci`：

```json
{"level": 0.95, "method": "wilson", "low": 0.566, "high": 1.0, "stderr": 0.196, "n": 5, "passed": 5}
```

- 5/5 的区间是 0.566–1.0，50/50 是 0.929–1.0——**小样本不再看起来和满样本一样硬**；
- 报告层（md / html）同时展示点估计与区间；
- 不改变任何判定，只增加信息。

## 二、运行指纹

`RunMeta` 新增四个字段：`suite_fingerprint`（套件内容的 sha256 前缀）、`python`、
`platform`、`alang_version`。

用途：0.19.7 的 `diff` 靠它判断"两次结果是否可比"——改了题、换了 Python、换了机器，
分数差异就不再是"模型变了"，而是"尺子变了"。这一步必须在打分之前，不能事后解释。

## 三、JUnit XML

- `report.junit_xml(result)`：一个用例一个 `testcase`，失败写 `<failure>` 并附
  "断言名 + 期望 + 实际"；断言之外的错误写 `<error>`。
- `run_suite` 落盘时自动写 `junit.xml`。
- CLI：`alang eval --suite ... --agent ... --junit PATH`（固定路径，供流水线写死）。

## 四、P0 修复：没有门槛时，"全失败"也返回 0

实测（修复前）：

```text
$ alang eval --suite demo_fail --agent mock      # 5 个用例全部失败，未设 thresholds
通过率 0.0%   …
达标（未设置门槛）
$ echo $?
0
```

`meets_thresholds()` 的旧逻辑是"没有门槛 = 没有约束 = 达标"。这在 CI 里等于
**把一次全红的运行判成绿灯**。

新规则：**无门槛时，只要有用例失败即未达标**（退出码 1）。要"只看不判"，就别传
`thresholds` 之外的判据——本版没有提供 soft 开关，探索期请读 `result.json` 而不是看退出码。

## 五、测试

- `verify_0196.py` 30/30（区间计算、指纹稳定性、JUnit 结构、门禁三种场景）
- `_exit0196.py`：三种门禁场景的退出码实测（0 / 1 / 3）
- 质量 94.90（A）/ error 0 / warning 0；wheel 39 模块与源码哈希一致

## 六、已知边界

- 区间是二项分布的近似，`n < 5` 时下界会明显偏低（这是 Wilson 的性质，不是 bug）。
- 指纹只覆盖套件内容，不覆盖"断言解释器的版本行为"——跨大版本比较仍应看 `alang_version`。
- 未 commit / 未打 tag / 未上传 PyPI。

## 七、产物

`alang_dsl-0.19.6-py3-none-any.whl`（257,267 B）、`alang_dsl-0.19.6.tar.gz`（259,390 B）。
