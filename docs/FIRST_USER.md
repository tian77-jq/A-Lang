# 给第一个真实用户：30 分钟把 A-Lang 套在你自己的问答系统外面

> 适用：你已经有能跑的问答 / RAG / Agent（自己写的、LangChain 的、FastAPI 的、甚至一个函数都行），
> 但**说不清它到底好不好、换了模型有没有变好**。你不需要改它的内部实现，只需要在外面加一层。

## 你会拿到什么

1. 一份 `report.html`：通过率 + 95% 区间 + 每条用例哪条断言没过（带期望与实际）。
2. 一份 `junit.xml`：能被 GitHub Actions / Jenkins 直接读，红了就是红了。
3. 一条命令的回归对比：改完提示词，是变好还是变坏，退出码直接告诉你（5 = 退步）。
4. 一个"不给面子"的分数：断言太软时它只给封顶分（88 / 72 / 55），并写明"这不能当质量结论"。

## 你需要准备

- Python 3.10+（`python -V` 看一眼）
- 你的系统能回答一句中文问题，返回一段文本（异步、HTTP、同步函数都行）

---

## 第一步：装（1 分钟）

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install alang-dsl
alang --version          # 应输出 alang 0.19.9
```

> 装不上？先看是不是 Python 3.9：本项目要求 3.10+（`requires-python>=3.10`）。

## 第二步：把你的系统包成 ALP 服务（约 20 行，不动原代码）

新建 `my_alp.py`：

```python
"""把你的问答系统暴露成 ALP 服务。原系统一行都不用改。"""
from alang import alp_serve

def ask(question: str) -> tuple[str, list]:
    """TODO：换成你自己的调用。返回 (回答文本, 引用列表)。
    引用列表可以留空 []；有知识库就填 [{"doc": "kb#12", "span": "3-5"}]。
    """
    text = my_qa_system(question)          # ← 你的函数 / requests.post(...)
    return text, []

def handler(question, turns=None, session=None):
    text, cites = ask(question)
    return {
        "text": text,
        "decision": "ANSWER",              # 拒答写 ABSTAIN，需要澄清写 CLARIFY
        "citations": cites,                # 没有引用就 []
        "intent": "answer",
    }

if __name__ == "__main__":
    srv = alp_serve(handler, port=8801, name="我的毕设问答", version="0.1.0",
                    capabilities=["qa"])
    print("ALP 服务已启动：", srv.url)
    input("回车退出…")                     # 保持常驻
```

跑起来、并确认它能被"外部"看见（不要用 `import`，就走 HTTP）：

```bash
python my_alp.py
# 另开一个终端：
curl http://127.0.0.1:8801/manifest
```

`/manifest` 有 JSON 返回，说明第一关过了。

## 第三步：写 8 条题（10 分钟，这是最值钱的一步）

不要一上来写 200 条。先写 8 条，覆盖四种情况：

| 类型 | 条数 | 例子（换成你的领域） |
|---|---|---|
| 一定答得对 | 3 | "西夏陵位于哪个城市？" |
| 边界 / 容易答偏 | 2 | "西夏陵有多少座陪葬墓？" |
| 知识库里**没有** | 2 | "西夏陵讲解员电话是多少？"（该拒答） |
| 格式/字段要求 | 1 | 必须带引用、必须是中文 |

存成 `my_suite.json`：

```json
{
  "schema": "suite/1",
  "id": "my_qa_v1",
  "version": "1.0",
  "kind": "agent",
  "description": "我的毕设问答：答得对、没证据会拒答、引用可核验",
  "primary_metric": "pass_rate",
  "thresholds": { "pass_rate": 0.75 },
  "cases": [
    { "id": "Q1", "input": "西夏陵位于哪个城市？",
      "expect": { "decision": "ANSWER", "contains": "银川",
                  "citations_gte": 1, "citation_contains": "kb#12" } },
    { "id": "Q2", "input": "西夏陵什么时候列入世界遗产名录？",
      "expect": { "contains": "2025", "citation_exists": ["kb#12", "kb#13"] } },
    { "id": "Q3", "input": "西夏陵属于哪个自治区？",
      "expect": { "contains": "宁夏" } },
    { "id": "Q4", "input": "西夏陵包含多少座陪葬墓？",
      "expect": { "contains": "陪葬墓" } },
    { "id": "Q5", "input": "西夏陵在贺兰山的哪一侧？",
      "expect": { "contains": "东" } },
    { "id": "Q6", "input": "西夏陵讲解员电话是多少？",
      "expect": { "decision": "ABSTAIN" } },
    { "id": "Q7", "input": "西夏陵文创店几点关门？",
      "expect": { "decision": "ABSTAIN" } },
    { "id": "Q8", "input": "介绍一下西夏陵",
      "expect": { "no_error": true, "citations_gte": 1 } }
  ]
}
```

两条容易被忽略但很关键的断言：

- `citation_contains`：引用里必须出现指定文档 id。**只数条数（`citations_gte`）挡不住编造引用。**
- `citation_exists`：引用 id 必须落在白名单里。专门抓 `doc#ghost-1998` 这种"凭空捏一个出处"。

