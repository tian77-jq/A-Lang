# A-Lang 多渠道分发包

> 更新时间：2026-12-20 · 版本：v0.19.10（GitHub Release wheel）· 官网：<https://tian77-jq.github.io/A-Lang/>

这份文档用于把 A-Lang 的文章、视频和开源项目的声量铺到开发者社区。所有文案都遵循同一原则：**先讲一个真问题，再给可复现的证据，最后才放链接**；不夸大、不刷屏，诚实说明边界。

## 0. 统一入口（所有平台只导流到这里）

| 用途 | 链接 |
|---|---|
| 产品官网（新） | https://tian77-jq.github.io/A-Lang/ |
| GitHub 仓库 | https://github.com/tian77-jq/A-Lang |
| B 站 3 分钟视频 | https://www.bilibili.com/video/BV1QPULzvEVW |
| Bench 独立评测页 | https://tian77-jq.github.io/A-Lang/bench/ |
| 5 分钟上手 | https://github.com/tian77-jq/A-Lang/blob/main/docs/QUICKSTART_CN.md |
| 预印本 / 技术报告（PDF） | https://tian77-jq.github.io/A-Lang/paper/ |
| 技术报告（Markdown） | https://github.com/tian77-jq/A-Lang/blob/main/docs/TECH_REPORT_A_LANG.md |
| PyPI | https://pypi.org/project/alang-dsl/ |
| Release wheel（0.19.10） | https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl |

统一安装命令（避免读者装到旧版本）：

```bash
pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl
python -m alang observe --demo
python -m alang pipeline --agent mock --require-level L4
```

## 1. 当前进度

- [x] B 站 3 分 34 秒视频发布：`《智能体评测的下一层：从「打分器」到「修改器」｜A-Lang 0.19.10 开源》`，BV1QPULzvEVW，已配 53 条中文字幕与置顶评论。
- [x] 产品官网上线：极简深色渐变 + 中英双语 + L0–L5 断言阶梯 + Agent Zoo / citation_supports 证据 + 视频入口 + Quickstart。
- [x] GitHub README 首屏改版：视频封面、三条核心差异、官网 / 视频 / Bench 入口、PyPI 版本状态说明。
- [x] GitHub 仓库描述、9 个 topics、Discussions 已启用。
- [x] 旧版 Bench 页面迁到 `/bench/`，官网首页与 Bench 分工明确。
- [x] 微信公众号首发文章已发布：`《智能体评测的下一层：从一个「打分器」到一套「修改器」》`（2026-12-19 13:51）。
- [ ] B 站动态 / 专栏二次曝光：B 站动态提示账号等级不足，暂无法发送；视频已正常发布。
- [~] 微信公众号第二篇文章：`《别再给智能体只打一个分数：用 30 个「坏 Agent」测出评测盲区》` 已排版、配好封面并保存草稿，已进入发表流程，当前停在管理员微信扫码验证（内容见 `docs/WECHAT_ARTICLE_2_wechat.html`）。
- [x] 知乎文章已发布：`《为什么很多 Agent 评测的 100 分，其实没有意义？》`，2026-12-19，https://zhuanlan.zhihu.com/p/2117758109557040581
- [x] 小红书图文笔记已发布：`《智能体评测的 100 分，可能是假的？》`，6 张 3:4 配图已上传，2026-12-19，https://www.xiaohongshu.com/explore/6b269f06000000000f02aa5b?xsec_token=YBs6hQX1xlyua6SCpdMNlL-n20XaHB93CqKEsWcekaVZU=&xsec_source=pc_creatormng
- [x] 量子位投稿邮件已发送：收件人 `ai@qbitai.com`，本机 QQ 邮箱确认“邮件已发送”；正文末尾联系方式填写为发件 QQ 邮箱。
- [~] 掘金：账号已登录，但提示“需要绑定手机号后才可在社区内发布内容”；已停在绑定手机弹窗，待绑定手机后发布 `docs/platform_drafts/juejin_article.md`。
- [x] CSDN 文章已通过审核并公开：`《我用 30 个「坏 Agent」反向测试评测框架：为什么智能体评测的 100 分可能是假的》`，账号 `Prompt597 / 2603_97736084`，2026-12-20 08:36 提交，文章 ID `172778500`，https://blog.csdn.net/2603_97736084/article/details/172778500 （公开页 HTTP 200 已核验）
- [x] 论文预印本（自存档，非同行评审）已上线：`《智能体评测的下一层：从一个「打分器」到一套「修改器」》`，A-Lang-TR-2026-01，9 页 PDF + 可索引 HTML 页面，附 `CITATION.cff` / `citation.bib` / `.zenodo.json` 与 arXiv 提交元数据；入口 https://tian77-jq.github.io/A-Lang/paper/ ，GitHub Release 附件 https://github.com/tian77-jq/A-Lang/releases/tag/preprint-A-Lang-TR-2026-01 （尚未获得 arXiv/DOI 编号，不宣称已被收录）
- [x] 站点收录通知：已向 IndexNow 提交官网、预印本页面、PDF 与 Bench 页（HTTP 202 已接收），并发布 `robots.txt` 与 `sitemap.xml`；Google Scholar 等学术索引需后续抓取，当前不宣称已收录
- [ ] V2EX / Linux.do：当前系统直连（FlClash 已关闭）访问超时，待网络可达时再发。
- [ ] PyPI 0.19.10 发布：GitHub Actions `pypa/gh-action-pypi-publish` 报 `invalid-publisher`，需在 PyPI 项目 Settings → Publishing 添加 Trusted Publisher（owner `tian77-jq`、repo `A-Lang`、workflow `publish.yml`、environment `pypi`），或使用 PyPI API token 上传。

