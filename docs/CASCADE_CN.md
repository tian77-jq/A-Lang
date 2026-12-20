# 级联组合（Cascade）：从「选一个模型」到「排一支接力队」

> 一句话：**单模型选型的下一步，不是找更便宜的模型，而是把便宜模型和强模型排成接力队：便宜的先答，确定性校验发现失败再升级。**
>
> `alang fit` 回答「哪个单配置够用且最便宜」；`alang cascade` 读取 fit 的逐题逐次证据，枚举多模型有序接力方案，在原有质量/成本门禁下找**单次成功成本最低**的组合，并把每一分钱、每一个假设摊开给你看。

---

## 1. 为什么单模型选型会遇到天花板

Model Fit 的多厂商实测给出了一个很常见的结局：

- 中端模型已经 100% 通过，再往上换旗舰，质量没有提升，成本却是几十倍；
- 更便宜的模型（比如 `qwen-flash`）单次失败率仍高，过不了 90% 门禁，直接推荐它是不负责任的；
- 于是单模型的最优解卡在「中端够用但还不够便宜」的位置。

但现实里还有第三条路：**便宜模型先答，只有它失败时才调用强模型**。只要失败能被可靠识别，绝大多数请求只花便宜模型的钱，少数难题才付强模型的费用。这就是级联（cascade）/ 接力。

`fit` 之前已经有一个单点 `routing_preview`：推荐配置失败才升级参考配置。`cascade` 把它推广成一个真正的**组合优化器**：

- 候选不只是「推荐 vs 参考」，而是所有配置、所有顺序，最多 3 棒（可配）；
- 不要求第一棒先过线；第一棒可以本来不过线，只要「它 + 后续棒」整体过线且更省；
- 输出推荐接力表、候选方案 Top、每棒被调用概率与边际成本，以及必须读的前提边界。

---

## 2. 数学口径

设第 \(s\) 棒的配置为 \(c_s\)，在题目 \(i\) 上：

- 单次尝试通过概率估计 \(\hat p_{s,i}\)（由 fit 的 `question_outcomes` 统计）；
- 单次尝试平均成本 \(\hat a_{s,i}\)（由 `question_costs` 统计）。

按顺序接力时，令初始存活概率 \(S_0=1\)。对每一棒 \(s\)：

\[
\text{reach}_{s,i}=S_{s-1,i},\qquad
\text{gain}_{s,i}=S_{s-1,i}\,\hat p_{s,i},\qquad
\text{cost}_{s,i}=S_{s-1,i}\,\hat a_{s,i},
\]

\[
S_{s,i}=S_{s-1,i}(1-\hat p_{s,i}).
\]

全部棒走完后，题目 \(i\) 的估算单次成功概率与单次期望成本分别是

\[
\hat q_i = 1 - S_{m,i} = \sum_{s=1}^{m}\text{gain}_{s,i},
\qquad
\hat c_i = \sum_{s=1}^{m}\text{cost}_{s,i}.
\]

对整个题集取平均：

\[
\hat p = \frac{1}{n}\sum_{i=1}^{n}\hat q_i,\qquad
\hat c = \frac{1}{n}\sum_{i=1}^{n}\hat c_i,\qquad
\widehat{\mathrm{CPS}} = \frac{\hat c}{\hat p}.
\]

全次通过率 `pass^k` 的估算（以题为样本、假设同题尝试独立）：

\[
\widehat{pass^k} = \frac{1}{n}\sum_{i=1}^{n}\hat q_i^{\,k}.
\]

错误率估算为各棒错误率之积（只有所有棒都出错才最终出错，假设独立）；P95 延迟估算为各棒按被调用概率加权的 P95 之和。**这些量在多阶段方案里都是模型估算，不是直接跑过级联后的实测**；单阶段方案仍直接采用 fit 实测值（`model_based=False`）。

---

## 3. 必须写清的三个假设（也是三个风险）

1. **理想校验器假设**：假设主模型每次失败都能被确定性校验/低置信规则识别并升级。若校验器把错答案放行（假阴性），真实通过率会低于估算；若把对答案误拦（假阳性），升级率会升高、省不下钱。工程上需要单独测**升级率**与**误放行率**。
2. **题目内独立假设**：用各配置在同一道题上的边际通过率估计联合通过率，没有建模「同一题上两个模型同时失败/同时成功」的相关性。题目难度异质性会让估计有偏差。
3. **离线估算，不是线上路由**：`cascade` 不执行路由、不调用模型；它输出方案与证据，落地需要真实回放集或影子流量验证，以及额外延迟（校验器、重试、排队）复测。

这也是为什么报告把「前提与边界」放在显眼位置；我们宁可少卖一个结论，也不把估算写成实测。

---

## 4. 怎么用

