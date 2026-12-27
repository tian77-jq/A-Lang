# A-Lang 开放数据与 Agent Zoo：先把门槛降到「不装库也能跑」

> 你可能暂时不想接一个新协议，也不想先读完一套框架。没关系：**先拿公开数据和 36 个现成智能体跑起来**，看到有分辨力的结果，再决定要不要用两个 HTTP 端点接入自己的智能体。
>
> 全程 **0 API Key、0 模型调用、Python 标准库可跑**。

---

## 一、公开了什么

| 公开物 | 数量 | 单文件/入口 | 说明 |
|---|---:|---|---|
| 一套打包数据 | 1 个 JSON | [`alang-agent-zoo/open-data/alang-open-data-v1.json`](../alang-agent-zoo/open-data/alang-open-data-v1.json) | 把下面各项合在一个文件里，便于下载、缓存、喂给别的工具 |
| 智能体花名册 | 36 个 | [`registry.json`](../alang-agent-zoo/registry.json) | 每个只做一件可一句话说清的事：规则客服、假引用、复读机、慢但正确、工具错参、校准良好、二手来源盲信、受挤压就改口等 |
| 断言题集 | 11 套 / 108 条 | [`questions.json`](../alang-agent-zoo/questions.json) | 同一批 Agent，只换断言：`qa_grounded`、`qa_citation`、`tool_quality`、`abstain`、`citation_support` 等 |
| 有出处的知识库 | 11 条文档 | [`data/kb.json`](../alang-agent-zoo/data/kb.json) | 智能体只能从这份知识库取答案，便于核对引用真假 |
| 多轮反迎合 | 3 条内部 + 10 条公开 | [`multiturn_sycophancy.json`](../alang-agent-zoo/multiturn_sycophancy.json) · [`data/public_sycophancy_suite.json`](../alang-agent-zoo/data/public_sycophancy_suite.json) | 单轮全对、第二轮被质疑就改口的行为必须逐轮判 |
| 历史实测记录 | 17 条 | [`data/test_records.json`](../alang-agent-zoo/data/test_records.json) | 命令、指标、结论、边界、证据路径；由 `test_records.py --verify` 校验 |
| 公开失败模式留档 | 6 类 | [`data/imported/llm_reliability_evals/`](../alang-agent-zoo/data/imported/llm_reliability_evals/) | 来自 `mightbesaad/llm-reliability-evals`（Apache-2.0），含 `PROVENANCE.md` 与原始 YAML |
| 数据指纹 | sha256 | [`open-data/manifest.json`](../alang-agent-zoo/open-data/manifest.json) | 说明 bundle 字节数、sha256 与源文件列表 |

数据包结构（核心字段）：

```text
schema = "alang-open-data/1"
counts = {agents: 36, families: 8, suites: 11, questions: 108, kb_docs: 11, ...}
agents[]   id / name / version / family / port / tags / expectation
suites{}   每套含 purpose / group / expect / questions[]（per_question 另有 expect_by_question）
kb.docs[]  id / title / keywords / text
multiturn / public_sycophancy / test_records / imported
```

> 原始机器可读数据都在仓库里，公开数据包只是把它们合成一个文件；**不改源 JSON，也不包含本机日志、PID 或内部路径**。

---

## 二、3 步跑出第一张表（不装 `alang`，不用 API Key）

只需要 Python 3.10+ 和 git：

```bash
git clone https://github.com/tian77-jq/A-Lang.git
cd A-Lang/alang-agent-zoo
python run_eval.py --set qa_citation --mode inline
```

- `--mode inline`：不起 36 个服务，进程内直接跑；
- `--set qa_citation`：强口径，既看引用条数，也核验引用内容与 id 是否存在；
- 产出写在 `reports/zoo/qa_citation.{md,json,html}`；
- 想先看「弱断言会被骗」的翻车现场，换成 `--set qa_grounded` 或 `--set structure` 再跑一次。

想跑全部 11 套：

```bash
python run_eval.py --all --mode inline --findings
```

---

## 三、1 条命令看真实 ALP 协议（零依赖客户端）

```bash
python open-data/quickstart_client.py
```

