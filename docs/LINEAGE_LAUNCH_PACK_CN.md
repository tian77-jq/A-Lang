# A-Lang Lineage 发布包：一天一篇，发到已发过的平台

> 更新时间：2026-12-20 · 主题：**版本谱系审计 `alang lineage`**（从「够用线选型 / 六维全链路体检」推进到「版本纵向审计」）
> 原则：一天只发一篇主稿；同一素材按平台改写，不原文复制刷屏；所有数字与边界先核实再发；天花板必须标注，不宣称新版更强。

## 0. 稿件清单与建议顺序

| 顺序 | 平台 | 标题 / 形式 | 稿件 | 状态 |
|---|---|---|---|---|
| 1 | CSDN | 《4 个版本都是 100 分，新版却贵了 12.8%：给开源智能体做一次版本谱系审计（附 156 次真实调用）》技术长文 | `docs/platform_drafts/lineage_csdn_article.md` | 待发（今日 CSDN 限额/会员限制，建议明天优先） |
| 2 | 知乎 | 《为什么四个智能体版本都是 100 分，我却不敢说「新版更好」？》问题式长文 | `docs/platform_drafts/lineage_zhihu_article.md` | 待发 |
| 3 | 小红书 | 图文笔记：4 个版本都 100 分，新版却贵了 12.8%？ | `docs/platform_drafts/lineage_xiaohongshu_note.md` | 待发（配图可后续生成） |
| 4 | 微信公众号 | 《四个版本都是满分，新版却贵了 12.8%：一次给智能体做「版本体检」的经历》 | `docs/platform_drafts/lineage_wechat_article.md` | 待排版发表（管理员扫码） |
| 5 | B 站专栏 | 复用知乎稿，去掉结尾提问，加视频 BV1QPULzvEVW 导流 | `docs/platform_drafts/lineage_zhihu_article.md` | 待发 |
| 6 | 掘金 | 复用 CSDN 稿，补一小节「Lineage 实现拆解：Wilson + McNemar + 工具打转」 | `docs/platform_drafts/lineage_csdn_article.md` | 账号需先绑定手机号 |

> 与 Pulse 稿交替发布，不一天发两篇主稿；若某平台受阻（扫码/限额/网络），顺延到下一天，不空缺。
> CSDN 旧草稿 `172792662`（Pulse 六维体检）仍为草稿；若明天优先发 Lineage，Pulse 稿顺延即可。

## 1. 本轮已完成的证据与代码

- 提交：`93c7051 feat: add lineage audit (alang lineage) with real smolagents 4-version experiment`，已推送 `origin/main`。
- 全量 45 个 `tests/smoke_*.py` 通过；新增 `tests/smoke_v46.py` 12 项断言；`smoke_v32` 接口冻结检查通过。
- 新增 `alang lineage`（`alang/lineage.py`）、`docs/LINEAGE_CN.md`、`data/lineage_smolagents_suite.json`、`scripts/_lineage_smolagents_worker.py`、`scripts/run_lineage_smolagents.py`。
- 真实报告：`reports/lineage_smolagents_2026-12-20/`（4 版 attempts、manifest、lineage.md/json、运行日志、README）。
- 临时试跑文件（qwen-flash 试跑、tmp13 等）已清理，未提交。

## 2. 统一口径（所有渠道不得改口）