```bash
# 1) 用当前版本重新跑 fit，JSON 会自动带逐题证据：question_outcomes / question_costs / cases
alang fit --config examples/model_fit_multivendor.json \
  --suite data/model_fit_real_suite.json --repeat 3 \
  --min-pass-rate 0.90 --min-pass-all-rate 0.80 --max-error-rate 0.05 \
  --max-cost-per-success 0.001 --md fit.md --json fit.json

# 2) 编译级联组合（最多 3 棒；--gate 在没有可行方案时退出 1）
alang cascade --fit fit.json --max-stages 3 --top 8 \
  --md cascade.md --json cascade.json --gate
```

Python API：

```python
from alang import fit_models, compile_cascades

fit = fit_models(models, suite=suite, repeat=3, volume=10000)
rep = compile_cascades(fit, max_stages=3, top=8)
print(rep.to_markdown())
print(rep.recommended["stage_names"], rep.recommended["cost_per_success"])
```

`cascade.json` 结构（`schema = "alang-cascade/1.0"`）核心字段：

- `summary`：推荐方案、单次成功成本、通过率、较单模型推荐/参考省多少；
- `plans[]`：每个候选方案的 `stage_names`、每棒 `stages[]`（`reach_rate`、`marginal_success_gain`、`marginal_cost`）、总通过率、`pass_all_rate`、`cost_per_success`、`monthly_cost`、`eligible`、`unmet`；
- `assumptions[]` 与 `warnings[]`：上面三条假设与样本量/风险提示。

---

## 5. 合成演示（非真实跑分）

`cascade_demo()` 用 2 个合成模型 × 6 题 × 3 次展示口径：

- 便宜模型单模型通过率 55.6%、全次通过率 50.0%，过不了 90% 门禁；
- 中模型 100% 通过，单次成功成本 ¥0.0100；
- 级联「便宜模型 → 中模型」：第二棒被调用概率 44.4%，估算通过率 100%，单次成功成本 **¥0.006444**，较单中模型省 **35.6%**。

**真实多厂商运行（2026-12-20，6 配置 × 12 题 × 3 次 = 216 次真实调用，总花费 ¥0.9585）：**

- 单模型实测：`qwen-plus（裸跑）` 36/36 全过，单次成功成本 **¥0.000197**（月 ¥1.97），是唯一质量过线且成本很低的配置；`qwen-flash（裸跑）` 83.3%（30/36），失败集中在 `logic_truth` 与 `finance_return` 两题（各 0/3）；`deepseek-v4.1-flash` 100% / ¥0.000518 也过线；`glm-5.4`、`kimi-k3.1-pro`、`qwen3.8-max` 质量达标但成本超 ¥0.001 线。
- 离线编译级联：推荐 **「qwen-flash（裸跑） → qwen-plus（裸跑）」**，第二棒被调用概率 16.7%，估算通过率 100%，**单次成功成本 ¥0.000121**，较单 qwen-plus 再省 **38.5%**（月 ¥1.97 → ¥1.22），较旗舰 qwen3.8-max 省 **98.1%**。
- 必须说清楚：**这只是估算，不是级联上线实测**；它假设校验器能稳定识别 qwen-flash 在 `logic_truth` / `finance_return` 上的错误。若临时没有靠谱校验器，直接用 qwen-plus 裸跑即可。
- 完整结果、候选表、前提与复现命令：[`reports/cascade_real_2026-12-20/README.md`](../reports/cascade_real_2026-12-20/README.md)。

---

## 6. 大胆想一步：A-Lang 的下一层护城河

`cascade` 只是「评测 → 决策」闭环的第一步。沿着「评测不是打分，是修改器」这条主线，后面还可以做四件很大但很落地的事：

1. **鲁棒性变异评测（mutate）**：对同一道题做语义不变的扰动——换措辞、加无关背景、改输出格式要求、加否定约束——测「答案不变率」。一个 90% 通过但 60% 抗扰的模型，生产可靠性远不如 85% 通过但 85% 抗扰的模型；这是比静态题集更难造假的质量维度。
2. **评测护照（passport）**：把题集哈希、配置哈希、逐题原始输出、成本、决策与 git 提交打成一个自包含、可离线复算的证据包；任何人运行 `alang passport verify` 就能发现结果是否被改过。学生/小团队最缺信任背书，这比“晒截图”强得多。
3. **失败驱动的最小修复实验（patch）**：从失败题自动聚类失败类型（格式、逻辑、计算、超时、证据不足），生成「改哪一段提示词/加哪个校验器/换哪一棒」的最小实验单，用同一套题做 A/B 复测；不靠拍脑袋重写 prompt。
4. **评测预算优化（shrink / replay）**：给大题库做「最小充分子集」——找出能保持选型结论不变的最小题集与最少重复次数，降低小团队每次评测的 API 账单；同时支持把生产日志回放成回归套件，让线上失败自动变成下一次门禁的题。

一句话：**先帮用户选对配置，再帮用户排好接力队，最后把「可信证据 + 自动修复 + 省钱的评测」做成闭环。**