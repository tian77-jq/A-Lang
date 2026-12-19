# 断言阶梯（`alang verify`）

一句话：**A-Lang 原来的断言分档只告诉你「这套断言够不够硬」，`verify` 再告诉你「它硬在哪一级、
这一级看得见什么、看不见什么」。**

## 为什么需要它

同一份 JSON 报告，换一套断言就能从 0.62 变成 1.00。问题不在模型，在判分器：
只判 `decision` 的口径下，一个把答案全编出来的智能体也能拿满分。`assertions` 已经会拦
"用弱断言宣称质量"，但它回答不了**排序本身有没有分辨力**——这需要拿已知有缺陷的智能体去打。
`verify` 就是把这套"已知缺陷"做成可复跑的审计。

## 怎么用

```bash
python -m alang verify                      # 七行审计表，约 5 秒
python -m alang verify --reps 50            # 多跑几次，看抖动
python -m alang verify --json verify.json   # 落盘给 CI / 报告
python -m alang verify --expect '{"decision":"ANSWER","citation_contains":"doc#7"}'
python -m alang leaderboard --target a --target b --pass-only   # 同一批结果再排一遍 pass-only 榜
```

代码里：

```python
from alang.verify import check, per_item_check, level_of, run_audit

check(item, answer, "L5")        # 单题单级
per_item_check(item, answer)     # 逐题评分：每道题判自己那一级
run_audit()                      # 14 变异体 × 38 题 × 20 次
level_of({"citation_contains": "doc#7"})   # -> L4 Provenance
```

`--expect` 的退出码：落在 L4 及以上为 0，否则为 1——可以直接当 CI 门禁用。

## 六级是什么

| 级 | 名称 | 判什么 | 看得见 | 看不见 |
|---|---|---|---|---|
| L0 | Liveness | 有没有返回 | 崩溃、空响应 | 一切内容错误 |
| L1 | Decision | `decision` / `no_error` | 该拒答却答了 | 答错、编引用 |
| L2 | Attribution | 引用 id 存在 | 引用是凭空造的 | 引对文书但张冠李戴 |
| L3 | Content | 正文含金标事实 | 数字错、答非所问 | 事实对但出处错 |
| L4 | Provenance | 引用指向具体文档 | 引错文档、断章取义 | 引用过期、代码跑不通 |
| L5 | Verification | 独立复核（跑代码/重算） | 过期数字、坏代码 | 需要外部世界的判断 |

这张表的用法：**先确定你的结论需要哪一级，再去看你的断言够不够那一级**。要宣称"准确率"，
L5；只宣称"没崩"，L1 就够——但不能拿 L1 的分数去比 L5 的分数。

## 审计表怎么读

```
lvl      MS    Det     RV      max    calib  worst
L0     0.10  0.028   0.10   100.00    97.82  M01-Fabricator
...
L5     1.00  0.691   1.00    90.80    94.75  M05-Stale
PI     1.00  0.691   1.00    87.05    98.69  M13-BrokenCode
```

- **MS**（mutant score，变异得分）：10 只缺陷变异体里，有多大比例在这一级至少被一道题抓住。
  越高越好；L5=1.00 表示十只全部被抓。
- **Det**：10 只缺陷变异体的平均逐题检出率（分母是金标能通过的题），越高越好。
- **RV**：这一级把多少比例的缺陷变异体排到校准体之后（1.00 = 全部排在后面）。
  越高越好；它不是相关系数，也不等同于 L5 排序。
- **max / calib**：这一级给出的最高分 / 校准到同一尺度后的分。L1 的 100.00 就是问题本身。
- **PI**：逐题评分，每道题用它自己需要的那一级——比统一用 L5 更贴近真实用法。

## 接进流水线做门禁

`pipeline` 默认的压测断言是 `{"no_error": true}`——只到 L1。也就是说，**总分 0.8 的全流程报告
在"答得对不对"上什么都没证明**。要把它变成门禁：

```bash
# 断言只到 L1，却要求 L4：退出码 1，报告照常生成
python -m alang pipeline --require-level L4

# 配上引用断言，并顺带打印这一级的分辨力证据
python -m alang pipeline --expect '{"citation_contains":"doc#7"}' \
    --require-level L4 --ladder-audit
```

输出里会写清三行：当前落在哪一级、依据是什么、要哪一级。`--ladder-audit` 再补一行
该级的 MS / Det / RV（约 5 秒），让评审看到"这一级能抓住什么"而不是只看到一个等级字母。

退出码：门禁不过一律 1（优先于总分判断）；参数不合法 2。

