# A-Lang Pulse 发布包：一天一篇，发到已发过的平台

> 更新时间：2026-12-20 · 主题：**全链路六维体检 `alang pulse`**（从「够用线选型」推进到「上线放行单」）
> 原则：一天只发一篇主稿；同一素材按平台改写，不复制粘贴刷屏；所有数字与边界先核实再发，合成数据必须标注「合成」。

## 0. 7 天发布日历（2026-12-20 周日起）

| 日期 | 平台 | 主稿 / 动作 | 素材 | 状态 |
|---|---|---|---|---|
| 12-20 周日 | CSDN | 《智能体评测别只看跑分：给 Agent 做一次全链路六维体检》技术长文 | `docs/platform_drafts/pulse_csdn_article.md` | 已填入编辑器并保存草稿；发布需绑定微信扫码确认 |
| 12-21 周一 | 知乎 | 问题式长文：为什么 94.4 分的 Agent 仍不放行？ | `docs/platform_drafts/pulse_zhihu_article.md` | 待发布 |
| 12-22 周二 | 小红书 | 7 页图文：平均分 94，为什么我不敢上线？ | `docs/platform_drafts/pulse_xiaohongshu_note.md` + `docs/platform_drafts/xiaohongshu_pulse/` 配图 | 待生成配图并发布 |
| 12-23 周三 | 微信公众号 | 深度稿：给 Agent 的一张六维放行单 | `docs/platform_drafts/pulse_wechat_article.md` | 待排版保存草稿，需管理员扫码发表 |
| 12-24 周四 | B 站专栏 / 评论区 | 视频配套专栏：94.4 分为何 `needs_work`？ | 可复用 `pulse_zhihu_article.md`（去掉知乎导语） | 动态受账号等级限制，发专栏/置顶评论 |
| 12-25 周五 | 掘金 | 技术拆解：零依赖 Python 怎么写六维体检 + 抓出埋点假健康 | 可复用 `pulse_csdn_article.md` 并补「实现拆解」小节 | 账号需先绑定手机号 |
| 12-26 周六 | V2EX / Linux.do | 求反馈帖：开源六维 Agent 放行单，欢迎拍砖 | `docs/platform_drafts/pulse_community_post.md` | 需网络可达 |

> 备用：若某天目标平台受阻（扫码/绑定/网络），按「知乎 → 小红书 → 公众号 → B站专栏 → 掘金 → CSDN 第二篇（尾延迟修复复盘）」顺延，不空缺、不把同一篇原文同时贴满所有平台。量子位投稿邮箱已发过首篇，可在 12-24 后发一封简短更新邮件（含新报告链接），不重复群发。

## 1. 今日已完成的证据与代码

- 提交：`4e09a61 feat: add end-to-end pulse audit (alang pulse) with real trace fix and six-dimension gate`，已推送 `origin/main`。
- 全量 44 个 `tests/smoke_*.py` 通过；`smoke_v32` 接口冻结检查通过。
- 新增 `alang pulse`、`docs/PULSE_CN.md`、`tests/smoke_v45.py`、`examples/agent_manifest.json`、`examples/feedback_sample.json`、`scripts/run_pulse_demo_trace.py`。
- 修复 `Agent.ask` 埋点：span 写入 tokens/cost/model；被捕获为 `Answer(ERROR)` 的异常标 `ERROR`，避免 trace「假健康」。
- 真实报告：`reports/pulse_real_2026-12-20/`（trace/fit/cascade 真实；feedback/manifest/safety 为合成样例并标注）。
- 踩坑库新增 4 条，共 23 条：尾延迟被均值掩盖、埋点吞错误/成本缺失、未测当满分、密钥/PII 落日志。

## 2. 统一口径（所有渠道不得改口）

- **真实**：qwen-plus 12 题 × 2 次 = 24 次真实调用，0 错误，总花费 ¥0.004738；P50 772ms、P95 8023ms、P99 8074ms；真实 6 配置 × 12 题 × 3 次 = 216 次 fit（约 ¥0.96），`qwen-plus` 单次成功成本 ¥0.000197，旗舰 `qwen3.8-max` ¥0.006323，省 96.9%。
- **合成样例**：24 条反馈、智能体清单、安全测评（0.96 / 50 条）。不能写成「真实用户满意度」或「已通过红队」。
- **估算**：级联 `qwen-flash → qwen-plus` 的单次成功成本 ¥0.000121、再省 38.5% 依赖「理想校验器」假设，只作机会提示，不计分；不得写成上线实测。
- **示例结论**：六维综合 94.4/100、覆盖率 100%、P0=0、P1=1（P95 8023ms > 6000ms），状态 `needs_work`，`--gate` 退出码 1。这是一张「诚实拦住自己」的放行单，不是失败。
- **边界**：Pulse 是证据门禁，不是安全认证；PII 扫描是正则启发式会漏检；安全评测是传入材料/清单自报，Pulse 不复跑红队；缺安全评测时安全分封顶 55；当前安装走 GitHub Release wheel，PyPI 最新仍为 0.19.9。
- **统一链接**：官网 https://tian77-jq.github.io/A-Lang/ ；GitHub https://github.com/tian77-jq/A-Lang ；Pulse 口径 https://github.com/tian77-jq/A-Lang/blob/main/docs/PULSE_CN.md ；真实报告 https://github.com/tian77-jq/A-Lang/tree/main/reports/pulse_real_2026-12-20 ；预印本 https://tian77-jq.github.io/A-Lang/paper/ 。

## 3. 平台差异化要点

- **CSDN**：教程 + 完整命令 + 表格，标题带「运行实测/开源实现」。
- **知乎**：先抛反直觉结论（94.4 分不放行），讲清「没测不猜分」与「平均分掩盖尾部风险」，少放代码。
- **小红书**：7 页卡片，每页一句话；正文短、评论区置顶链接；不写长代码。
- **公众号**：故事线完整、术语口语解释、适合转发给非技术管理者；末尾放「边界」。
- **B站专栏**：配合已有视频 BV1QPULzvEVW，强调「评测的下一层是全链路放行单」。
- **掘金**：实现细节与坑：CKEditor? 不，是 trace 埋点两处 bug、Wilson 区间、权重归一与 P0 规则。
- **V2EX/Linux.do**：求真实反馈，先给可复现命令 `python -m alang pulse --demo`，不甩大段宣传。

## 4. 发布后 24 小时复盘表

| 平台 | 链接 | 阅读/播放 | GitHub star 增量 | issue/评论 | 下一步 |
|---|---|---:|---:|---|---|
| CSDN | 待填 | | | | |
| 知乎 | 待填 | | | | |
| 小红书 | 待填 | | | | |
| 公众号 | 待填 | | | | |
| B站专栏 | 待填 | | | | |
| 掘金 | 待填 | | | | |
| V2EX/Linux.do | 待填 | | | | |

> 复盘只看三件事：有没有真实用户跑通 `alang pulse --demo`、有没有人指出口径/安全漏洞、有没有人给出真实反馈/安全测评数据。阅读量只作参考，不用来改口径。