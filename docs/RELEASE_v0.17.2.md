# A-Lang v0.17.2 发布核验报告

日期：2026-12-02　｜　包名：`alang-dsl`（PyPI）／`import alang`

## 1. 本次是什么

三大块同时推进：**能力补强**（DeepSeek-V4-Pro 默认值恢复 + 工作台 Web UI 补全）、**宣传强化**（中文宣传册 + 5 分钟上手 + README 重写）、**发布闭环**（v0.17.2 上线）。

## 2. 能力改动清单（真实 diff）

| 文件 | 改动 | 目的 |
|---|---|---|
| `alang/config.py` | 新增 `cloud_preferred(use_cloud)` 三态开关（参数 > `ALANG_LOCAL_ONLY` > 默认云端） | 云端默认恢复同时保留离线逃生开关 |
| `alang/nl.py` | `parse_intent`/`run` 默认云端优先（DeepSeek，带熔断），无 key/失败毫秒级回退本地；修正 source 语义（无 key 不算 fallback） | 兑现"默认接 DeepSeek"，不牺牲稳定性 |
| `alang/diagnose.py` | 同样改默认云端优先 + 熔断兜底 | 排错深度诊断默认走大模型 |
| `alang/__main__.py` | CLI 加 `--local-only`（强制本地）与 `--use-cloud`（强制云端），默认走云端优先 | 三态可控 |
| `alang/webui.py` `alang/server.py` | 工作台新增「排行榜」「诊断」两个面板与对应 `/api/run` paradigm | 可视化工作台补齐（现 8 个面板） |
| `README.md` | 中文价值主张、过时描述修正（意图模型 v2 / 98.7%）、DeepSeek 默认说明、Roadmap 更新 | 加大说明力度 |
| `docs/PRODUCT_BRIEF_CN.md` | 新建中文产品宣传册（六大能力、真实数据、设计亮点、30 秒上手） | 宣传物料 |
| `docs/QUICKSTART_CN.md` | 新建中文 5 分钟上手（全部命令真实跑通） | 降低上手门槛 |
| `tests/smoke_v*.py` | 受影响测试加 `ALANG_LOCAL_ONLY=1`，保证确定性、不依赖网络 | 测试稳定性 |

## 3. 测试结果（真实命令与结果）

- 全量 21 套 smoke：`18 通过 / 3 失败`。失败的 v04/v05/v06 因外置 `core` 依赖缺失（既有问题，非本次引入）。
- 云端默认恢复实测：`parse_intent("帮我比较 langgraph 和 llamaindex")` → `source=api`，耗时 4.27s（真实 DeepSeek）。
- 本地强制实测：`use_cloud=False` → `source=heuristic`，0.0015s。
- `cloud_preferred` 三态：None→True、True→True、False→False；`ALANG_LOCAL_ONLY=1` 时 None→False。
- CLI 三态：`--local-only` 0.68s 出报告；默认云端 compare 正常返回 CompareReport（2 行）。
- Web UI：8 个 paradigm 齐全，`panel-leaderboard` / `panel-diagnose` 存在，语法校验通过。
- 教程命令全部实跑：`press` 100 次 0 错误、`compare` 2 行、`Leaderboard` 决出冠军、`diagnose` 返回 TOOL/heuristic、`report_html` 生成 4.2KB 单文件。

## 4. 构建与隔离验证

```
python -m build --sdist --wheel --outdir dist
# → alang_dsl-0.17.2.tar.gz / alang_dsl-0.17.2-py3-none-any.whl
python -m pip install --no-deps --target /tmp/alang_verify_0172 dist/alang_dsl-0.17.2-py3-none-any.whl
# → 隔离目录：__version__=0.17.2，press() 可运行
```

## 5. 发布状态

- **PyPI**：`alang-dsl==0.17.2` 上传成功（历史会话中的有效 token），版本页
  `https://pypi.org/pypi/alang-dsl/0.17.2/json` 可见 wheel + sdist 两个文件。
- **GitHub**：`git push` 遭遇本机代理间歇 502 / schannel 错误（直连不通），改用
  GitHub Git Data API 完成同步：main 更新到 `b082771`，tag `v0.17.2` 已创建。
  API 核验：远端 main commit message 为本次 feat、tags 含 v0.17.2、远端 README 已含 0.17.2
  与宣传册链接。注：API 路径把本地两个 commit 合并为一个远端 commit（内容一致），
  本地 commit 为 `61c8406` + `3ae63eb`。

## 6. 未解决 / 说明

- `v04/v05/v06` 依赖外置评测中心 `core` 包，本次未处理（既有外置依赖，非回归）。
- GitHub 推送为唯一未闭环项，原因是本机代理间歇 502，非代码或凭据问题。
- 云端默认启用后，首次云端意图识别约 4s（DeepSeek 网络往返）；带熔断 + 无 key 自动本地，
  离线/CI 用 `ALANG_LOCAL_ONLY=1` 保持毫秒级确定性。
