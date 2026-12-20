# V2EX / Linux.do 求反馈帖

**标题备选：**
- 开源了一个给 Agent 做「全链路六维体检」的 Python 工具，求拍砖
- 94.4 分却不让上线：我为什么给智能体评测加了覆盖率与 P0 门禁

**正文：**

分享一个自己维护的开源项目 A-Lang（MIT，纯 Python 标准库，`alang-dsl`）。之前主要做断言阶梯、Agent Zoo 和够用线选型；最近加了一个新命令 `alang pulse`，想解决一个很具体的问题：**上线前，证据东一块西一块，没人能回答「今天到底能不能发」。**

它把六类证据拼成一张放行单：

- 可观测性：trace 的埋点成熟度、错误率、P95 延迟、循环调用；
- 成本价格：`fit` 的单次成功成本、成本门禁、trace 的成本覆盖；
- 质量效果：通过率、`pass^k`、抖动与失败题；
- 用户满意度：CSAT 的 Wilson 95% 下界、一次解决率、样本量；
- 可复用性：模型/提示词/题集/工具契约/预算/文档/CI 清单；
- 安全性：明文密钥、trace 未脱敏 PII、副作用工具审批、安全评测、工具超时。

几个我认为比较实用的设计：

1. **没测就是没测**：缺证据的维度标「未测」，不记 0 也不记满分；总分只对已测维度归一，同时披露覆盖率，覆盖率不足直接不放行。
2. **P0 一票否决**：错误 trace≥20%、明文密钥、未脱敏手机号/身份证/邮箱、副作用工具没人工确认、安全评测<80%，综合分再高也 `blocked`。
3. **不虚高**：3 条 5 星好评不会得到满意度满分（Wilson 下界）；缺安全评测时安全分封顶 55；级联省钱只做估算提示不计分。
4. **`--gate` 可直接进 CI**：非 `ready` 退出码 1。

跑了一个真实样例：qwen-plus 24 次真实调用 0 错误、P50 772ms，但 P95 8023ms 超过 6000ms 目标；真实 fit 推荐 qwen-plus 单次成功成本 ¥0.000197。报告综合 94.4/100 仍然给 `needs_work`。另外反馈/清单/安全测评是合成样例，报告里明确标了，不是真实用户数据或红队结果——这点我比较在意，不想拿合成数据冒充实测。

一条命令可以离线看合成演示（含故障 trace 的 P0 示例）：

```bash
pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl
python -m alang pulse --demo
```

GitHub：https://github.com/tian77-jq/A-Lang
官网：https://tian77-jq.github.io/A-Lang/
口径文档：https://github.com/tian77-jq/A-Lang/blob/main/docs/PULSE_CN.md

目前还是早期项目，stars 很少，尤其想听做 Agent 上线验收的朋友拍砖：你们会把哪条设为 P0？安全评测的样本量和通过率阈值合理吗？欢迎提 issue 或直接吐槽。