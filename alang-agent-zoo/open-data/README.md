# A-Lang Agent Zoo · Open Data v1

一条命令或一个文件就能先用起来，完整中文说明见 [`docs/OPEN_DATA_CN.md`](../../docs/OPEN_DATA_CN.md)。

## 文件

| 文件 | 说明 |
|---|---|
| [`alang-open-data-v1.json`](alang-open-data-v1.json) | 单文件公开数据包：36 个智能体、11 套题、108 条问题、知识库、多轮/迎合套件、实测记录与来源 |
| [`manifest.json`](manifest.json) | bundle 字节数、sha256 与源文件列表 |
| [`quickstart_client.py`](quickstart_client.py) | 纯标准库 ALP 客户端：起 1 个智能体，调用 `GET /manifest` 与 `POST /eval` |
| [`../export_open_data.py`](../export_open_data.py) | 从公开源 JSON 重新生成并校验数据包（不读 runtime 日志/本机路径） |

## 立刻试

```bash
cd A-Lang/alang-agent-zoo
python open-data/quickstart_client.py
python run_eval.py --set qa_citation --mode inline
```

## 直链（GitHub Raw）

- 数据包：https://raw.githubusercontent.com/tian77-jq/A-Lang/main/alang-agent-zoo/open-data/alang-open-data-v1.json
- 花名册：https://raw.githubusercontent.com/tian77-jq/A-Lang/main/alang-agent-zoo/registry.json
- 题集：https://raw.githubusercontent.com/tian77-jq/A-Lang/main/alang-agent-zoo/questions.json
- 知识库：https://raw.githubusercontent.com/tian77-jq/A-Lang/main/alang-agent-zoo/data/kb.json
- 多轮反迎合：https://raw.githubusercontent.com/tian77-jq/A-Lang/main/alang-agent-zoo/multiturn_sycophancy.json
- 公开迎合套件：https://raw.githubusercontent.com/tian77-jq/A-Lang/main/alang-agent-zoo/data/public_sycophancy_suite.json
- 来源说明：https://raw.githubusercontent.com/tian77-jq/A-Lang/main/alang-agent-zoo/data/imported/llm_reliability_evals/PROVENANCE.md

## 重生成 / 校验

```bash
cd alang-agent-zoo
python export_open_data.py
python export_open_data.py --check
```

许可证：A-Lang 代码与原创动物园数据为 MIT；引入的 `llm-reliability-evals` 数据为 Apache-2.0（见 `data/imported/llm_reliability_evals/PROVENANCE.md`）。36 个智能体是确定性替身，不代表任何厂商真实能力；延迟为人工注入，不能当性能基准。