## 2. 短文案（可直接复制）

### 2.1 一句话电梯稿

> A-Lang 是一个零依赖的 Python 内嵌 DSL，把智能体评测从「只打分」推进到「给修改方案」：先审计你的断言够不够硬（L0–L5），再用 trace 体检、知识库调参和架构评审输出 P0/P1/P2 建议。MIT 开源，离线可跑。

### 2.2 B 站动态 / 朋友圈 / 小红书（约 150 字）

> 做 Agent 评测，最怕的不是分数低，是「分数高但其实没测出来」。
> 我们做了 A-Lang：先用 L0–L5 断言阶梯检查判分器本身能看见什么，再用 Agent Zoo 反向测试判据，最后把结果变成 P0/P1/P2 修改建议。
> 3 分钟视频：https://www.bilibili.com/video/BV1QPULzvEVW
> 官网（中英双语）：https://tian77-jq.github.io/A-Lang/
> GitHub：https://github.com/tian77-jq/A-Lang
> #AI开源先锋计划 #智能体评测 #开源

### 2.3 V2EX「分享创造」

标题：`[开源] A-Lang：把智能体评测从「打分器」变成「修改器」，零依赖 Python DSL`

正文：

> 大家好，我做了一个开源项目 A-Lang（`alang-dsl`，MIT，纯标准库）。
>
> 起因很简单：我们自己的 Agent 换一版 prompt、换一个模型，分数涨了 3 个点，但没人知道是真变好，还是判分器太弱。后来发现，同一个编造引用的 Agent 在只判 `decision` 的口径下还能拿 100.00。
>
> 所以 A-Lang 做了几件不太一样的事：
> 1. **L0–L5 断言阶梯**：先告诉你这套断言能看见什么、看不见什么；`alang verify` 约 5 秒离线审计，`pipeline --require-level L4` 可直接做 CI 门禁。
> 2. **判据先要被判**：Agent Zoo 用 30 个有已知缺陷的智能体 × 10 套判据强度反向测试判分器；新加的 `citation_supports` 让「引用张冠李戴」从 100% 掉到 0%，诚实样本保持 100%。
> 3. **四把手术刀**：`observe` 看慢 / 错 / 钱，`tune` 扫切片与向量维度，`review` 评架构与产品就绪度，`verify` 守证据等级。
>
> 官网（中英双语，含视频）：https://tian77-jq.github.io/A-Lang/
> GitHub：https://github.com/tian77-jq/A-Lang
> 3 分钟视频：https://www.bilibili.com/video/BV1QPULzvEVW
>
> 安装（当前 0.19.10 在 GitHub Release；PyPI 最新为 0.19.9）：
> `pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.19.10/alang_dsl-0.19.10-py3-none-any.whl`
>
> 欢迎拍砖，尤其想听做 Agent 评测的朋友说说：你们现在最常用哪一级断言？

### 2.4 Linux.do（开发调优 / 开源推广）

标题：`分享一个零依赖的智能体评测 DSL：先审计断言，再给修改建议`

正文：