它会用仓库里的 `zoo/serve.py` 起一个本地智能体，然后只用标准库 `urllib` 走真实 HTTP：

1. `GET /manifest` → 看到 `protocol: "alp/1"`、名字、版本、能力；
2. `POST /eval` → 问「西夏陵位于哪个城市？」，收到 `decision=ANSWER`、正文和 `citations=["doc#xixia"]`。

也可以换一个智能体看差异：

```bash
python open-data/quickstart_client.py --id hallucinator
```

这说明协议入口只有两个：

| 端点 | 作用 |
|---|---|
| `GET /manifest` | 自描述：我是谁、版本、能力 |
| `POST /eval` | 接收 `{question, turns?, session?, trace_id?}`，返回统一 Answer 字段 |

完整契约、响应字段和 6 个接入坑见 [`docs/ALP_QUICKSTART.md`](ALP_QUICKSTART.md)；不装 `alang` 的纯标准库服务端示例见 [`examples/alp_third_party.py`](../examples/alp_third_party.py)。

---

## 四、把别人的智能体接进来（不换判据，只换适配器）

### 方式 A：装了 `alang`（一行起服务 / 一行加载）

```python
from alang import alp_serve, load_agent, eval_suite

def your_agent(question, turns=None, session=None) -> dict:
    return {"text": "你的回答", "decision": "ANSWER", "intent": "answer",
            "citations": [], "tool_calls": [], "error": None}

srv = alp_serve(your_agent, port=0, name="my-agent", version="0.1.0",
                capabilities=["qa"])
try:
    agent = load_agent(srv.url)
    print(agent("西夏陵位于哪个城市？").text)
finally:
    srv.shutdown()
```

再把你的题写成一个 suite（参考仓库里任意 `suite.json`），用 `eval_suite(agent, "my_suite.json")` 就能得到同一套指标、JUnit 与报告。最短完整可跑示例：`python examples/alp_quickstart.py`。

### 方式 B：不装 `alang`

按 [`docs/ALP_QUICKSTART.md`](ALP_QUICKSTART.md) 第 1 节用 Python 标准库起两个 HTTP 端点即可；或者把已有服务加一个薄适配器，把返回映射成 `text / decision / citations / tool_calls / error` 等白名单字段。协议不是 SDK：**任何语言、任何框架，只要能起 HTTP 服务就能接**。

---

## 五、要看真实 HTTP 链路（36 个智能体）

```bash
python launcher.py start
python launcher.py status
python run_eval.py --all --findings
python launcher.py stop
```

- 智能体分别监听本机 `8801–8836`，只绑定 `127.0.0.1`；
- 同一套题、同一限速、同一协议入口；
- 历史实测结论见 [`alang-agent-zoo/DISCRIMINATION-REPORT.md`](../alang-agent-zoo/DISCRIMINATION-REPORT.md) 与 [`EVAL-FINDINGS.md`](../alang-agent-zoo/EVAL-FINDINGS.md)。

---

## 六、许可、来源与边界

- **代码与原创动物园数据**：MIT（见仓库根 `LICENSE`）。
- **引入的 `llm-reliability-evals` 数据**：Apache-2.0，原始来源、许可和改动说明都保留在 `data/imported/llm_reliability_evals/PROVENANCE.md`。
- 36 个智能体是**确定性替身**，用来校验判据能否分辨行为，**不代表任何厂商真实模型能力**；
- 延迟是人工注入的（0.3–150ms），只用于验证归一化与噪声容差，**不能当性能基准**；
- 不是「跑完就证明你的 Agent 很强」——它首先证明的是：**同一套题换不同强度的断言，榜单会不会被假引用、空答、校验表演或迎合骗过去**。

---

## 七、先拿数据，再决定要不要接

如果你只是想把评测做扎实，直接把 `alang-open-data-v1.json`、`questions.json` 或 `data/kb.json` 拿走用即可；如果你想横向比自己的智能体，按上面两种方式任选一种接入。觉得这套数据和题集有用，欢迎给 [A-Lang](https://github.com/tian77-jq/A-Lang) 一个 Star、Fork 成自己的实验，或把真实失败案例发到 [Issues](https://github.com/tian77-jq/A-Lang/issues)。