- **被测**：`huggingface/smolagents` 的 v1.10.0（2025-03-05，commit `ebfaba9c03ee`）、v1.15.0（2025-05-07，`31389a4848b6`）、v1.20.0（2025-07-10，`808e0958701b`）、v1.26.1（2026-12-16，`8c31c0f02d08`）；分别用 `pip install --target` 装到隔离目录。
- **模型与套件**：同一 `qwen-plus`（DashScope OpenAI 兼容端点，温度 0，`max_tokens=1000`，`ToolCallingAgent`，`max_steps=8`）；同一套 13 题（`data/lineage_smolagents_suite.json`），每题重复 3 次。
- **真实调用量**：4 版 × 13 题 × 3 次 = **156 attempts**，全部真实 API 调用；总成本约 **¥0.8086（约 ¥0.81）**，总 token 约 **99.86 万**。
- **通过率**：四版均 39/39 = **100%**（Wilson 95% 区间 91.0–100.0%），全题通过率 100%，抖动题 0；首末净变化 +0.00pp，相邻版本 McNemar p 全为 1.0。
- **天花板**：首版已 100% → `ceiling_effect=true`；**不能宣称 v1.26.1 比 v1.10.0 更强或更差**，只能说本套题对 `qwen-plus` 区分不出质量差异。
- **隐性退化**：v1.26.1 单次成本 0.00567 元 vs v1.10.0 0.00502 元（**+12.8%**）；token 6202 → 6997（+12.8%）；平均工具调用 1.23 → 1.61（+0.38）。v1.20.0 最便宜（0.00489 元，比 v1.10.0 低约 2.5%），所以不是「越新一定越贵」。
- **L09_discount**：旧版三版该题每次只调用 1 次 `get_member_discount("金卡")`；v1.26.1 三次重复分别调用 **6 / 3 / 8 次**，参数全部为 `金卡`；该题平均工具调用 1.00 → 5.67；三次尝试共多花 **14 次**调用；单次 token 20467 / 11272 / 24551，延迟 4.8s / 2.8s / 7.7s。答案仍为 836.4 元（仍通过）。
- **门禁**：`--max-cost-increase-pct 10 --gate` → 退出码 1，趋势 `flat_ceiling_cost_regression`（成本涨幅 12.8% > 10.0%）。
- **边界**：13 道自建工具题为合成场景；只测一个框架、一个模型、每版 39 次；成本按 qwen-plus 标准价（输入 0.8 元/百万 token、输出 2.0 元/百万 token）估算，不含缓存/折扣；跨版本 token 统计字段不同（旧版 `last_input_token_count/last_output_token_count`，新版 `token_usage`），存在口径差异可能；上游流式/远程执行/回调/模型适配等改进不在射程内；本次工具每次成功返回，不存在失败重试，所以相同调用不是容错。
- **统一链接**：官网 https://tian77-jq.github.io/A-Lang/ ；GitHub https://github.com/tian77-jq/A-Lang ；Lineage 文档 https://github.com/tian77-jq/A-Lang/blob/main/docs/LINEAGE_CN.md ；真实报告 https://github.com/tian77-jq/A-Lang/tree/main/reports/lineage_smolagents_2026-12-20 ；预印本 https://tian77-jq.github.io/A-Lang/paper/ 。

## 3. 平台差异化要点

- **CSDN**：技术长文，保留完整表格、实验设计、命令、边界，标题带「156 次真实调用」。
- **知乎**：反直觉问题开头（4 版都 100 分为什么不敢说新版更好），重讲天花板与 reward，少放命令。
- **小红书**：短句 + 数字 + 一句「工具打转：质量没掉，账单买单」；正文放报告链接，标签带 #智能体评测 #强化学习。
- **公众号**：故事线 + 口语解释「天花板效应 / 工具打转 / reward」，面向非技术管理者；末尾保留边界。
- **B站专栏/掘金**：偏技术实现，强调 Wilson 区间、McNemar、工具打转检测和 CI 门禁。

## 4. 发布后 24 小时复盘表

| 平台 | 链接 | 阅读 | GitHub star 增量 | 评论/issue | 下一步 |
|---|---|---:|---:|---|---|
| CSDN | 待填 | | | | |
| 知乎 | 待填 | | | | |
| 小红书 | 待填 | | | | |
| 公众号 | 待填 | | | | |
| B站专栏 | 待填 | | | | |
| 掘金 | 待填 | | | | |

> 复盘只看三件事：有没有人跑通 `alang lineage`、有没有人指出口径/边界问题、有没有人提供新的开源 Agent 版本或更难题集建议。阅读量只作参考，不改口径。
