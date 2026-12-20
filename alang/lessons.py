# -*- coding: utf-8 -*-
"""Lessons —— 从真实项目复盘里抽出来的踩坑案例库（可复用、可对照）。

不是编出来的「最佳实践」，是 D 盘里真实做过、真机跑过、真被坑过的记录：

- **衡鉴·金析（财报核验）**：4 专家多智能体与单入口单轮实测；「规则负责不能做什么、模型负责
  用户想做什么、工具负责算得对不对」的三层分工；数字不经过模型；无来源数字率红线基准；
  自测评测优化记录里 8 个真缺陷（简称跨行退化、换指标不换期、近三年算到未披露期…）。
- **衡鉴·产业研究专家团（FDE）**：专家独立上下文、互不读取同轮未审观点、任务包写清职责边界
  与禁则、结果卡字段化、越界内容不得进入结果卡、总控不得用自身判断覆盖未决分歧。
- **小浣熊专家团真机实测**：最高档多子任务长期「执行中」，最后人工停止；降档 11 秒汇总。
  多智能体不是免费午餐，收口/超时/状态补偿必须在设计里。

每条 `Lesson` 都有：症状关键词（用于匹配）、表现、根因、做法、验收口径、别踩反坑。
`match_lessons(profile)` 按「症状词命中 > 同领域高发 > 同架构相关」排序返回可借鉴案例。
纯标准库、确定性、无 print。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class Lesson:
    key: str
    title: str
    source: str
    layer: str
    priority: str
    keywords: tuple[str, ...]
    domains: tuple[str, ...]
    patterns: tuple[str, ...]
    symptom: str
    root_cause: str
    fix: tuple[str, ...]
    verify: str
    trap: str


@dataclass(frozen=True)
class RuleLayer:
    key: str
    name: str
    owner: str       # 规则/代码 | 工具/代码 | 模型 | 代码+审计 | 模型+模板
    question: str     # 这一层回答什么问题
    examples: tuple[str, ...]
    anti_pattern: str


LESSONS: tuple[Lesson, ...] = (
    Lesson(
        key="role_drift",
        title="多智能体职责漂移",
        source="衡鉴·产业研究专家团（FDE）方案 + 小浣熊专家团真机实测",
        layer="架构", priority="P1",
        keywords=("职责漂移", "角色漂移", "串岗", "串味", "越界输出", "抢别的专家",
                  "专家同质化", "专家复读", "role drift", "drift"),
        domains=("research_analysis", "finance_verify"), patterns=("supervisor", "debate", "hierarchical"),
        symptom="专家开始替别人下结论（供需专家写估值判断）、输出里冒出职责外字段、"
                "总控把未决分歧改成一致结论；几个专家最后说的是一句话。",
        root_cause="职责只写在提示词人设里，没写进任务包边界/禁则；专家共享同一份未审上下文；"
                   "结果卡没有强制字段；缺少独立审计节点与越界校验。",
        fix=("任务包写清「研究问题 / 职责边界 / 禁则 / 交付字段」，专家只允许引用 EV 编号，不互传材料副本",
             "专家独立上下文：先各自独立产出，互不读取同轮其他专家的未审观点，再由中枢/审计汇总",
             "结果卡字段化（expert_id、主张卡、证据 ID、假设、不确定性、冲突点、完成状态），"
             "职责外字段不得进入结果卡",
             "设独立审计/反方节点：只审证据、口径与越界，不替业务专家写观点；"
             "总控不得用自身判断覆盖未决分歧，冲突进分歧台账留原件",
             "上线前量化：用 alang.swarm 的 eval_mesh / eval_consistency 量专家输出重合率与越界率，设阈值告警"),
        verify="专家卡职责外字段为 0；相邻专家主张重合率低于阈值；分歧台账完整保留；人工修改率不上升。",
        trap="别为了「让专家更聪明」让他们互相看答案——会收敛成一篇同质化散文；"
             "也别反向用更多硬规则把每个角色钉成模板填空。",
    ),
    Lesson(
        key="rule_overload",
        title="确定性规则过载，模型只剩填空",
        source="衡鉴·金析意图路由与规则分层（Hengjian-SGLang/docs/09-intent-router.md）",
        layer="技术", priority="P1",
        keywords=("规则太多", "规则过载", "规则过重", "规则堆", "规则太多导致", "规则太多导致模型无法",
                  "规则把模型", "规则卡死", "规则串", "if-else", "正则", "rule overload"),
        domains=("finance_verify", "knowledge_qa", "customer_service"),
        patterns=("workflow", "supervisor", "single_agent", "router"),
        symptom="规则越加越多，模型只剩填空：规则没覆盖的合理问法被硬拦或误杀；规则互相冲突后改一条坏一条；"
                "模型本来该做的理解、归因、比较、解释被前置 if-else 截断。",
        root_cause="把「不能做什么」（安全边界/格式/复算）和「用户想做什么、该怎么判断」混在一套规则里，"
                   "用规则编码思考路径，且没有低置信兜底与规则失效回退。",
        fix=("三层分工说清楚：规则只负责「不能做什么」（安全边界、工具白名单、格式校验），"
             "模型负责「用户想做什么 + 领域判断」，工具/代码负责「算得对不对」",
             "规则只保留可判定的硬约束（越界拒答、复算、字段校验、权限）；把「判断类」规则降级成 "
             "rubric/清单/证据提示交给模型，别用规则直接写结论",
             "规则命中必须可观测：逐条统计触发率、误杀样本、放行样本；高误杀规则降级为提示或加置信阈值",
             "除安全红线外允许 fail-open 到模型并打审计标记（哪条规则没命中），低置信再转人工，"
             "而不是一律拒答",
             "规则、提示词、JSON schema 与训练/评测数据共用同一份 taxonomy，避免多处措辞漂移"),
        verify="规则误杀样本集误杀率下降；长尾问法通过率上升；规则条数/维护成本不再单调上升；"
               "越界拦截率不降级。",
        trap="用规则修每一个 badcase，最后规则悄悄承担了产品逻辑、模型成摆设；"
             "也别从「全规则」甩到「全自由」——安全与数字必须仍是确定性的。",
    ),
    Lesson(
        key="number_from_model",
        title="让模型碰数字：无来源数字与口径漂移",
        source="衡鉴·金析自测评测记录（无来源数字率 0/25→0/29、复算一致 13/13、Decimal 独立重算）",
        layer="技术", priority="P0",
        keywords=("编数字", "幻觉", "无来源", "算数", "复算", "金额", "数值", "口径", "合计", "占比"),
        domains=("finance_verify", "legal_review", "data_analytics"),
        patterns=("workflow", "single_agent", "supervisor", "rag_qa"),
        symptom="模型给出看似合理但原文里找不到/复算对不上的数字；同一指标换了报告期就用旧口径；"
                "缺数据时也硬填一个数。",
        root_cause="数字经过了模型生成而不是工具/代码输出；复算口径写死单期；页锚与登记表错位没人校验；"
                   "缺数据时没有结构化缺口标记。",
        fix=("数字不经过模型生成：由代码从原文页检索 + Decimal 独立复算，回标页码/条号与口径，"
             "模型只按「已核事实」卡组织语言",
             "复算口径按报告期/文档版本覆写（公司级 ∪ 按期），别把一期口径套到所有期",
             "缺数据必须是结构化缺口（rc/未登记/标 [U]），不得给出任何已核事实行",
             "把「无来源数字率」做成可复跑红线基准：数字回到它引用的那一页逐字检索，搜不到就报红"),
        verify="无来源数字率 = 0；复算行独立重算一致率 100%；缺口用例零编造；意图/数值回归集通过。",
        trap="别用提示词「求模型别编」当解决方案——结构约束才能把幻觉挡在门外。",
    ),
    Lesson(
        key="intent_taxonomy_mismatch",
        title="通用意图模型直接迁移到领域：标签空间不对",
        source="衡鉴·金析意图路由（0.6B 通用意图模型在 24 条财报 holdout 仅 70.8%）",
        layer="技术", priority="P1",
        keywords=("意图", "路由", "标签", "分类", "简称", "多轮继承", "指代", "换指标不换期", "继承", "期间"),
        domains=("finance_verify", "customer_service", "knowledge_qa", "router"),
        patterns=("router", "single_agent", "workflow"),
        symptom="拿通用意图模型替换领域路由，holdout 只有 70.8%；「招行/工行」简称不识别、"
                "跨行比较标的顺序错；多轮追问「换成拨备覆盖率」却丢了上一轮的 2023A。",
        root_cause="标签空间不对（通用 7 类 ≠ 领域 12 类）；把「小模型」当可迁移资产却不重训；"
                   "规则兜底与模型路由两套口径；上下文只继承标的与指标，不继承期间/身份/否定实体。",
        fix=("先在领域内定义 taxonomy：提示词、JSON schema、解析器、训练与评测共用同一份定义",
             "用它重训或至少重评小模型；规则只做安全边界和低置信兜底，置信阈值可配置",
             "多轮上下文显式继承 期间 / 标的 / 指标 / 身份 / 否定实体，逐轮写回归用例（值+页码+期间全对）",
             "简称、别名、标的出现顺序放进同一份实体表，路由与校验共用"),
        verify="意图逐字段全对率（不只看 action）；多轮轮级通过率；边界/未登记/更正轮全部通过。",
        trap="只看顶层 action 准确率会掩盖字段错误——意图评测要逐字段比对。",
    ),
    Lesson(
        key="multi_agent_timeout",
        title="多智能体子任务收口失败与超时",
        source="衡鉴·金析小浣熊专家团真机实测（最高档多子任务长期「执行中」被人工停止，降档 11 秒出结果）",
        layer="架构", priority="P1",
        keywords=("超时", "收口", "执行中", "卡住", "死循环", "不收敛", "子任务", "timeout", "hang"),
        domains=("research_analysis", "finance_verify", "ops_automation"),
        patterns=("supervisor", "hierarchical", "debate"),
        symptom="多专家子任务长时间停在「执行中」，没有中间产物，只能人工停掉；或者补充调用无限循环。",
        root_cause="任务图没有时限、重试上限与预算上限；主控没有降级/兜底汇总；超时状态没有补偿。",
        fix=("每个任务包设截止时间、最大重试一次、材料/计算预算；超预算返回部分结果 + 未完成项 + 人工决策",
             "主控必须有降级路径与兜底汇总（例如降档后 11 秒给三句话结论），不允许静默挂起",
             "状态机 + 补偿：超时/失败节点可重跑、可回退，保留已完成节点产物",
             "无差别调用全部专家要禁止：按「必需 / 条件需要 / 不需要」标记并在任务图写明不调用理由"),
        verify="超时率；部分结果返回率；降级后仍可供人工决策的比例；平均收口时长。",
        trap="把「多派几个专家」当作提高质量的默认手段——先证明单入口/单链路做不到再加人。",
    ),
    Lesson(
        key="human_gate",
        title="模型的发布权与人工闸门",
        source="衡鉴·产业研究专家团（人工定稿：模型没有发布权；采纳/修改/退回全留痕）",
        layer="业务", priority="P1",
        keywords=("人工复核", "采纳", "退回", "发布", "归档", "定稿", "审核", "闸门"),
        domains=("finance_verify", "legal_review", "healthcare_triage", "research_analysis"),
        patterns=("workflow", "supervisor", "single_agent"),
        symptom="模型直接给出对外结论；研究员改了却不知道影响了哪些结论；退回后没有局部重跑。",
        root_cause="没有把「模型是建议者、人是定稿者」写进流程与状态机；修改与退回没有版本与重核机制。",
        fix=("界面按「看结论 → 点证据 → 回原文 → 看专家意见 → 采纳/修改/退回」组织",
             "每次人工动作记录 review_id、操作者、时间、动作、原因、前后版本",
             "修改后重新校验受影响的事实与引用；退回创建局部补调任务并标记依赖结论待更新",
             "未经人工确认不得标记对外定稿或归档"),
        verify="采纳/修改/退回全留痕；退回能生成补调任务；修改后受影响主张重核覆盖率 100%。",
        trap="闸门别做成一个点一下就过的按钮——要让人能看见前后差异与它触发了什么。",
    ),
    Lesson(
        key="progressive_disclosure",
        title="把底稿直接当回答：小白看不懂、专家懒得核",
        source="衡鉴·金析产品观（第一屏人话结论 → 第二层条款表 → 第三层机器行）",
        layer="产品", priority="P1",
        keywords=("输出太长", "看不懂", "小白", "术语", "底稿", "机器行", "渐进披露", "第一屏"),
        domains=("finance_verify", "knowledge_qa", "legal_review", "healthcare_triage"),
        patterns=("workflow", "rag_qa", "supervisor", "single_agent"),
        symptom="回答把内部底稿和机器行直接倒给用户；专业术语无解释；数字没有页码；非专业读者第一段就放弃。",
        root_cause="只按实现者视角组织输出，没有按「小白 / 专业读者 / 管理者 / 评委」分层验收。",
        fix=("渐进披露三层：第一屏人话结论（到期状态/收益与成本/边界）→ 第二层逐条依据表 → "
             "第三层才是机器行与调试信息",
             "术语首次出现口语解释；每个数字带页码或来源；无依据时明说",
             "发布前按六类读者逐类自检：小白能否读懂第一段、专业能否按页码核对、评委 30 秒能否看懂价值"),
        verify="小白 30 秒能复述结论；专业读者能按页码核对；首屏时延在预算内。",
        trap="为了「显得专业」堆机器行，反而让所有人都不信。",
    ),
    Lesson(
        key="doc_impl_drift",
        title="文档口径与实现漂移",
        source="衡鉴·金析 SKILL.md（写 8 家银行 9 份，实际 5 家 9 份）+ A-Lang 社区封闭测试 F3",
        layer="产品", priority="P2",
        keywords=("文档", "口径不一致", "README", "SKILL.md", "说明", "版本漂移", "文档不一致"),
        domains=("general", "finance_verify", "ops_automation"),
        patterns=("workflow", "single_agent", "supervisor"),
        symptom="说明文档写的数量/能力/版本与实际交付物对不上；评审一核对就露馅。",
        root_cause="文档里的数字手写维护，没有与运行产物自动校验；发版检查漏掉文档。",
        fix=("文档里的统计数字（文件数、条数、版本、支持数量）由脚本从实际产物生成或校验",
             "发版门禁加一项：文档声明 vs 实际目录/清单 diff 必须为 0",
             "改数据必须同步改文档与基准（评测记录里单列「文档口径」项）"),
        verify="文档声明 vs 运行目录自动 diff 为 0；发版 smoke 覆盖文档声明项。",
        trap="别在文档里写无法复跑的数字——它会比 bug 更伤信任。",
    ),
    Lesson(
        key="eval_gaming",
        title="自评口径夸大：把基线为 0 写成优化成果",
        source="衡鉴·金析自测评测记录 §五「怎么读这几个指标（防吹牛版）」",
        layer="评测", priority="P2",
        keywords=("自评", "口径", "样本量", "准确率很高", "吹牛", "美化", "满意度"),
        domains=("general",),
        patterns=("workflow", "single_agent", "supervisor", "rag_qa"),
        symptom="报告只报一个漂亮分数，不写样本量与口径；把本来基线就是 0 的指标写成「优化后下降」；"
                "把工程自测写成用户满意度。",
        root_cause="指标定义藏在实现里，缺少基线对照与失败明细，无法复现。",
        fix=("每个数字带口径、样本量、基线；结论能追到失败明细",
             "架构约束做成可复跑红线基准（改坏立刻从 0 变正），而不是一次性截图",
             "明确写「这不是什么」：工程自测不是真人满意度，不是裸模型对照",
             "延迟类指标同机双跑给区间（如 P50 2945–3128ms），不报单点绝对值当承诺"),
        verify="基线/改后双跑可复现；每个提升都能对上具体缺陷修复；复跑对错类指标完全一致。",
        trap="自评基准只测自己方便测的维度，会把真正的短板（如多轮/长尾）藏起来。",
    ),
    Lesson(
        key="single_entry_first",
        title="核验类任务先单入口，别一上来专家团",
        source="衡鉴·金析单入口真机实测（13 页季报单轮返回；专家团最高档多子任务卡住）",
        layer="架构", priority="P2",
        keywords=("专家团", "多智能体", "单入口", "单轮", "核验", "要不要多智能体", "过度设计"),
        domains=("finance_verify", "customer_service", "knowledge_qa"),
        patterns=("workflow", "single_agent", "supervisor"),
        symptom="13 页单期核验完全能单入口单轮做完，却先搭 4 个专家 + 主管；结果 28 积分换来三句话，"
                "还卡在两个子任务上。",
        root_cause="把「多智能体」当成能力上限而不是成本项；没先验证单条链路能否交付价值。",
        fix=("先跑单入口/单链路基线（同一评测集记通过率、耗时、成本），证明不够再升级",
             "只有「跨专业、需独立视角交叉复核、单专家有盲区」时才拆专家；步骤固定用工作流，知识多用 RAG",
             "升级后必须和单链路基线对比净增益，不只是看「看起来更热闹」"),
        verify="相对单入口基线的净增益（通过率/覆盖维度）> 成本与时延增量；否则不升级。",
        trap="专家团不是质量保证——没有职责区分度与审计，只是更贵的复读机。",
    ),
    Lesson(
        key="eval_sets_and_honesty",
        title="缺数据/未登记要当一等公民：诚实比多答更重要",
        source="衡鉴·金析数值评测（未登记指标要求 rc=0、出现「未登记」且不得给任何已核事实行）",
        layer="产品", priority="P2",
        keywords=("拒答", "未登记", "缺数据", "诚实", "不知道", "边界", "拒答率"),
        domains=("finance_verify", "knowledge_qa", "healthcare_triage", "legal_review"),
        patterns=("workflow", "rag_qa", "single_agent", "router"),
        symptom="没有数据也硬答；查不到就换别的公司/别的年份顶上；用户无法区分「有依据」与「猜的」。",
        root_cause="以「回答率」为唯一优化目标，没有把缺口/拒答/转人工作为正向能力来评测。",
        fix=("未登记/无依据必须是结构化结果（拒答、标 [U]、转人工），并且不得出现任何已核事实行",
             "把拒答正确率、缺口诚实度写进评测集与上线红线，而不只测能答的题",
             "边界问法（荐股/交易指令/越域医疗）走独立拒答通道，不调用主模型"),
        verify="缺口/拒答题拒答正确率；已答题目无来源数字率 0；不误伤正常问法。",
        trap="把拒答做成关键词硬拦会误杀（如「帮我买」碰到理财条款），边界规则要有护栏与回归样本。",
    ),
    Lesson(
        key="org_role_boundary_not_enforced",
        title="组织角色边界只靠提示词：越权与串岗被通过率掩盖",
        source="TeamBench（arXiv:2605.07073）：仅提示词约束时 Verifier 试图改 Executor 代码的情况是沙箱隔离的 3.6 倍",
        layer="架构", priority="P1",
        keywords=("角色边界", "越权", "串岗", "提示词隔离", "权限隔离", "角色隔离", "改代码",
                  "role separation", "unauthorized", "verifier 改"),
        domains=("research_analysis", "finance_verify", "coding_assistant", "ops_automation", "general"),
        patterns=("supervisor", "debate", "hierarchical"),
        symptom="团队最终通过率看起来正常，但验证者替执行者改代码、专家互相代答；一旦把角色放到独立沙箱/权限层，"
                "这些路径才暴露出来，说明之前的「通过」有角色越权或职责串岗的成分。",
        root_cause="角色分离只写在提示词或评分表里，没有在工具白名单、文件系统、网络与审批权限上强制隔离；"
                   "评测只看最终通过率，不看谁调用了什么工具、改了哪些文件、是否越权。",
        fix=("把职责边界下沉到权限层：读需求、改工作区、评审认证分开授权；每个角色最小权限、工具白名单、写操作审计",
             "验证者在独立只读环境看执行证据，不允许替执行者改文件；越权尝试记为违规并进入报告，不只是重试",
             "在 trace 里记录角色、工具调用、写入路径与授权决定，评测同时看通过率与越权率",
             "用 alang pipeline 与 trace 断言做门禁：角色外写入、工具调用或审批直接判失败"),
        verify="越权写入 = 0；角色外工具调用 = 0；通过率提升不来自越权；验证者误通过率可复算。",
        trap="多加一个 Verifier 角色不等于有独立验证——没有权限隔离时，它可能变成第二个执行者或盖章机。",
    ),
    Lesson(
        key="org_ask_wait_tell",
        title="组织协作三漏：不问、不等、不告知",
        source="Cooperation Bench（arXiv:2612.15271）与 ORGWorld（arXiv:2612.04464）：工具调用都成功，但组织任务仍失败",
        layer="架构", priority="P1",
        keywords=("不问", "不等", "不告知", "not ask", "not wait", "not tell", "没问同事", "没等回复",
                  "没通知", "信息不对称", "审批未完成", "等待回复", "通知同事", "审批"),
        domains=("research_analysis", "finance_verify", "customer_service", "ops_automation", "general"),
        patterns=("supervisor", "hierarchical", "plan_execute", "workflow"),
        symptom="工具调用成功率很高，但 Agent 没有向掌握隐藏信息的人询问、审批或回复还没到就继续执行、结果和状态变化没通知受影响的人；"
                "局部动作正确，组织层面的承诺、依赖与状态却错了。",
        root_cause="评测只看工具返回和最终文本，不追踪跨角色信息流；任务包缺少 ask / wait / tell 协议、等待状态与超时；"
                   "动态环境里同事会改状态、回复会延迟，但这些没有在 trace 和断言里建模。",
        fix=("任务包附三张清单：缺失信息找谁问（ask）、哪些审批或回复必须等待（wait）、结果变化通知谁（tell）",
             "把等待建模为显式挂起、超时和重试状态；未收到回复不能当作同意或成功",
             "写操作与对外承诺写入事件日志；受影响方的通知覆盖率与确认回执纳入断言",
             "在动态环境做回归：新信息到来后重新规划，保留旧承诺冲突记录，用 alang observe 检查停留/等待/通知 span"),
        verify="缺失信息主动询问率；审批与回复等待合规率；受影响方通知覆盖率；越权承诺与重复操作 = 0。",
        trap="工具调用成功率不等于工作完成——真实组织任务里最难的常常是人、权限、动态状态和等待。",
    ),
    Lesson(
        key="team_net_gain_and_expert_dilution",
        title="多智能体不自动更强：专家意见会被平均稀释",
        source="TeamBench（arXiv:2605.07073）与 Multi-Agent Teams Hold Experts Back（ICML 2026，arXiv:2602.01011）",
        layer="架构", priority="P1",
        keywords=("多智能体不一定更好", "团队净增益", "平均意见", "折中", "专家被稀释", "expertise dilution",
                  "solo baseline", "单体更强", "多专家没用", "负增益", "团队规模"),
        domains=("research_analysis", "finance_verify", "coding_assistant", "general"),
        patterns=("supervisor", "debate", "hierarchical"),
        symptom="把任务拆给多个 Agent 后调用与延迟翻倍，结果却被折中成平庸共识；单智能体本来就强的任务，"
                "团队反而更差，专家判断被非专家意见平均掉。",
        root_cause="没有先测单智能体基线；讨论/汇总机制默认按人数平均或投票，专家与非专家同权；"
                   "没有做角色消融，无法证明新增角色不可替代。",
        fix=("先跑 solo 基线：同一评测集同时记任务结果、成本、延迟、越权率；只有团队净增益稳定为正才上线",
             "按专长分配决策权：专家主张附证据权重，冲突显式保留并升级，不做无差别投票或折中",
             "对每个角色做消融（去掉 Verifier/Planner/某专家），证明其不可替代而不是只增加调用次数",
             "记录团队规模与权重，监控 expertise dilution；没有正增益就回退单智能体或确定性工作流"),
        verify="team − solo 净增益；专家输出重复覆盖率；角色消融后的性能变化；成本与时延增量；冲突保留率。",
        trap="把多智能体当质量按钮必然误判：团队只在单 Agent 明显吃力且角色提供不可替代能力时才有价值。",
    ),
    Lesson(
        key="verifier_rubber_stamp",
        title="LLM 验证者不是确定性门禁：49% 误通过",
        source="TeamBench（arXiv:2605.07073）：LLM Verifier 通过了 49% 未通过确定性评分器的提交，去掉验证者反而提升平均 partial score",
        layer="评测", priority="P0",
        keywords=("验证者", "verifier", "误通过", "盖章", "rubber stamp", "确定性评分器", "grader",
                  "自评通过", "复核通过", "已检查"),
        domains=("coding_assistant", "research_analysis", "finance_verify", "general"),
        patterns=("supervisor", "hierarchical", "workflow", "single_agent"),
        symptom="LLM 验证者给出看似专业的通过评语，但代码测试、数值复算、格式或引用核验这些确定性检查其实失败；"
                "把验证者撤掉后结果没有变差，说明它只是增加了成本和盖章感。",
        root_cause="让概率模型承担可判定的门禁；验证者与执行者共享上下文或权限；没有把确定性评分器结果作为前置硬条件，"
                   "也没统计误通过率、误拒率和成本收益。",
        fix=("先跑确定性评分器（单元测试、数值复算、schema、引用核验），不过直接拒；LLM verifier 只解释失败原因、给修改建议",
             "Verifier 与 Executor 隔离上下文和权限，只读证据；保存每轮判据与通过/拒绝原因",
             "统计 verifier 误通过率与误拒率：对确定性 grader 正负样本分层校准，禁止 verifier 覆盖确定性失败",
             "用 alang verify 审计断言强度，用 pipeline 门禁把确定性检查放在 LLM 评审之前"),
        verify="确定性门禁先于 LLM 评审；verifier 误通过率下降；去掉 verifier 的消融不再导致提升；真实失败样本被拦截。",
        trap="让同一模型既当运动员又当裁判，会得到看起来很专业的「已复核」假象。",
    ),
    Lesson(
        key="pass_at_1_illusion",
        title="单次高分掩盖重复运行掉链子：只看 pass@1",
        source="τ-bench（ICLR 2025）pass^k；Beyond pass@1（arXiv:2603.29231）；GitHub Copilot harness 评测（2026-06）每配置至少 5 次并以 ±1σ 展示方差",
        layer="评测", priority="P1",
        keywords=("pass@1", "pass^k", "pass_all", "单次通过率", "全次通过率", "重复运行", "抖动",
                  "flaky", "稳定性", "时好时坏", "多跑几次", "一次过"),
        domains=("research_analysis", "finance_verify", "customer_service", "ops_automation", "general"),
        patterns=("single_agent", "workflow", "supervisor", "hierarchical"),
        symptom="跑一次通过率很漂亮，连跑三次时同一批题时过时不过；上线后用户偶尔遇到答错，"
                "却很难复现，因为评测只记录了一次。",
        root_cause="把单次 pass@1 当作生产可靠性；没有按题目记录多次尝试；没有区分「全次通过」和「至少一次通过」；"
                   "温度、工具返回和上下文随机性没有被重复测量。",
        fix=("同一题至少重复 3 次，同时报告单次通过率与全次通过率（经验 pass^k）；"
             "连续 k 次全过才算稳，不要只看滚动平均值"),
        verify="单次通过率、全次通过率、抖动题占比同时上报；生产门禁按全次口径验收；抖动题逐条回归。",
        trap="repeat 后只把多次结果平均成一个大分数，会把「偶尔成功」和「稳定成功」混成同一个数。",
    ),
    Lesson(
        key="cheap_unit_price_not_cost_per_success",
        title="只比 token 单价，不算单次成功成本",
        source="AgentFloor（arXiv:2605.00334）cost per passed task；DAREBench（arXiv:2609.06059）；Trustworthy LLM Harnesses（Preprints.org 202610.1366）E[成本]/正确率",
        layer="评测", priority="P1",
        keywords=("成功成本", "cost per success", "单价", "便宜模型", "中端模型", "性价比", "token 单价",
                  "省钱", "零收益", "白花", "贵的模型", "旗舰", "降本"),
        domains=("research_analysis", "finance_verify", "customer_service", "coding_assistant", "general"),
        patterns=("single_agent", "router", "workflow", "supervisor"),
        symptom="小模型单价只有旗舰的十分之一，但失败后要重试、返工或人工兜底；月底算总账没有省多少，"
                "甚至处理失败的调用比成功调用花得更多。",
        root_cause="选型只比较每百万 token 单价和单次分数；没有把错误率、重试次数、失败调用成本计入；"
                   "没有按任务难度和配置（模型+技能+脚手架）测准确率-成本前沿。",
        fix=("统一用「单次成功成本 = 总成本 / 通过次数」比较，并且成本要覆盖失败调用与重试；"
             "成本字段不完整就不参与性价比推荐"),
        verify="同时上报通过率、总成本、单次成功成本、月成本；推荐配置必须过质量门槛后再比成功成本。",
        trap="单价低不等于总成本低；零收益的长执行比早失败更贵。也不要反过来迷信旗舰——很多任务存在明显更省的够用点。",
    ),
    Lesson(
        key="skills_and_scaffold_missing",
        title="只换更大模型，不测技能包与脚手架这个配置",
        source="KDD 2026 Workshop《A Framework for Evaluating Agentic Skills at Scale》；Harness or Model?（arXiv:2609.11987）同模型换脚手架每解一题成本差 1.3–1.6 倍",
        layer="技术", priority="P1",
        keywords=("技能包", "skills", "脚手架", "harness", "工具", "提示词", "同一模型", "换模型",
                  "模型+工具", "配置", "中间模型", "够用"),
        domains=("research_analysis", "finance_verify", "customer_service", "coding_assistant", "general"),
        patterns=("single_agent", "workflow", "supervisor", "router"),
        symptom="一遇错题就说「换个更大的模型」；同一套提示词、工具和技能包没有系统迭代，"
                "结果中端模型一直被旗舰压着打，成本和封号风险都上来。",
        root_cause="把模型当成唯一变量；没有把「模型 + 提示词 + 工具 + 技能包 + 确定性校验」当整体配置；"
                   "没有测技能/脚手架对便宜模型的增益，也没有固定环境做公平对照。",
        fix=("把每个被测对象写成完整配置并固定题集、工具、预算；先给中端模型补技能包、结构化输出、"
             "确定性校验与失败重试，再决定是否升级模型"),
        verify="同一题集比较「裸模型 / 模型+技能 / 模型+技能+校验」；记录通过率、成功成本与延迟，"
               "确认技能带来的增益是否真实且可复现。",
        trap="只换模型不做配置消融，会把脚手架缺陷误判成模型不行；也别拿旗舰+技能对比中端裸跑，比较不公平。",
    ),
    Lesson(
        key="router_without_validator",
        title="没有可靠失败判定就做升级路由：省钱只存在纸面",
        source="CRE-Router（arXiv:2606.27457v3）与 RouteNLP（arXiv:2604.23577v1）：升级依赖质量估计/校验信号",
        layer="架构", priority="P1",
        keywords=("模型路由", "升级路由", "路由", "升级", "回退", "兜底", "低置信", "校验器", "确定性校验",
                  "cascade", "router", "便宜模型先走", "失败再换"),
        domains=("research_analysis", "finance_verify", "customer_service", "coding_assistant", "general"),
        patterns=("router", "supervisor", "workflow", "hierarchical"),
        symptom="设想「便宜模型先答，答不好再升级旗舰」；但没有可靠信号知道什么时候答不好，"
                "结果小模型 confidently wrong，错误直接被发给用户，或者所有题都升级导致没有省。",
        root_cause="把路由当成静态 if/else；缺少可机器判定的失败信号（单元测试、schema、数值复算、引用核验）；"
                   "信任 LLM 自评或相似度作为唯一升级条件。",
        fix=("先给廉价路径配确定性校验（schema/测试/复算/引用支持），只有校验失败或低置信才升级；"
             "同时统计升级率、误放行率与成功成本，不把「路由预览」当成已上线收益"),
        verify="在影子流量或回放集上测量：升级率、最终通过率、单次成功成本、误放行率；"
               "没有可靠失败信号就不要启用自动路由。",
        trap="路由的收益上限取决于失败能否被识别；校验器不可靠时，最坏情况是又贵又错。",
    ),
    Lesson(
        key="mean_hides_tail_latency",
        title="平均分与均值掩盖尾延迟：P50 很快、P95 超标仍被当健康",
        source="A-Lang Pulse 真实 trace（2026-12-20，qwen-plus 24 次调用）：P50 772ms 但 P95 8023ms，超 6000ms 目标；SRE 尾延迟与 SLO 实践",
        layer="评测", priority="P1",
        keywords=("延迟", "尾延迟", "P95", "P99", "SLO", "平均延迟", "均值", "慢", "响应时间", "latency"),
        domains=("research_analysis", "finance_verify", "customer_service", "coding_assistant", "general"),
        patterns=("single_agent", "workflow", "router", "supervisor"),
        symptom="看板只报平均延迟/平均分，看起来一切正常；但真实用户每隔几十次就遇到 5–8 秒卡顿，投诉集中在少数需要多步推理或计算的题。",
        root_cause="用均值掩盖长尾；没有把 trace 按题目标签/工具调用拆开看；算术/检索等确定性步骤让模型心算，导致少数请求拖垮 P95；门禁只看总分不看 SLO。",
        fix=("延迟同时报 P50/P90/P95/P99，并按题目/环节拆解",
             "给 P95 设明确 SLO 并用 --gate 阻断放行",
             "最慢题/环节优先接确定性工具、缓存或路由，而不是让模型继续心算"),
        verify="P95 回到 SLO 内；最慢题/环节有明确去向（接确定性工具、缓存或路由）；修复前后同题集复跑对比 P50/P95 与单次成功成本。",
        trap="只优化平均延迟会把资源花在已经很快的 80% 请求上；尾延迟通常来自少数题/工具，先定位再动手。",
    ),
    Lesson(
        key="observability_swallows_error",
        title="埋点把错误吞成 OK、成本没写进 span：链路‘假健康’",
        source="A-Lang Agent.ask 埋点缺陷（2026-12-20 修复）：捕获为 Answer(ERROR) 的异常仍记 OK；usage 的 token/cost 未写 span，observe 成本覆盖为 0",
        layer="技术", priority="P1",
        keywords=("可观测性", "trace", "埋点", "span", "假健康", "错误率 0", "成本覆盖", "tokens", "status", "observe"),
        domains=("research_analysis", "finance_verify", "customer_service", "coding_assistant", "general"),
        patterns=("single_agent", "workflow", "supervisor", "hierarchical"),
        symptom="trace 看板错误率为 0、成本为 0，像一切正常；实际上后端异常被上层 try/except 转成业务错误对象，span 没有标 ERROR；模型调用花了钱却没有记在步骤上。",
        root_cause="用上下文管理器包住会吞异常的代码，异常在内层被转成普通返回值；span 属性只记延迟不记 status/token/cost/model；没有用失败后端做埋点回归测试。",
        fix=("除错误对象/非空 error 必须显式标 ERROR 外，任何被上层捕获的业务错误也不能让 span 保持 OK",
             "在模型/检索 span 写 prompt_tokens/completion_tokens/total_tokens/cost/model（缺字段不猜 0）",
             "用会抛异常的后端写集成测试，断言 observe 能看到 100% 错误与成本覆盖"),
        verify="故意注入后端异常后 observe.trace_error_rate=100% 且 status=failing；正常调用的成本覆盖=100%、by_model 能按模型聚合；trace 能定位慢/错/钱三步。",
        trap="埋点评分高不等于链路健康：字段齐了但状态永远 OK，只会让看板更自信地骗人。",
    ),
    Lesson(
        key="unmeasured_scored_as_perfect",
        title="没测的维度被当满分：安全/满意度没证据却拿高分",
        source="A-Lang Pulse（2026-12-20）‘没测就是没测’口径；安全审计‘未发现问题≠安全’与 LLM 安全评测实践",
        layer="评测", priority="P1",
        keywords=("没测", "未测", "满分", "覆盖率", "安全评测", "满意度", "放行", "coverage", "证据不足", "自评"),
        domains=("research_analysis", "finance_verify", "customer_service", "coding_assistant", "general"),
        patterns=("single_agent", "workflow", "supervisor", "hierarchical"),
        symptom="上线体检表六项全绿：没有安全评测写「无风险」，没有用户反馈写「满意度 100%」，缺 trace 就按满分算；综合分很漂亮但一问细节全是空白。",
        root_cause="把缺失数据当 0 或当满分；没有 measured/coverage 字段；安全只做静态清单自评而不要求拒答案例；小样本好评不做置信下界。",
        fix=("缺证据维度标未测、score=null，总分只按已测权重归一且披露覆盖率；覆盖率<100% 不放行",
             "缺安全评测时安全分封顶，满意度用 Wilson 95% 下界",
             "P0 硬伤一票否决：明文密钥、未脱敏 PII、副作用工具无审批、运行错误率≥20%"),
        verify="只传 trace 时其余五维 measured=false、score=null 且状态为 insufficient_evidence；去掉安全评测后安全分≤55 且不 ready；3 条 5 星反馈不会得到满意度满分。",
        trap="把‘没测’算成满分比不测更危险：它会把未知风险包装成已验收；但也不要把没测直接记 0 分，否则会掩盖真实短板。",
    ),
    Lesson(
        key="secrets_pii_in_logs",
        title="密钥与原始输入落进清单/trace：可观测性变成泄露面",
        source="OWASP LLM Top 10（敏感信息泄露）与 A-Lang Pulse 安全扫描（2026-12-20）：清单明文密钥、trace 手机号/身份证/邮箱扫描与不回显原则",
        layer="技术", priority="P0",
        keywords=("密钥", "api key", "明文", "PII", "手机号", "身份证", "邮箱", "脱敏", "日志", "trace", "安全扫描", "泄露"),
        domains=("research_analysis", "finance_verify", "customer_service", "coding_assistant", "general"),
        patterns=("single_agent", "workflow", "supervisor", "hierarchical", "rag_qa"),
        symptom="配置清单里直接写 api_key；trace 的 attributes 存了用户原始问题、手机号、身份证或邮箱并原样落盘；出事后日志包变成泄露包，安全报告里还写着‘未发现明文密钥’。",
        root_cause="密钥没有环境变量/密钥管理引用；日志为了排错全量记录输入输出；没有落盘前 PII 扫描与脱敏；静态扫描只查代码不查清单与 trace。",
        fix=("配置只允许 key_env 引用，提交前扫描 api_key/secret/password/token 与 sk-/AKIA 形态并轮换已泄露密钥",
             "trace 落盘前对手机号/身份证/邮箱脱敏，只留哈希/长度",
             "pulse 把明文密钥与未脱敏 PII 设为 P0 硬伤，且报告扫描只报字段路径、绝不回显原值"),
        verify="清单扫描 0 命中且 key_env 不误报；注入手机号/身份证/邮箱的 trace 被 P0 拦截；报告 JSON/Markdown 中搜不到原值；已有日志完成脱敏或清理。",
        trap="‘日志只在内网’不是理由：排错包、截图、外包和备份都会扩散；安全扫描命中时不要只写警告，要阻断并轮换。",
    ),
)

LESSON_INDEX: dict[str, Lesson] = {x.key: x for x in LESSONS}

RULE_MODEL_LAYERS: tuple[RuleLayer, ...] = (
    RuleLayer("safety", "安全边界与合规红线", "规则/代码", "什么绝对不能做？",
              ("越界拒答（荐股/交易指令/越域医疗）", "工具白名单与权限", "脱敏与隐私", "禁词/红线"),
              "把业务判断伪装成安全规则"),
    RuleLayer("computation", "确定性计算与事实取数", "工具/代码", "数算得对不对？原文有没有？",
              ("金额加总与 Decimal 复算", "按报告期覆写口径", "页码/原文锚点校验", "期间/单位一致性"),
              "让模型心算，或让规则猜结论"),
    RuleLayer("judgment", "领域理解与综合判断", "模型", "用户想做什么？该怎么判断？",
              ("意图理解与歧义澄清", "多源冲突分析", "情景推演与比较", "按 rubric/清单判断并给依据"),
              "用 regex 枚举所有问法，把模型思考路径写死"),
    RuleLayer("verification", "校验与审计", "代码+审计", "结论站不站得住？",
              ("引用是否逐字在原文", "无来源数字率红线", "越界字段检查", "重复/冲突/遗漏检测"),
              "只让模型自己说「我检查过了」"),
    RuleLayer("presentation", "组织表达与产品呈现", "模型+模板", "怎么让人看懂、敢用？",
              ("按核验卡组织人话", "渐进披露三层", "无依据时明说", "术语口语解释"),
              "把底稿/机器行直接倒给用户"),
)


def _hits(text_low: str, lesson: Lesson) -> list[str]:
    return [w for w in lesson.keywords if w.lower() in text_low]


def _lesson_match_reason(lesson: Lesson, text_low: str, profile_domain: str,
                         profile_pattern: str) -> tuple[str, int, list[str]]:
    hits = _hits(text_low, lesson)
    if hits:
        return "命中症状词：%s" % " / ".join(hits[:3]), 3, hits
    if profile_domain and profile_domain in lesson.domains:
        return "同领域高发：%s" % profile_domain, 2, []
    if profile_pattern and profile_pattern in lesson.patterns:
        return "同架构相关：%s" % profile_pattern, 1, []
    return "", 0, []


def match_lessons(profile: Any, *, limit: int = 6) -> list[dict[str, Any]]:
    """按「症状词命中(3) > 同领域高发(2) > 同架构相关(1)」匹配真实踩坑案例。

    profile 可以是 SystemProfile 或 mapping（读取 domain / pattern / purpose /
    description / symptoms）。返回 list[dict]，含 lesson 字段 + reason + weight + hits。
    """
    if isinstance(profile, Mapping):
        get = lambda k, d="": profile.get(k, d)  # noqa: E731
        domain = str(get("domain", "general"))
        pattern = str(get("pattern", "") or "")
        text = " ".join([str(get("purpose", "")), str(get("description", "")),
                         " ".join(str(x) for x in (profile.get("symptoms") or []))])
    else:
        domain = str(getattr(profile, "domain", "general"))
        pattern = str(getattr(profile, "pattern", "") or "")
        text = " ".join([str(getattr(profile, "purpose", "")),
                         str(getattr(profile, "description", "")),
                         " ".join(str(x) for x in (getattr(profile, "symptoms", ()) or ()))])
    text_low = text.lower()
    rows: list[tuple[int, int, dict[str, Any]]] = []
    for i, lesson in enumerate(LESSONS):
        reason, weight, hits = _lesson_match_reason(lesson, text_low, domain, pattern)
        if not weight:
            continue
        rows.append((-weight, i, {"lesson": lesson.key, "title": lesson.title,
                                  "source": lesson.source, "layer": lesson.layer,
                                  "priority": lesson.priority, "reason": reason,
                                  "weight": weight, "hits": hits,
                                  "symptom": lesson.symptom, "root_cause": lesson.root_cause,
                                  "fix": list(lesson.fix), "verify": lesson.verify,
                                  "trap": lesson.trap}))
    rows.sort(key=lambda r: (r[0], r[1]))
    return [r[2] for r in rows[:max(0, int(limit))]]


def list_lessons() -> list[dict[str, Any]]:
    return [{"key": x.key, "title": x.title, "source": x.source, "layer": x.layer,
             "priority": x.priority, "keywords": list(x.keywords)} for x in LESSONS]


def list_rule_layers() -> list[dict[str, Any]]:
    return [{"key": x.key, "name": x.name, "owner": x.owner, "question": x.question,
             "examples": list(x.examples), "anti_pattern": x.anti_pattern}
            for x in RULE_MODEL_LAYERS]


def get_lesson(key: str) -> Lesson:
    if key not in LESSON_INDEX:
        raise KeyError("未知踩坑案例 %r（可选：%s）" % (key, " / ".join(LESSON_INDEX)))
    return LESSON_INDEX[key]