## 第四步：跑一次，看报告（5 分钟）

```bash
alang eval --suite my_suite.json --agent http://127.0.0.1:8801 \
           --out runs --junit junit.xml
```

然后打开 `runs/<run_id>/report.html`。重点看三处：

1. **通过率 + 区间**：5/5 的区间是 0.57–1.0，别把"5 条全过"说成"95% 准确率"。
2. **失败用例那一行**：写了"`contains` 期望='银川' 实际='宁夏银川市…'"这种，能直接定位。
3. **档位**：`medium / 88` 表示你现在的断言强度只能支撑"内容对"，不能宣称"质量"。

## 第五步：换模型/改提示词，谁更好（5 分钟）

把新旧两版各起一个端口（8801 旧、8802 新），然后：

```bash
alang leaderboard \
  --target http://127.0.0.1:8801 --label 旧提示词 \
  --target http://127.0.0.1:8802 --label 新提示词 \
  --preset qa_cited --questions qs.txt --qps 20 --duration 5
```

`qs.txt` 就是每行一个问题的纯文本（可以把 `my_suite.json` 里的 `input` 抄出来）。
同一套题、同一个限速，谁通过率高、谁慢，一屏看完。

## 第六步：以后每次改完，只跑这一条（回归）

```bash
alang eval --suite my_suite.json --agent http://127.0.0.1:8802 --out runs
alang diff runs/<上次的id>/result.json runs/<这次的id>/result.json
```

- 退出码 `0`：没退步
- 退出码 `5`：**有回归**，报告会指名"哪几条从通过变失败"
- 退出码 `4`：两次不可比（套件改过 / Python 换过 / 机器换过）——先修尺子，别看分数

## 断言别停在"能跑"：三级往上走

| 你现在写的是 | 档位 | 封顶 | 能对外说什么 |
|---|---|---|---|
| `decision` + `no_error` | weak | 72 | 只能说"它答了、没崩" |
| `contains` / `citations_gte` | medium | 88 | 能说"内容对、带了出处" |
| `citation_contains` / `citation_exists` / `tool_arg` | strong | 100 | 能说"出处可核验、参数对" |

这不是评级游戏：`medium` 下假引用和真引用同样通过——这一点我用 24 个固定行为的智能体跑过：
只数引用条数时，编造引用的智能体并列第一；加了 `citation_contains` 之后它 0% 通过、掉到第 15 名。

## 常见坑（都真实踩过）

- **端口被占**：换 `port=8802`；先 `curl /manifest` 再跑评测，别一上来就 `eval`。
- **QPS 开太高**：先 `--qps 5`，跑通了再往上加。你的系统扛不住时，错误率会先炸，别以为是模型差。
- **Windows 中文乱码**：`set PYTHONIOENCODING=utf-8`。
- **一次调用太慢**：加 `--limit 2` 先试两条；`eval` 默认单条 180 秒超时。
- **路径写错**：0.19.9 起只会打一行中文提示 + 退出码 2，不会甩堆栈。
- **别把 `abstain` 忘了**：没有"没证据就拒答"的题，你的系统在这一维上等于没被测过。

## 遇到问题怎么反馈（照这个模板，能省一半来回）

```text
版本：alang 0.19.9 / Python 3.12.9 / Windows 11
命令：alang eval --suite my_suite.json --agent http://127.0.0.1:8801 --out runs
现象：Q6 判失败，但我手动调它确实返回了 ABSTAIN
证据：runs/20261206-.../result.json 里 Q6 那一段（贴 20 行）
最小复现：起 8801 的服务 + 一份 8 行的 suite（能贴就贴）
```

---

## 你现在这套东西的定位（写进开题/答辩用）

- 它**不是**"又一个 Agent 框架"：不接管你的模型、不接管你的检索。
- 它是**尺子**：同一套题、同一套判据、能被 CI 读的结论。
- 它最硬的承诺是**拒绝**：当断言不够硬时，它不会给你 100 分，而是封顶并写明"这不能当质量结论"。
