# A-Lang 5 分钟上手（中文）

本教程所有命令都**真实可复现**，基于 v0.17.2，零依赖（纯标准库）。

---

## 第 0 步：安装

```bash
pip install alang-dsl
```

> PyPI 分发名是 `alang-dsl`，导入名是 `alang`。若国内镜像暂时同步不到，用官方源：
> `pip install --index-url https://pypi.org/simple alang-dsl`

验证：

```bash
python -c "import alang; print(alang.__version__)"   # 应输出 0.17.2
```

---

## 第 1 步：30 秒跑通第一个压测

```python
from alang import *

agent = load("mock")                    # 内置演示智能体，零配置
qs = ["宁夏三日游怎么安排？", "把这段话按句子切片", "银川有哪些景点"]
rep = press(agent, qs, qps=100, duration=1)
print(rep.to_markdown())                # 表格：总数/错误率/p50/p95/p99/吞吐
```

真实输出示例：100 次请求、0 错误、p95 约 0.01 ms。

---

## 第 2 步：一行做框架对比

```python
rep = compare(load("mock"), mock_agent(name="B"), questions=qs, labels=["A", "B"])
print(rep.to_markdown())
```

按通过率 / 延迟 / token 成本横向排名。

---

## 第 3 步：一行自然语言驱动

```python
from alang import register, mock_agent
register("甲", mock_agent(name="甲"))    # 先注册参与比较的智能体
register("乙", mock_agent(name="乙"))

run("帮我比较 甲 和 乙")        # → 自动转成 compare()
run("压测一下 mock")            # → 自动转成 press()
run("把这段话按句子切片")        # → 自动转成 chunk()
run("列出有哪些套件")            # → 自动转成 list
```

> 注意：比较对象必须是已 `register` 的名字或可 `load()` 的适配器；写不存在的名字会尝试
> 加载外置适配器（需要评测中心 `core`），这是预期行为，不是 bug。

命令行等价写法：

```bash
python -m alang run "压测一下 mock"
python -m alang run "压测一下 mock" --local-only    # 强制离线，零延迟
```

> 默认走云端 DeepSeek-V4-Pro 做深度意图推理（带熔断，失败毫秒级回退本地）。
> 无 API key 时自动走本地、不联网。设 `ALANG_LOCAL_ONLY=1` 可强制全程离线。

---

## 第 4 步：多智能体排行榜

```python
board = Leaderboard(qs, qps=100, duration=1)
board.add(load("mock"), name="A").add(mock_agent(name="B"), name="B")
board.run()
print(board.to_markdown())       # 或 board.to_html() / board.save("board.html")
print("冠军：", board.winner.name)
```

打分公式 `100 × base × (1−error)²`——错误率平方惩罚，"秒崩"服务无法靠低延迟取胜。

---

## 第 5 步：trace → 诊断

```python
from alang import diagnose
d = diagnose([
    {"span_id": "s1", "name": "tool.call",
     "status": {"code": "ERROR", "message": "timeout"}}
])
print(d.category, d.source, d.root_cause, "→", d.fix)
```

输出 `TOOL heuristic`：本地规则把 timeout 归类到工具层并给出修复建议。配置为云端时走 DeepSeek 深度诊断。

---

## 第 6 步：导出单文件 HTML 报告

```python
from alang.report import report_html, write_html
html = report_html(rep)                  # 内联 CSS，无 CDN/JS
write_html(rep, "report.html")           # 直接落盘，可发给非技术同事
```

---

## 第 7 步（可选）：可视化工作台

```bash
python -m alang serve
```

浏览器打开本地地址，点选式完成压测 / 对比 / 切片 / 知识库 / 检索加速 / 意图识别 / 排行榜 / 诊断，全程不写代码。

---

## 配置云端大模型（可选但推荐）

```bash
export DEEPSEEK_API_KEY=你的key          # 或写入 ~/.alang/config.json
python -m alang configure --from-env     # 持久化，之后零配置调用
```

配置后：自然语言驱动、排错诊断默认走 DeepSeek-V4-Pro，带熔断兜底。
离线 / CI 场景设 `ALANG_LOCAL_ONLY=1`，保证确定性和零网络等待。

---

## 下一步

- 第三方接入（纯 HTTP，无需 import）：[ALP_QUICKSTART.md](ALP_QUICKSTART.md)
- 意图微调模型（98.7% test）：[INTENT_MODEL_CARD.md](INTENT_MODEL_CARD.md)
- 产品全貌：[PRODUCT_BRIEF_CN.md](PRODUCT_BRIEF_CN.md)