> 把自己在用的开源项目发出来，求真实反馈。A-Lang 是一个纯 Python 标准库实现的智能体内嵌 DSL，解决的是「Agent 评测分数不可比」的问题：
>
> - 断言阶梯 L0–L5：L1 的 100 分只说明程序没崩，不说明答对了；`alang verify` 会打印这套断言的审计表。
> - `citation_supports`：不只查引用 ID 存不存在，还查被引文档是否支持正文；Agent Zoo 里假引用/张冠李戴的 Agent 通过率从 100% 掉到 0–33%。
> - `observe / tune / review / verify` 四件套：trace 体检、切片与向量维度调参、架构评审、证据门禁，全部离线可跑、输出 Markdown + JSON。
>
> 官网：https://tian77-jq.github.io/A-Lang/
> GitHub：https://github.com/tian77-jq/A-Lang
> 视频：https://www.bilibili.com/video/BV1QPULzvEVW
>
> 目前 0.19.10 通过 GitHub Release wheel 安装，PyPI 仍为 0.19.9（正在修 trusted publisher 流水线）。欢迎提 issue 或直接在这里吐槽。

### 2.5 微信公众号 / 知乎文章改写提示

标题三选一：
- 《智能体评测的下一层：从一个「打分器」到一套「修改器」》
- 《别再给智能体只打一个分数：先问断言够不够硬》
- 《一个只会编答案的 Agent，为什么能在评测里拿 100 分？》

结构（1500–2200 字）：

1. **开场真实痛点**：改 prompt / 换模型后分数涨了，但不知道是不是判分器太弱；用一个编造引用的 Agent 在 L1 拿 100.00 做钩子。
2. **断言阶梯 L0–L5**：解释每一级「能看见什么、看不见什么」，放官网链接。
3. **判据先自证**：Agent Zoo 30 体 × 10 套 + `citation_supports` 实测表：诚实 100→100、张冠李戴 100→0、关键词堆砌 100→17、复读加引用 100→33、过期数字 100→8。
4. **四把手术刀**：`observe / tune / review / verify`，贴 5 行 Quickstart 与输出说明。
5. **诚实边界**：`citation_supports` 不判时效、不判答非所问、需要显式 corpus；0.19.10 在 GitHub Release、PyPI 0.19.9。
6. **结尾**：官网 / GitHub / B 站视频 / 欢迎 issue；如果只能记一句——「先确定结论需要哪一级，再看断言够不够那一级」。

### 2.6 掘金 / CSDN（技术文章标题与标签）

标题备选：
- `我用 30 个"坏 Agent"反向测试智能体评测框架：为什么你的 100 分可能是假的`
- `给智能体评测加一层「断言阶梯」：从打分器到修改器的工程实践`
- `零依赖 Python DSL 怎么做 Agent 评测？A-Lang 0.19.10 架构拆解`

标签：`人工智能`、`开源`、`Python`、`LLM`、`Agent`、`测试`、`评测框架`

文章正文可直接用 `docs/TECH_REPORT_A_LANG.md` 的前四节改写，末尾统一导流到官网 + GitHub + 视频；掘金标题偏「问题 + 实测数字」，CSDN 标题偏「教程 + 完整命令」。

### 2.7 小红书（图文 / 视频二剪）

封面大字：**「智能体评测的 100 分，可能是假的」**
正文 5 行：
- 一句痛点：只判有没有返回，编答案也能满分
- 一句解法：先审计断言等级 L0–L5
- 一个证据：假引用 Agent 从 100% → 0%
- 一条命令：`alang observe --demo`
- 一句行动：官网 / GitHub 自取（评论置顶）
标签：`#AI智能体 #大模型评测 #开源项目 #Python #程序员 #AI工具`

### 2.8 平台成稿文件（已落盘）

| 平台 | 成稿文件 | 说明 |
|---|---|---|
| 掘金 | `docs/platform_drafts/juejin_article.md` | 技术实践长文：30 个坏 Agent、L0–L5 断言阶梯、四件套命令与边界 |
| 知乎 | `docs/platform_drafts/zhihu_article.md` | 问题导向长文：为什么很多 Agent 评测的 100 分没有意义 |
| 小红书 | `docs/platform_drafts/xiaohongshu_note.md` | 笔记正文、标题、标签、6 页配图脚本 |
| 小红书配图 | `docs/platform_drafts/xiaohongshu/01_cover.png` … `06_cta.png` | 1080×1440，3:4，由 `docs/platform_drafts/make_xiaohongshu_cards.py` 生成 |
| 量子位 | `docs/platform_drafts/qbitai_pitch.md` | 投稿邮件草稿，收件人 `ai@qbitai.com` |

