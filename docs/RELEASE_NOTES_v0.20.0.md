# alang-dsl 0.20.0 — 从「打分」到「选型、级联、长程体检与版本谱系」

发布时间：2026-12-27 · GitHub Release：`v0.20.0`（附 `alang_dsl-0.20.0-py3-none-any.whl` 与 sdist） · 接口自 0.19.9 冻结，本版只做增量，不删既有导出。

> 安装：`pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.20.0/alang_dsl-0.20.0-py3-none-any.whl`

0.19.10 把评测的交付物从分数变成了可执行的 P0/P1/P2 建议；0.20.0 再往前推一层：
不只问「这个智能体多少分」，还问「该选哪套配置、要不要排一支接力队、长程跑得稳不稳、
升了版本有没有悄悄退化、判官自己靠不靠得住」。同时把套件断言与回归对比补硬。

## 新增能力

### 1. 够用线选型 `alang fit` 与级联 `alang cascade`
- `fit`：把「模型 + 提示词 + 工具 + 技能包」当完整配置实测；先过通过率 / `pass^k` / 错误率 / P95 / 成功成本 / 月成本 / 断言档位七类硬门槛，再选**单次成功成本**最低者；带 Wilson 95% 区间、失败题定位与 `--config` 多厂商批量配置（密钥只认环境变量名）。
- `cascade`：读 fit 的逐题逐次证据，枚举 1–3 段「便宜先答 → 校验失败再升级」接力链，在门禁下找更低成功成本方案，并明示「理想校验器 / 题目内独立」假设。
- 真实证据：6 模型 × 12 题 × 3 次 = 216 次调用；单模型推荐 `qwen-plus`（¥0.000197/次成功），级联估算再省 38.5%。

### 2. 全链路体检 `alang pulse`
- 六维放行单：可观测性 20 / 成本价格 15 / 质量效果 20 / 用户满意度 15 / 可复用性 10 / 安全性 20；没测的维度标「未测」不猜分，P0 硬伤一票否决，`--gate` 直接接 CI。
- 顺带修了 `Agent.ask` 的埋点：token / 成本 / 模型写入 span，被捕获的后端异常在 trace 中标 `ERROR`（旧实现会「假健康」）。

### 3. 版本谱系审计 `alang lineage` 与选题雷达 `alang radar`
- `lineage`：同一套题、同一把断言尺子纵向重跑多个历史版本；Wilson 区间、相邻版本配对 McNemar、题级回退门禁、成本涨幅门禁、天花板效应标注、工具打转等隐性退化；新增 `suite_health` 套件区分度体检。
- `radar`：从 GitHub 公开 release 里挑早/中/晚三点版本，用五项公开事实打「可做谱系审计指数」，生成一周选题卡。

### 4. 长程可靠性 `alang horizon` 与状态上报协议 `a2p/1`
- `horizon`：中断后恢复率、跨轮状态保持率、平均恢复尝试、卡死率与 0–100 综合分；缺证据返回 `None` 判 `insufficient_evidence`。
- `a2p`：`a2p/1` 长程状态报告规范 + schema + 校验 + 示例；`alang horizon --input` 自动识别 A2P 输入。ALP（问答面）/ A2P（过程面）/ AER（诊断面）边界写进 `docs/PROTOCOL_BOUNDARIES.md`。

### 5. trace 适配、成本口径与判官审计
- `observe --trace-format` 新增 OTLP、OpenAI Agents SDK、LangGraph/LangSmith、smolagents、Google ADK 五种适配，并固化 `provenance`（格式 / 来源 / 布局 / 是否适配）。
- 成本：缓存命中 token 与 272K 长上下文阶梯价（GPT-6.3 Astra / Claude Opus 5.6 等）；`alang cost` 单次估算；价格目录 `alang/pricing_catalog.json` 与每日在线抓取脚本。
- `alang judge-audit`：位置偏见（拆 effect 与 residual）、判官自我偏好、多判官一致率与 Cohen's kappa、重复运行 winner 翻转率；`--strict` 可进 CI。

### 6. 评测套件与回归对比加固
- 新断言：`sequence`（有序子序列）、`math_answer`（等式链取最终答案，矛盾链 fail-closed）、`json_field {path, contains}`。
- fail-closed：负向断言遇空回答 / 后端执行失败不再给满分；`thresholds` 拒绝 NaN / 负数 / 越界比率；内联 suite 重复用例 id 声明期报错。
- 解析与对比：`api_agent` 解析围栏 JSON；失败签名与失败模式聚类；`diff` 识别同名用例定义变化（不再误报回归）、配对通过率、失败模式变化；`by_tag.<tag>.<metric>` 分组门槛。

### 7. Agent Zoo 与公开数据
- Agent Zoo 扩到 36 个个体（新增 6 个可靠性失败模式探针）、11 套判据 / 108 条问题、多轮反迎合；`tool_quality` 探针把 `tool_args` 单独宣称质量的漏洞逼出来。
- 单文件开放数据包 `alang-open-data-v1.json`（附 manifest / sha256）与零依赖 ALP 客户端 `quickstart_client.py`。

### 8. 工程与发布
- `tests/run_smoke_all.py` 一键离线跑 71 个 smoke 脚本（当前 71/71，约 3 分钟）；`smoke_v53` 校验版本 / 规范副本契约。
- 新 CI（`.github/workflows/ci.yml`：3.10–3.13 四个 Python 版本跑 smoke + 构建 wheel 干净安装）；`publish.yml` 发布前跑 smoke 并校验 tag 与 pyproject 版本一致。
- 技术报告 Rev.2 上 Zenodo：DOI `10.5281/zenodo.25436066`。

## 修复与加固

- `api_agent` 修复 `urllib.request` 别名误用导致真实调用必报 `AttributeError`；补真实往返 `latency_ms`、自动成本估算、`max_tokens`。
- 修复 `alang/agent.py` 静默 `pass`、`horizon.py` / `radar.py` 未使用导入，`alang quality` 回到 `error=0`。
- 修复 `adapt_langgraph({})` 伪造空 span 的边界；`observe` 适配器不伪造无来源的 `duration_ms`。
- 日志类：`alang quality --strict` 退出码只看 error 级问题；`_click_xy.py` / `_fill_note.py` 补齐 docstring。

## 升级方式

```bash
pip install https://github.com/tian77-jq/A-Lang/releases/download/v0.20.0/alang_dsl-0.20.0-py3-none-any.whl
alang verify                      # L0–L5 断言阶梯审计（论文 Table 4 逐位一致）
alang fit --demo                  # 够用线选型演示
alang pulse --demo                # 六维放行单演示
alang lineage --help              # 版本谱系审计
```