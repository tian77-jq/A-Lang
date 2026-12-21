# GitHub 版本雷达（Radar）：先选靶，再跑 Lineage

> 一句话：`alang radar` 从 GitHub 公开 release 里挑出**有多个可比版本、值得做纵向重跑**的项目，生成一周选题排期；它只负责「选靶」，不负责说谁更强。

## 为什么要有 Radar

`alang lineage` 能回答「同一套题、同一模型，v2.4 → v2.83 有没有真的变好」。但真正卡住人的是第一步：

- 只看 star，会把工具库、教程仓库当成智能体框架；
- 只看 release 数量，会把刷补丁号的仓库当成高活跃项目；
- 只看最新版，没有可比的旧版，跑不了谱系；
- 手动翻 10 个仓库的 release notes，一周选题要耗掉半天。

Radar 把这一步变成一条可复现的流水线：**公开事实 → 版本三点组 → 可解释打分 → 一周选题卡**。

## 用法

```bash
# 用选题目录（推荐：带选题钩子、实验设计、边界）
alang radar --catalog data/radar_weekly_2026-12-21.json \
  --cache-dir reports/github_radar_2026-12-21/raw \
  --week-start 2026-12-21 \
  --md reports/github_radar_2026-12-21/radar.md \
  --json reports/github_radar_2026-12-21/radar.json --gate

# 临时给几个仓库，自动挑三点版本并排期
alang radar --repos pydantic/pydantic-ai,google/adk-python,deepset-ai/haystack \
  --week-start 2026-12-21 --gate

# 强制刷新 GitHub 快照（默认有缓存就复用）
alang radar --catalog data/radar_weekly_2026-12-21.json --fetch
```

退出码：0 = 排期过门禁；1 = `--gate` 下排期不足或低于 `--min-readiness`；2 = 目录/缓存/写入出错。

## 它怎么选版本

1. **只认正式 release**：过滤 draft、prerelease 与解析不出 semver 的 tag。
2. **按大版本系列分组**：默认选「最新发布所在的大版本系列」；并行维护 v1/v2 的项目，可在目录里写 `"series": 2` 锁定，或 `"series": "all"` 跨大版本。
3. **早/中/晚三点组**：按发布日期等距取最近的三个版本（`--max-versions` 可调到 4），不按版本号跳号，避免取样偏向某一端。
4. **可解释打分**（0–100，只叫「可做谱系审计指数」，不是质量分）：

| 维度 | 权重 | 含义 |
|---|---:|---|
| star 体量 | 28% | `log10(stars)` 归一，100k≈满分；只代表被看见的程度 |
| 版本深度 | 20% | 同系列正式 release 数 / 40，封顶 1 |
| 最近活跃 | 22% | 最新正式版距今天 ≤45 天满分，之后线性衰减 |
| 时间跨度 | 12% | 首末版本相隔天数 / 365，封顶 1 |
| 更新说明完整度 | 18% | 选中的三点版本里，有多少条 release notes 不是空壳 |

5. **门禁**：每个上排期的项目至少 3 个正式版本、跨度 ≥14 天、更新说明完整度 ≥50%、可测性分 ≥ `--min-readiness`（默认 60）。

## 输出长什么样

`alang radar` 输出 Markdown + JSON。Markdown 的第一屏是：

- **一句话结论**：本周几个靶子过门禁、平均可测性分；
- **一周排期表**：日期 / 项目 / star / 可比版本数 / 三点版本组 / 可测性 / 选题钩子；
- **每日选题卡**：为什么是它、版本范围、建议评测、必须保留的边界；
- **备选池**：主排期没用上但可做下周一/加更的项目；
- **边界**：明确写「选上 ≠ 已评测」「release notes 是上游自述」。

JSON 里保存完整候选、每项五维分数、版本列表、错误与门禁结果，方便下游脚本生成文章草稿。

## 2026-12-21 首次真实运行

- 候选 10 个，10 个加载成功，10 个过可测性门禁；主排期 7 天，备选 3 个；平均可做谱系审计指数 88.0。
- 报告：`reports/github_radar_2026-12-21/radar.md`、`radar.json`；原始 GitHub 快照在同目录 `raw/`。
- 一周写作计划：`docs/WEEKLY_PLAN_2026-12-21_CN.md`。

## 边界（必须保留）

- GitHub 快照是公开事实，不是效果证据；release notes 是上游自述，可能夸大。
- 「可做谱系审计指数」不是项目质量排名，只回答「值不值得拿来做版本纵向重跑」。
- 跨大版本可能改 API/依赖，适配器迁移成本要单独记账；跑不起来不等于质量差。
- 真正结论必须等 `alang lineage` 在同一套题、同一模型、同一断言尺子上跑完。
- Radar 不抓取私有仓库、不绕过 GitHub 限流；匿名 API 每小时额度有限，批量使用请设置 `GITHUB_TOKEN`。

## 测试

`python tests/smoke_v47.py`：17 项断言，覆盖 semver 解析/预发布过滤、并行大版本选择、三点版本取样、7 天排期与门禁、缺失快照诚实报错、Markdown 人话与边界。