> 登录检查（2026-12-20 更新）：CSDN 账号 `Prompt597 / 2603_97736084` 的文章已通过审核并公开（文章 ID `172778500`，公开页 HTTP 200 已核验）。掘金账号已登录但需先绑定手机号才能发布；V2EX / Linux.do 当前直连超时。

## 3. 发布节奏建议

1. **第 1 天**：B 站视频 + 动态；公众号重推；官网作为所有链接落地页。
2. **第 1–2 天**：知乎文章 / 回答、掘金、CSDN（三个平台首段各自改写，避免完全重复）。
3. **第 2–3 天**：V2EX、Linux.do（以「求反馈」口吻，别只甩链接）。
4. **第 3–5 天**：小红书二剪；Obsidian / 即刻 / 少数派投稿（如账号可用）。
5. 每次发布后 24 小时记录：阅读 / 播放 / GitHub star / issue / PyPI 安装量，用数据决定是否追加英文渠道（Reddit r/LocalLLaMA、Hacker News Show HN）。

## 4. 诚实边界（所有渠道统一口径）

- 当前公开版本：**v0.19.10**；安装入口：GitHub Release wheel。
- PyPI 上的 `alang-dsl` 最新为 **0.19.9**，0.19.10 因 Trusted Publisher 配置错误暂未上传。
- `citation_supports` 不判时效、不判答非所问，需要评测方显式提供语料。
- GitHub 上项目还在早期：stars / forks 很少，欢迎真实使用与 issue，不宣传「行业标准」「第一名」这类不可证结论。

## 5. 学术预印本与 DOI（2026-12-20 更新）

- 预印本 **A-Lang-TR-2026-01（Rev. 2）** 已发布到 Zenodo 并获得可引用 DOI：**[10.5281/zenodo.25436066](https://doi.org/10.5281/zenodo.25436066)**（记录页：<https://zenodo.org/records/25436066>）。
- 作者 ORCID：**[0009-0000-0142-8672](https://orcid.org/0009-0000-0142-8672)**（已验证邮箱；公开记录已收录教育经历与本次预印本作品）。
- Zenodo 附件：`A-Lang-TR-2026-01-Rev2.pdf`（12 页）、`A-Lang-TR-2026-01-Rev2.md`、`A-Lang-TR-2026-01-Rev2.bib`；状态为 **Preprint / Open / 未经同行评审**，未声称被 arXiv 或任何会议/期刊录用。
- Rev. 2 增补第 7 节「从单体能力到组织级智能」：把 ORGWorld、Cooperation Bench、TeamBench 与 Multi-Agent Teams Hold Experts Back 的证据转成组织级检查，并已进入 `alang/architect.py` 的 `_organization_items` 与 `alang/lessons.py` 的四条新案例。
- 预印本主页：<https://tian77-jq.github.io/A-Lang/paper/>；PDF：<https://tian77-jq.github.io/A-Lang/paper/paper.pdf>；引用文件：<https://github.com/tian77-jq/A-Lang/blob/main/docs/paper/citation.bib>。
- 正式 arXiv 提交仍需在 arxiv.org 账号内完成 endorsement/分类与上传；Zenodo DOI 是当前可直接引用的正式存档标识，不等同于顶会/期刊收录。

## 6. 2026-12-20 Pulse 发布包（一天一篇，按 12-20 ~ 12-26 排期）

- 排期与统一口径：[`docs/PULSE_LAUNCH_PACK_CN.md`](PULSE_LAUNCH_PACK_CN.md)
- 平台成稿：
  - CSDN：`docs/platform_drafts/pulse_csdn_article.md`（已填入 CSDN 编辑器并保存草稿；发布需绑定微信扫码确认）
  - 知乎：`docs/platform_drafts/pulse_zhihu_article.md`
  - 小红书：`docs/platform_drafts/pulse_xiaohongshu_note.md` + `docs/platform_drafts/xiaohongshu_pulse/01_cover.png` … `07_cta.png`
  - 公众号：`docs/platform_drafts/pulse_wechat_article.md`
  - 社区（V2EX / Linux.do）：`docs/platform_drafts/pulse_community_post.md`
  - B站专栏 / 掘金：可按排期复用知乎/CSDN 成稿并做平台化改写
- 代码与报告：`alang pulse` 已推送 `main`（commit `4e09a61`）；真实样例报告 `reports/pulse_real_2026-12-20/`（trace/fit/cascade 真实，反馈/清单/安全测评为合成并标注）。