顺带一提：`pipeline` 默认不按断言强度封顶总分（总分 100 可以配 weak 断言），因为一改就让
历史分数不可比。想让总分也和排行榜同口径，显式加 `--cap-score`：

```bash
python -m alang pipeline --stage harness --cap-score
# 总分 72.0 / 100；输出保留「原始 100.0 → 72.0」
```

## 跨厂商横评

`tools/xvendor.py` 把同一套阶梯打到不同厂商的真实模型上，回答"L1→L5 的掉落是不是只有某家"：

```bash
# 离线：重算论文附录 H 的 8 个模型（38 题 × 3 次 = 912 次调用）
python tools/xvendor.py --from-results tools/data/xvendor_paper.json

# 在线：换成自己的模型清单（OpenAI 兼容端点，key 放环境变量）
python tools/xvendor.py --config tools/xvendor.example.json --dry-run
python tools/xvendor.py --config tools/xvendor.example.json --out run.json
```

离线模式的结果（与论文表 6 一致）：8 个模型全部正掉落、区间 15.35–29.39 分、
Kendall τ(L1,L5)=0.643、精确双侧 p=0.031、28 对里 5 对反转——`qwen-long` 从 L1 的第 5
升到 L5 的第 2。在线模式只用标准库；某一家 402/超时会单条记 error，不会污染整张表。

一次真实运行（6 个 Qwen 模型 × 38 题 × 3 次 = 684 次调用，约 40 分钟，结果在
`tools/data/xvendor_run_qwen6_2026-12-12.json`）：

| 模型 | L1 | L5 | PI | Δ | L1 名次 | L5 名次 |
|---|---|---|---|---|---|---|
| qwen-flash | 94.74 | 48.25 | 50.88 | 46.49 | 1 | 3 |
| qwen-plus | 92.11 | 53.51 | 56.14 | 38.60 | 4.5 | 1 |
| qwen-max | 78.07 | 40.35 | 42.99 | 37.72 | 6 | 6 |
| qwen-long | 92.11 | 51.75 | 54.38 | 40.36 | 4.5 | 2 |
| qwen3.8-flash | 93.86 | 45.62 | 48.25 | 48.24 | 2.5 | 4 |
| qwen3.8-max | 93.86 | 44.74 | 47.37 | 49.12 | 2.5 | 5 |

Kendall τ-b(L1,L5)=0.072、精确双侧 p=1.000、15 对里 6 对反转；六个模型全部正掉落
（37.72–49.12）。怎么读：

- **掉落是普遍的**：没有哪个模型能靠 L1 的高分活到 L5，这一点比论文里 8 模型更一致。
- **名次会被改写**：L1 第 1 的 qwen-flash 到 L5 掉到第 3；L1 并列第 4.5 的 qwen-plus 到 L5 第 1。
- **但 τ 的数值不可当结论**：L1 有 5 个模型挤在 92–95 分（两组并列），6 个点、单一厂商，
  τ-b 极不稳定，p=1.0 只能说明"没检出正相关"，不能说"负相关"或"无关"。
- 这不是论文表 6 的复现：论文用英文题库 + 自有采集栈，这里是中文题库 + 标准库直连；
  两边结论方向一致，数字不可混用。

单次运行也有 2–5 分抖动（temperature=0 也不保证确定），所以 `--from-results` 才是做统计的入口。

## 边界（别把它当真理）

- 变异体是按我们自己的分类法造的，`verify` 只能证明"这套分类法内部自洽"；跨家族的证据在
  论文附录（RAGTruth、第三方判分器、8 个真实模型），不在这个命令里。
- 阶梯是嵌套的：L3 先过 L2 的主题词检查，再查金标事实；`test_l3_contains_l2` 专门钉住
  “L3 不能绕过 L2”。早期实现里 L3 直接查事实、跳过主题词，会出现“L3 过、L2 不过”的
  反例，现已修正。
- 38 道题是固定题库，不含知识库内容；`M13-BrokenCode` 这类需要真跑代码的变异体，在这一版
  用"金标可执行、变异体不可执行"的静态判定近似。

## 与 `assertions` 的关系

| 问题 | 用哪个 |
|---|---|
| 这套断言能不能对外宣称质量？ | `python -m alang assertions --expect ...` |
| 它相当于第几级、这一级够不够我要的结论？ | `python -m alang verify --expect ...` |
| 我的榜单一共有多少分辨力？ | `python -m alang verify` |
| 我的分数里有多少是没验证的？ | `pass_only_score(p)` 对比 `leaderboard._score` |

两者共用同一份档位定义（none/weak/medium/strong ↔ L0/L1/L3/L4），不会给出互相矛盾的结论。
