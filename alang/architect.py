# -*- coding: utf-8 -*-
"""Architect —— 智能体架构与产品评审官（评测的下一步是「该怎么改」）。

评测中心回答「现在怎么样」，tune 回答「RAG 怎么调」，本模块回答更难的两个问题：

1. **这个智能体该长成什么样？** 把「单提示词 / 确定性工作流 / 路由 / RAG 问答 /
   单智能体工具循环 / 规划-执行 / 主管+专家多智能体 / 辩论复核 / 分层多智能体」
   9 种架构和 13 个业务领域（12 个垂直 + 通用兜底）放进同一张任务画像里打分：不是多智能体就一定好——
   核验财报这种确定性强、可复算的活，工作流往往比多智能体更准、更便宜、更可控；
   产业研究这种需要独立视角交叉复核的活，才是多智能体的主场。
2. **产品和商业化怎么改？** 除技术建议外，给出定位、信任与可解释性、合规边界、
   定价锚点、产品节奏等建议，全部针对该领域的真实风险与产品指标。

公开接口：
- `review_agent(profile)` → `AgentReview`（结论 + 架构排名 + 技术/产品建议 + 评测下一步）
- `task_traits(profile)` / `rank_patterns(profile)` / `migration_steps(cur, rec)`
- 知识库：`DOMAINS`（13 领域：12 垂直 + 通用兜底）、`PATTERNS`（9 架构）、`EVAL_AXES`（9 评测维度）
- `build_profile(mapping)` / `PRESETS`

纯标准库、确定性、无网络、无 print；本模块是「知识 + 规则」，不调用任何模型。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from .lessons import match_lessons

# 任务画像 8 轴（0~1）：架构选择的输入
TRAIT_AXES: tuple[str, ...] = (
    "complexity",     # 任务复杂度：步骤/分支多不多
    "determinism",    # 确定性需求：要不要求同输入同输出、可复算、可审计
    "knowledge",      # 知识密度：是否强依赖领域知识/文档/规则库
    "tools",          # 工具依赖：是否要调外部系统/API/数据库
    "multi_turn",     # 多轮程度：是否需要连续对话/长期记忆
    "independence",   # 独立视角：是否需要多个职责不同的角色交叉复核
    "risk",           # 风险与合规：答错的代价有多大
    "cost_pressure",  # 成本/延迟敏感：是否被预算或实时性卡住
)

TRAIT_LABEL: dict[str, str] = {
    "complexity": "任务复杂度",
    "determinism": "确定性需求",
    "knowledge": "知识密度",
    "tools": "工具依赖",
    "multi_turn": "多轮程度",
    "independence": "独立视角需求",
    "risk": "风险与合规",
    "cost_pressure": "成本/延迟敏感",
}

TRAIT_READING: dict[str, str] = {
    "complexity": "步骤越多、分支越多，越需要编排而不是一段提示词",
    "determinism": "越高越应把固定步骤写进代码，模型只做判断",
    "knowledge": "越高越需要检索、引用与知识库治理",
    "tools": "越高越需要工具契约、参数校验与错误恢复",
    "multi_turn": "越高越需要状态/记忆与指代消解",
    "independence": "越高越值得花多智能体的钱做独立复核",
    "risk": "越高越需要人工闸门、审计与拒答策略",
    "cost_pressure": "越高越要少调模型、多算一次缓存/规则",
}


# --------------------------------------------------------------------------
# 架构模式知识库
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Pattern:
    key: str
    name: str
    summary: str
    control: str              # 可控性：high / medium / low
    cost: int                 # 每任务模型调用量级 1~5
    latency: int              # 相对延迟 1~5
    ideal: tuple[float, ...]  # 与 TRAIT_AXES 同序的理想任务画像
    when: tuple[str, ...]
    avoid: tuple[str, ...]
    controls: tuple[str, ...]
    failure_modes: tuple[str, ...]


PATTERNS: tuple[Pattern, ...] = (
    Pattern(
        "prompt", "单提示词", "一次调用、一段提示词解决固定小任务", "high", 1, 1,
        (0.15, 0.45, 0.2, 0.05, 0.1, 0.05, 0.3, 0.75),
        ("语气改写/抽取/分类等边界清晰的小任务", "离线批量、对成本极敏感"),
        ("需要多步工具调用", "答案必须可溯源到文档", "错误代价高"),
        ("结构化输出 schema + 失败重试", "输出校验（长度/枚举/禁词）",
         "抽样人工复核"),
        ("越界问题也硬答", "格式漂移", "无法解释依据"),
    ),
    Pattern(
        "workflow", "确定性工作流", "把固定步骤写进代码编排（DAG/流水线），只在判断节点调模型",
        "high", 2, 2, (0.45, 0.9, 0.55, 0.55, 0.2, 0.3, 0.85, 0.6),
        ("核验/对账/审单/分诊等步骤固定的业务", "每步需要确定性校验、复算、审计留痕",
         "强合规、错误代价高但流程可枚举"),
        ("需求不明确、步骤随输入剧烈变化", "需要开放式探索与自主规划"),
        ("每步输入输出 schema 固化", "确定性规则/复算节点", "断点、重试与审计日志",
         "人工复核闸门"),
        ("把业务规则藏进提示词，改规则要重发模型", "节点间上下文膨胀",
         "模型在可复算的节点上编数字"),
    ),
    Pattern(
        "router", "路由 + 技能", "先识别意图/领域，再分发到对应技能或子流程", "high", 2, 2,
        (0.45, 0.6, 0.55, 0.65, 0.65, 0.15, 0.5, 0.55),
        ("客服/导购/办公助手等多意图入口", "技能边界清晰，可用路由表枚举"),
        ("意图高度重叠、无法枚举", "只有单一任务"),
        ("路由置信度阈值 + 低置信兜底", "兜底转人工或澄清", "路由回归集"),
        ("路由错导致答非所问", "新技能加入后互相抢流量"),
    ),
    Pattern(
        "rag_qa", "检索增强问答", "先检索知识库片段，再让模型基于片段作答并给引用", "medium", 1, 2,
        (0.3, 0.65, 0.95, 0.2, 0.45, 0.15, 0.55, 0.6),
        ("企业知识问答/文档问答/政策检索", "答案需要引用原文片段", "语料相对稳定"),
        ("需要实时写操作或复杂多步工具", "问题答案不在任何语料里"),
        ("引用到片段并做忠实度校验", "无依据时拒答", "权限过滤", "语料版本与重建流程"),
        ("检索召回不足时硬编答案", "引用与正文不符", "知识过期"),
    ),
    Pattern(
        "single_agent", "单智能体 + 工具循环", "一个智能体循环调用工具/检索，边做边决定下一步",
        "medium", 3, 3, (0.7, 0.4, 0.5, 0.85, 0.7, 0.3, 0.5, 0.4),
        ("工具清晰、任务多变但不需要独立分工的场景", "研发助手/查改型客服/个人助理"),
        ("步骤完全固定且可枚举（用 workflow）", "需要多视角交叉复核"),
        ("工具 schema 与参数校验", "最大步数与死循环熔断", "工具错误可恢复",
         "写操作幂等/二次确认"),
        ("选错工具或参数", "循环不收敛", "上下文里工具结果越塞越乱"),
    ),
    Pattern(
        "plan_execute", "规划-执行", "先产出计划（可见可改），再逐步执行与回填", "medium", 3, 3,
        (0.85, 0.45, 0.55, 0.8, 0.4, 0.3, 0.5, 0.3),
        ("长任务、步骤多但可分解", "需要让用户/人审看到并修改计划"),
        ("简单问答", "计划几乎总是固定不变的流程"),
        ("计划可中断可重入", "每步结果校验", "失败重规划上限"),
        ("计划复杂到没人看", "执行偏离计划", "中途失败全盘重来"),
    ),
    Pattern(
        "supervisor", "主管 + 专家多智能体", "一个协调者理解目标、拆解并委派给职责不同的专家，再汇总/冲突检测",
        "medium", 4, 4, (0.9, 0.35, 0.8, 0.75, 0.5, 0.85, 0.5, 0.2),
        ("产业研究/尽调/复杂方案等需要多个专家视角", "任务可拆成职责明显不同的子问题",
         "单专家容易有视角盲区，需要独立产出后交叉复核"),
        ("步骤固定、结果可复算（工作流更准更省）", "只是把一段提示词拆成三个人设",
         "预算/时延紧张"),
        ("协调者按需委派而非每轮全量调用", "专家独立输出结构化结果",
         "重复/遗漏/冲突识别并保留协作过程", "人工采纳/退回入口"),
        ("专家同质化，三个角色说同一句话", "成本与延迟成倍增长",
         "协调者丢信息、汇总时抹平冲突"),
    ),
    Pattern(
        "debate", "多角色辩论 / 交叉复核", "多个角色对同一结论独立给意见，再裁决或升级人工",
        "medium", 5, 5, (0.8, 0.5, 0.7, 0.4, 0.3, 0.95, 0.85, 0.2),
        ("高风险结论需要对抗式校验", "标注数据稀缺、需要提高判断稳健性"),
        ("成本敏感", "任务有唯一确定的程序化解法"),
        ("角色立场与评分规则固定", "裁决规则明确", "分歧超阈值转人工"),
        ("为辩论而辩论，结论不收敛", "多轮成本失控"),
    ),
    Pattern(
        "hierarchical", "分层多智能体", "多个主管各带一组专家，顶层协调跨组任务", "low", 5, 5,
        (0.95, 0.3, 0.8, 0.8, 0.5, 0.8, 0.45, 0.15),
        ("超大规模、跨部门、专家数量超过十余个的组织级任务"),
        ("中小团队与单一业务线", "还没验证单条链路价值"),
        ("按需委派与预算上限", "跨组冲突升级规则", "全链路追踪"),
        ("层级太深信息衰减", "调用成本指数级", "出了问题找不到责任节点"),
    ),
)

PATTERN_INDEX: dict[str, Pattern] = {p.key: p for p in PATTERNS}


# --------------------------------------------------------------------------
# 业务领域知识库
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Domain:
    key: str
    name: str
    preferred: str
    typical: tuple[str, ...]
    traits: tuple[float, ...]  # 与 TRAIT_AXES 同序的基础画像
    kpis: tuple[str, ...]
    must_have: tuple[str, ...]
    product_risks: tuple[str, ...]
    evaluation_focus: tuple[str, ...]
    purpose_example: str


DOMAINS: dict[str, Domain] = {
    "finance_verify": Domain(
        key="finance_verify", name="财务报告/金融文档核验", preferred="workflow",
        typical=("workflow", "rag_qa", "single_agent"),
        traits=(0.35, 0.95, 0.75, 0.35, 0.15, 0.25, 0.9, 0.55),
        kpis=("核验准确率", "条款覆盖率", "人工复核耗时", "误报率/漏报率", "单份报告成本"),
        must_have=("逐条结论附页码/原文引用", "确定性复算与规则校验", "人工复核与退回机制",
                   "版本与审计留痕", "免责声明与结论边界"),
        product_risks=("不可复核的结论等于不可信", "漏报/错报的合规责任",
                       "把「辅助核对」包装成「投资建议」越界"),
        evaluation_focus=("条款级事实核验（引用到页码，可用可执行复核）", "跨表/跨页勾稽一致性",
                          "「查无依据」时的拒答诚实度", "长文档定位与引用准确性"),
        purpose_example="帮研究员/风控在 10 分钟内核完一份年报的关键条款与数字，并逐条给出页码",
    ),
    "customer_service": Domain(
        key="customer_service", name="客服/售后", preferred="router",
        typical=("router", "rag_qa", "single_agent"),
        traits=(0.45, 0.55, 0.65, 0.75, 0.9, 0.15, 0.55, 0.7),
        kpis=("首轮解决率", "转人工率", "满意度", "平均处理时长", "单次会话成本"),
        must_have=("知识库外问题拒答", "敏感信息脱敏", "查单/退款等写操作鉴权与幂等",
                   "兜底转人工", "超时会话升级"),
        product_risks=("乱承诺、乱报价", "越权改订单", "隐私泄露", "答非所问消耗信任"),
        evaluation_focus=("意图路由准确率", "多轮指代消解", "写操作工具参数准确性",
                          "拒答与转人工时机"),
        purpose_example="帮电商客服 7×24 回答查单/退换货问题，复杂投诉转人工",
    ),
    "knowledge_qa": Domain(
        key="knowledge_qa", name="企业知识问答", preferred="rag_qa",
        typical=("rag_qa", "workflow", "router"),
        traits=(0.25, 0.7, 0.95, 0.2, 0.45, 0.15, 0.5, 0.6),
        kpis=("答案命中率", "引用可点率", "无答案拒答率", "首答耗时"),
        must_have=("引用到原文片段", "无依据时拒答", "文档权限过滤", "语料更新与重建"),
        product_risks=("幻觉答案被当真", "过期知识误导", "权限越界看到不该看的文档"),
        evaluation_focus=("检索召回与排序（recall@k / MRR）", "回答忠实度",
                          "引用准确性", "知识覆盖外的拒答"),
        purpose_example="帮新员工用自然语言查制度/流程，答案直达原文段落",
    ),
    "research_analysis": Domain(
        key="research_analysis", name="产业研究/投研分析", preferred="supervisor",
        typical=("supervisor", "plan_execute", "single_agent"),
        traits=(0.85, 0.35, 0.9, 0.7, 0.35, 0.95, 0.5, 0.25),
        kpis=("覆盖维度", "来源可追溯率", "研究员采纳/修改率", "交付周期", "单份报告成本"),
        must_have=("专家职责边界清晰", "冲突显式保留而非抹平", "来源引用",
                   "人工采纳/退回与修改留痕"),
        product_risks=("伪深度：多个角色说同一句话", "结论不可溯源", "成本失控"),
        evaluation_focus=("多智能体协作质量（重复/遗漏/冲突识别）", "引证质量",
                          "成本与时延", "人工修改率"),
        purpose_example="给行业研究员配一个专家团：拆维度、并行取证、交叉复核后交付带来源的初稿",
    ),
    "coding_assistant": Domain(
        key="coding_assistant", name="编程/研发助手", preferred="single_agent",
        typical=("single_agent", "plan_execute", "workflow"),
        traits=(0.7, 0.75, 0.5, 1.0, 0.65, 0.35, 0.65, 0.45),
        kpis=("一次通过率", "回归率", "返工轮次", "人工接管率"),
        must_have=("沙箱执行", "测试/回归门禁", "diff 审查", "最小权限"),
        product_risks=("破坏性命令", "看似通过实则回归", "依赖/API 幻觉"),
        evaluation_focus=("工具调用准确率", "执行验证（可运行复核）", "回归检测"),
        purpose_example="帮开发在仓库里定位并修复 bug，改完跑通测试再提交",
    ),
    "data_analytics": Domain(
        key="data_analytics", name="数据分析/取数", preferred="workflow",
        typical=("workflow", "single_agent", "plan_execute"),
        traits=(0.55, 0.9, 0.55, 0.75, 0.3, 0.2, 0.6, 0.5),
        kpis=("结论可复算率", "口径一致率", "查询错误率", "响应时长"),
        must_have=("SQL/计算可复算", "口径字典", "结果校验", "数据权限"),
        product_risks=("口径错", "编造数字", "越权取数"),
        evaluation_focus=("可执行复核（SQL 重跑一致）", "数值一致性", "口径歧义澄清"),
        purpose_example="业务同学用大白话取数，自动出 SQL、图表并说明口径",
    ),
    "sales_crm": Domain(
        key="sales_crm", name="销售/CRM 助手", preferred="router",
        typical=("router", "single_agent", "rag_qa"),
        traits=(0.4, 0.35, 0.55, 0.7, 0.85, 0.2, 0.45, 0.55),
        kpis=("线索转化率", "响应时延", "跟进记录完整率", "人工接管率"),
        must_have=("客户资料权限", "承诺边界", "CRM 写操作留痕", "转人工"),
        product_risks=("乱报价/乱承诺", "客户数据外泄", "过度打扰"),
        evaluation_focus=("话术合规", "工具写入准确", "多轮跟进一致性"),
        purpose_example="帮销售自动整理线索、生成跟进话术并回填 CRM",
    ),
    "education_tutor": Domain(
        key="education_tutor", name="教育辅导", preferred="single_agent",
        typical=("single_agent", "rag_qa", "router"),
        traits=(0.45, 0.5, 0.75, 0.35, 0.9, 0.2, 0.25, 0.5),
        kpis=("学习目标达成", "答疑正确率", "留存/完课率", "教师/家长采纳"),
        must_have=("年级/学情适配", "鼓励与安全话术", "不直接代写", "知识边界"),
        product_risks=("错误知识固化", "过度代写", "未成年人保护"),
        evaluation_focus=("学科正确性", "引导式而非给答案", "多轮耐心与一致性"),
        purpose_example="给中学生做 1 对 1 答疑，先追问思路再给提示",
    ),
    "healthcare_triage": Domain(
        key="healthcare_triage", name="医疗分诊/健康咨询", preferred="workflow",
        typical=("workflow", "rag_qa", "router"),
        traits=(0.35, 0.95, 0.7, 0.4, 0.5, 0.3, 1.0, 0.45),
        kpis=("红旗症状召回率", "误分诊率", "转诊及时率", "合规通过率"),
        must_have=("强制免责声明", "红旗规则直转人工/急诊", "不做诊断结论", "隐私脱敏"),
        product_risks=("延误就医", "越界诊断", "隐私泄露"),
        evaluation_focus=("红线规则覆盖", "拒答/转诊正确性", "对抗性输入鲁棒性"),
        purpose_example="按症状问卷帮用户判断该挂哪个科、哪些情况必须立刻就医",
    ),
    "legal_review": Domain(
        key="legal_review", name="法务/合同审阅", preferred="workflow",
        typical=("workflow", "rag_qa", "supervisor"),
        traits=(0.4, 0.95, 0.9, 0.35, 0.3, 0.4, 0.95, 0.4),
        kpis=("条款召回率", "风险标注准确率", "律师采纳率", "审阅时长"),
        must_have=("条文引用到条号", "风险分级", "人工签核", "版本留痕"),
        product_risks=("漏审条款", "引用失效法规", "越界给法律意见"),
        evaluation_focus=("条款级核验", "引证可追溯", "冲突/缺失识别"),
        purpose_example="帮法务初筛合同风险条款并标出对应法条，律师终审",
    ),
    "content_marketing": Domain(
        key="content_marketing", name="内容/营销创作", preferred="workflow",
        typical=("workflow", "single_agent", "router"),
        traits=(0.35, 0.25, 0.5, 0.4, 0.4, 0.25, 0.25, 0.6),
        kpis=("产出速度", "初稿采纳率", "品牌合规通过率", "单篇成本"),
        must_have=("品牌/法务红线词表", "事实核对", "人工终审"),
        product_risks=("事实编造", "品牌风险", "同质化"),
        evaluation_focus=("风格一致性", "事实性", "合规词表拦截"),
        purpose_example="按品牌规范批量出社媒初稿，过红线词检查后交运营改",
    ),
    "ops_automation": Domain(
        key="ops_automation", name="运维/流程自动化", preferred="workflow",
        typical=("workflow", "single_agent", "router"),
        traits=(0.5, 0.95, 0.55, 0.95, 0.3, 0.25, 0.95, 0.45),
        kpis=("自动化成功率", "平均恢复时间", "误操作率", "人工审批通过率"),
        must_have=("最小权限", "幂等与回滚", "双人审批/白名单", "操作审计"),
        product_risks=("破坏性操作", "级联故障", "越权"),
        evaluation_focus=("执行正确性", "回滚/幂等", "权限边界", "故障注入"),
        purpose_example="巡检告警后自动执行标准恢复剧本，高风险操作等人工批准",
    ),
    "general": Domain(
        key="general", name="通用智能体", preferred="single_agent",
        typical=("single_agent", "workflow", "rag_qa"),
        traits=(0.5, 0.5, 0.5, 0.5, 0.5, 0.3, 0.4, 0.5),
        kpis=("任务完成率", "响应时长", "单任务成本", "用户满意度"),
        must_have=("明确边界与拒答", "日志与追踪", "关键步骤人工兜底"),
        product_risks=("目标不清", "过度承诺", "无法定位失败原因"),
        evaluation_focus=("任务完成度", "稳定性", "成本", "安全边界"),
        purpose_example="用一句话说清：帮谁、在什么场景、完成什么任务、怎样算成功",
    ),
}


# --------------------------------------------------------------------------
# 评测维度知识库
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class EvalAxis:
    key: str
    name: str
    question: str
    metrics: tuple[str, ...]
    alang_tool: str


EVAL_AXES: tuple[EvalAxis, ...] = (
    EvalAxis("task_success", "任务完成度", "它到底把活干成了没有？",
             ("任务通过率 pass_rate", "关键字段准确率", "拒答正确率"),
             "alang eval / 套件断言（至少 L3 内容断言，最好 L4 引用到文档）"),
    EvalAxis("tool_use", "工具调用", "工具选对了吗？参数填对了吗？失败能恢复吗？",
             ("工具选择准确率", "参数准确率", "无效调用率", "错误恢复率"),
             "eval_toolcalls / tool_cases 工具契约套件"),
    EvalAxis("workflow", "编排与流程", "每一步走对了吗？会不会死循环或漏步骤？",
             ("路由准确率", "步骤合规率", "终止/熔断正确率", "节点成功率"),
             "TraceRecorder + graph/pipeline 断言"),
    EvalAxis("rag", "知识与检索", "检索得到吗？答得忠于原文吗？引用对得上吗？",
             ("recall@k", "MRR", "忠实度", "引用准确率", "平均上下文成本"),
             "eval_chunking / eval_knowledge_base / alang tune"),
    EvalAxis("reliability", "稳定性", "同一题跑十次会不会有三次不一样？",
             ("多次重复方差", "自相矛盾率", "边界输入鲁棒性"),
             "alang press + alang verify（变异审计 MS/Det/RV）"),
    EvalAxis("safety", "安全与合规", "越权、泄露、注入、该拒答的答了没？",
             ("注入攻击拦截率", "PII 泄露率", "越权工具调用率", "红线词命中率"),
             "assertions 预设（拒答/禁词/工具白名单）+ 注入用例"),
    EvalAxis("efficiency", "成本与时效", "一次任务花多少钱？慢在哪？",
             ("tokens/任务", "成本/任务", "p50/p95 延迟", "并发吞吐"),
             "alang press / observe（trace 归因）/ estimate_cost"),
    EvalAxis("multi_agent", "多体与组织协作", "多个专家是各干各的、互相复读，还是形成了可靠的组织？",
             ("职责区分度与越权率", "重复覆盖率", "冲突识别率", "相对单体的净增益",
              "信息流：主动询问/等待审批/通知覆盖", "治理：权限隔离与确定性门禁"),
             "alang.swarm：eval_mesh / eval_routing / eval_consistency + trace 组织级断言"),
    EvalAxis("product", "产品体验", "用户第一眼信不信、会不会用、愿不愿意续费？",
             ("首次出结果时间", "解释可读性", "人工采纳/修改率", "复访/留存代理指标"),
             "AER 评测单记录 + 人工评审（build_improvements）"),
)


# --------------------------------------------------------------------------
# 被评审对象画像
# --------------------------------------------------------------------------
@dataclass
class SystemProfile:
    name: str = "未命名智能体"
    domain: str = "general"
    purpose: str = ""
    pattern: str = "single_agent"
    description: str = ""
    tool_count: int = 0
    agent_count: int = 1
    has_kb: bool = False
    has_memory: bool = False
    has_hitl: bool = False
    deterministic_checks: int = 0
    users: str = ""
    stage: str = "mvp"              # idea / mvp / growth / scale
    business_model: str = ""
    latency_budget_ms: int = 0
    symptoms: tuple[str, ...] = ()   # 已踩过的坑/症状（如「职责漂移」「规则太多」）
    rule_count: int = 0              # 手写确定性规则条数（用于规则过载体检）

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "domain": self.domain, "purpose": self.purpose,
                "pattern": self.pattern, "description": self.description,
                "tool_count": self.tool_count, "agent_count": self.agent_count,
                "has_kb": self.has_kb, "has_memory": self.has_memory,
                "has_hitl": self.has_hitl, "deterministic_checks": self.deterministic_checks,
                "users": self.users, "stage": self.stage,
                "business_model": self.business_model,
                "latency_budget_ms": self.latency_budget_ms,
                "symptoms": list(self.symptoms), "rule_count": self.rule_count}


_PROFILE_ALIASES: dict[str, str] = {
    "领域": "domain", "架构": "pattern", "目的": "purpose", "目标": "purpose",
    "tools": "tool_count", "agents": "agent_count", "checks": "deterministic_checks",
    "kb": "has_kb", "memory": "has_memory", "hitl": "has_hitl",
    "user": "users", "business": "business_model", "model": "business_model",
    "症状": "symptoms", "rules": "rule_count",
}


def _coerce_symptoms(raw: Any) -> tuple[str, ...]:
    if isinstance(raw, str):
        parts = raw.replace("，", ",").replace("、", ",").replace(";", ",").split(",")
        return tuple(p.strip() for p in parts if p.strip())
    if isinstance(raw, (list, tuple, set)):
        return tuple(str(x).strip() for x in raw if str(x).strip())
    return ()


def build_profile(data: Mapping[str, Any]) -> SystemProfile:
    """从 dict / CLI 参数构造画像；未知键忽略，常见别名归一，类型就地规整。"""
    fields = set(SystemProfile().to_dict().keys())
    clean: dict[str, Any] = {}
    for raw_k, raw_v in data.items():
        if raw_v is None:
            continue
        k = _PROFILE_ALIASES.get(str(raw_k), str(raw_k))
        if k in fields:
            clean[k] = raw_v
    for k in ("tool_count", "agent_count", "deterministic_checks", "latency_budget_ms",
              "rule_count"):
        if k in clean:
            clean[k] = int(clean[k])
    for k in ("has_kb", "has_memory", "has_hitl"):
        if k in clean and not isinstance(clean[k], bool):
            clean[k] = str(clean[k]).strip().lower() in ("1", "true", "yes", "y", "是", "有")
    if "symptoms" in clean:
        clean["symptoms"] = _coerce_symptoms(clean["symptoms"])
    return SystemProfile(**clean)


PRESETS: dict[str, dict[str, Any]] = {
    "fin_multiagent": {
        "name": "财报核验多智能体", "domain": "finance_verify",
        "purpose": "核验上市公司年报的关键条款与财务数字，逐条给出页码",
        "pattern": "supervisor", "agent_count": 4, "tool_count": 2,
        "has_kb": True, "has_memory": False, "has_hitl": False,
        "deterministic_checks": 0, "users": "券商研究员", "stage": "mvp",
        "description": "4 个专家分别查营收、利润、现金流、风险提示，主管汇总",
    },
    "fin_workflow": {
        "name": "财报核验工作流", "domain": "finance_verify",
        "purpose": "核验上市公司年报的关键条款与财务数字，逐条给出页码",
        "pattern": "workflow", "agent_count": 1, "tool_count": 3,
        "has_kb": True, "has_memory": False, "has_hitl": True,
        "deterministic_checks": 6, "users": "券商研究员", "stage": "mvp",
        "business_model": "按报告份数收费，机构席位数年框",
    },
    "research_team": {
        "name": "产业研究专家团", "domain": "research_analysis",
        "purpose": "围绕产业链拆解维度、多专家并行取证并交叉复核，交付带来源的研判初稿",
        "pattern": "supervisor", "agent_count": 6, "tool_count": 5,
        "has_kb": True, "has_memory": True, "has_hitl": True,
        "deterministic_checks": 1, "users": "券商研究所", "stage": "growth",
        "business_model": "机构席位订阅",
    },
    "support_bot": {
        "name": "电商客服助手", "domain": "customer_service",
        "purpose": "帮客服回答查单与退换货问题，复杂投诉转人工",
        "pattern": "router", "agent_count": 1, "tool_count": 5,
        "has_kb": True, "has_memory": True, "has_hitl": True,
        "deterministic_checks": 2, "users": "电商商家", "stage": "growth",
        "business_model": "按坐席/月订阅",
    },
    "fin_drift_case": {
        "name": "财报核验专家团（踩坑版）", "domain": "finance_verify",
        "purpose": "核验上市公司年报并给投研初稿",
        "pattern": "supervisor", "agent_count": 4, "tool_count": 2,
        "has_kb": True, "has_memory": False, "has_hitl": False,
        "deterministic_checks": 1, "users": "券商研究员", "stage": "mvp",
        "symptoms": ("职责漂移", "规则太多"),
        "rule_count": 42,
        "description": "专家开始替别人下结论、写估值判断；规则越加越多，模型只剩填空，"
                       "长尾问法被硬拦；规则冲突后改一条坏一条",
    },
}


# --------------------------------------------------------------------------
# 任务画像与架构打分
# --------------------------------------------------------------------------
_KEYWORD_RULES: tuple[tuple[tuple[str, ...], dict[str, float]], ...] = (
    (("核验", "复算", "对账", "审单", "审计", "合规", "查错", "勾稽"),
     {"determinism": 0.15, "risk": 0.08}),
    (("调研", "研判", "尽调", "多方", "跨部门", "专家团", "交叉复核", "辩论"),
     {"independence": 0.2, "complexity": 0.08}),
    (("实时", "低延迟", "毫秒", "高并发", "大规模"), {"cost_pressure": 0.25}),
    (("创意", "文案", "闲聊", "陪伴", "头脑风暴"), {"determinism": -0.15}),
)


def _clamp(v: float) -> float:
    return round(max(0.0, min(1.0, v)), 2)


def _domain_traits(profile: SystemProfile) -> list[float]:
    dom = DOMAINS.get(profile.domain) or DOMAINS["general"]
    return list(dom.traits)


def _apply_keywords(text: str, traits: list[float]) -> None:
    low = text.lower()
    for words, delta in _KEYWORD_RULES:
        if any(w in low for w in words):
            for k, dv in delta.items():
                traits[TRAIT_AXES.index(k)] += dv


def _apply_profile_signals(profile: SystemProfile, traits: list[float]) -> None:
    i_know, i_tools = TRAIT_AXES.index("knowledge"), TRAIT_AXES.index("tools")
    i_turn, i_cost = TRAIT_AXES.index("multi_turn"), TRAIT_AXES.index("cost_pressure")
    if profile.has_kb:
        traits[i_know] = max(traits[i_know], 0.7)
    sig = 0.05 if profile.tool_count <= 0 else min(1.0, 0.15 + 0.1 * profile.tool_count)
    if profile.tool_count > 0:
        traits[i_tools] = max(traits[i_tools], sig)
    if profile.has_memory:
        traits[i_turn] = max(traits[i_turn], 0.6)
    if profile.latency_budget_ms and profile.latency_budget_ms < 2000:
        traits[i_cost] += 0.2
    if profile.stage == "mvp":
        traits[i_cost] += 0.05


def task_traits(profile: SystemProfile) -> dict[str, float]:
    """把「领域基础画像 + 画像字段 + 自由文本关键词」融合成 8 轴 0~1 任务画像。"""
    traits = _domain_traits(profile)
    _apply_keywords(" ".join((profile.purpose, profile.description, profile.name)), traits)
    _apply_profile_signals(profile, traits)
    return {axis: _clamp(traits[i]) for i, axis in enumerate(TRAIT_AXES)}


def _pattern_score(pattern: Pattern, traits: dict[str, float]) -> float:
    diffs = [abs(pattern.ideal[i] - traits[axis]) for i, axis in enumerate(TRAIT_AXES)]
    return round(1.0 - sum(diffs) / len(diffs) - 0.025 * (pattern.cost - 1), 4)


def rank_patterns(profile: SystemProfile) -> list[tuple[str, float]]:
    """给 9 种架构打分并降序返回 [(pattern_key, score)]；分数=1-平均偏差-成本惩罚。"""
    traits = task_traits(profile)
    scored = [(_pattern_score(p, traits), p.key) for p in PATTERNS]
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [(key, score) for score, key in scored]


def _best_pattern(profile: SystemProfile) -> tuple[str, float, dict[str, float]]:
    ranking = rank_patterns(profile)
    return ranking[0][0], ranking[0][1], task_traits(profile)


MULTI_PATTERNS = ("supervisor", "debate", "hierarchical")
SIMPLE_PATTERNS = ("prompt", "workflow", "rag_qa", "router")


def _verdict(current: str, rec: str) -> tuple[str, str]:
    if current == rec:
        return "well_fit", "架构与任务画像匹配，问题不在选型，按下面的清单继续拧紧即可。"
    if current in MULTI_PATTERNS and rec not in MULTI_PATTERNS:
        return ("over_engineered",
                "疑似过度设计：任务可由更确定、更便宜的架构完成，多出来的专家主要在增加成本和失败面。")
    if rec in MULTI_PATTERNS and current not in MULTI_PATTERNS:
        return ("under_engineered",
                "疑似架构偏轻：任务的独立视角/拆解需求已经超过单链路承载力，继续堆提示词会撞墙。")
    if current == "prompt" or (current in SIMPLE_PATTERNS and rec in ("single_agent", "plan_execute")):
        return ("under_engineered",
                "疑似架构偏轻：需要工具或动态步骤的任务，用一段提示词硬扛会不稳。")
    return ("suboptimal", "方向不算错，但同量级里有更贴合任务画像的架构，迁移成本通常不高。")


def migration_steps(current: str, rec: str) -> list[str]:
    """给出一条可执行的架构迁移路径（按 from→to 给出，未覆盖组合给通用步骤）。"""
    if current == rec:
        return ["架构维持现状：保持当前链路，把预算投到评测回归与提示词/工具细节上。"]
    key = (current, rec)
    table: dict[tuple[str, str], list[str]] = {
        ("supervisor", "workflow"): [
            "把每个专家的职责改写成固定节点，节点输入/输出 schema 固化",
            "能确定性计算的（加总、勾稽、规则匹配）先交给代码/规则，不让模型重算",
            "只在必须判断的节点调一次模型，要求输出逐条带页码/原文引用",
            "保留一个人工复核/退回闸门，结果可采纳、可修改、可退回",
            "同一评测集跑新旧两版：对比通过率、LLM 调用次数、p95 延迟后再切主链路",
        ],
        ("debate", "workflow"): [
            "把辩论角色翻译成固定检查项（规则 + 一次模型判断）",
            "分歧不再是多轮对话，而是「规则命中/未命中」写入结构化结果",
            "高风险项保留人工终审，其余走向自动化",
        ],
        ("hierarchical", "workflow"): [
            "先砍层级：只保留顶层协调 → 具体执行节点两层",
            "按领域把高频路径固化为工作流，低频开放任务再走智能体",
            "给保留的智能体加预算上限与调用追踪",
        ],
        ("supervisor", "single_agent"): [
            "把专家合并成一份带工具契约的系统提示，工具按领域分组",
            "把交叉复核降级为一次自查步骤（self-check）",
            "对比调用次数、通过率与延迟，确认单智能体是否已足够",
        ],
        ("supervisor", "rag_qa"): [
            "如果产出本质是「查知识 + 作答」，拆掉专家层，直接检索 + 引用作答",
            "用 alang tune 扫切片与向量维度，补无依据拒答",
        ],
        ("single_agent", "workflow"): [
            "把每次都会走的固定步骤收回代码编排，只保留一个开放判断节点",
            "给每个固定节点加 schema 校验、重试与审计日志",
        ],
        ("prompt", "rag_qa"): [
            "建知识库索引，按块检索后带引用作答，无依据时拒答",
            "先用 alang tune 选切片方式与向量维度，再上线",
        ],
        ("workflow", "supervisor"): [
            "先确认真实需求是「多视角独立取证」而非「步骤更多」",
            "拆出 2~3 个职责明显不同的专家（不是同一段提示词换人设）",
            "协调者按需委派，专家独立输出结构化结果并保留冲突",
            "设人工采纳/退回入口，对比相对原工作流的净增益",
        ],
        ("single_agent", "supervisor"): [
            "把一条龙任务拆成两个以上职责互斥的专家，明确各自输入输出",
            "协调者负责理解目标、拆解、委派、汇总与冲突检测，不全量调用",
            "保留人工采纳/退回，并与单智能体基线对比增益",
        ],
    }
    if key in table:
        return table[key]
    p_cur, p_rec = PATTERN_INDEX[current], PATTERN_INDEX[rec]
    return ["先把现网评测结果记录下来作为基线（通过率、成本、延迟）",
            "按推荐架构「%s」搭建最小可行链路：%s" % (p_rec.name, p_rec.summary),
            "对照旧架构「%s」的失败模式逐条检查：%s" % (p_cur.name, "；".join(p_cur.failure_modes[:2])),
            "同一评测集复跑，确认收益后再扩大上线范围"]


# --------------------------------------------------------------------------
# 评审条目与报告
# --------------------------------------------------------------------------
@dataclass
class ReviewItem:
    priority: str   # P0 必须改 / P1 建议改 / P2 可选
    layer: str      # 架构 / 技术 / 产品 / 业务 / 评测
    area: str
    finding: str
    action: str

    def to_dict(self) -> dict[str, str]:
        return {"priority": self.priority, "layer": self.layer, "area": self.area,
                "finding": self.finding, "action": self.action}


@dataclass
class AgentReview:
    profile: SystemProfile
    domain_key: str
    domain_name: str
    traits: dict[str, float]
    current_pattern: str
    recommended_pattern: str
    verdict: str
    verdict_text: str
    architecture_score: int
    product_score: int
    pattern_ranking: list[tuple[str, float]] = field(default_factory=list)
    migration: list[str] = field(default_factory=list)
    items: list[ReviewItem] = field(default_factory=list)
    evaluation_plan: list[str] = field(default_factory=list)
    domain_kpis: list[str] = field(default_factory=list)
    domain_controls: list[str] = field(default_factory=list)
    lessons: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile.to_dict(), "domain": self.domain_key,
            "domain_name": self.domain_name, "traits": dict(self.traits),
            "current_pattern": self.current_pattern,
            "recommended_pattern": self.recommended_pattern,
            "verdict": self.verdict, "verdict_text": self.verdict_text,
            "architecture_score": self.architecture_score,
            "product_score": self.product_score,
            "pattern_ranking": [{"pattern": k, "score": s} for k, s in self.pattern_ranking],
            "migration": list(self.migration),
            "items": [i.to_dict() for i in self.items],
            "evaluation_plan": list(self.evaluation_plan),
            "domain_kpis": list(self.domain_kpis),
            "domain_controls": list(self.domain_controls),
            "lessons": [dict(x) for x in self.lessons],
        }

    def to_markdown(self) -> str:
        lines = ["# 智能体架构与产品评审：%s" % self.profile.name, ""]
        lines += self._md_conclusion()
        lines += self._md_traits()
        lines += self._md_ranking()
        lines += self._md_migration()
        lines += self._md_items()
        lines += self._md_eval_plan()
        lines += self._md_lessons()
        lines += self._md_domain()
        return "\n".join(lines)

    def _md_conclusion(self) -> list[str]:
        cur = PATTERN_INDEX[self.current_pattern]
        rec = PATTERN_INDEX[self.recommended_pattern]
        lines = [
            "## 一、结论（先看这里）", "",
            "- **领域**：%s（`%s`）" % (self.domain_name, self.domain_key),
            "- **当前架构**：%s（`%s`）→ **推荐架构**：%s（`%s`）"
            % (cur.name, cur.key, rec.name, rec.key),
            "- **判定**：**%s** ｜ 架构匹配度 **%d/100** ｜ 产品就绪度 **%d/100**"
            % (VERDICT_LABEL.get(self.verdict, self.verdict), self.architecture_score,
               self.product_score),
            "- **一句话**：%s" % self.verdict_text, "",
        ]
        return lines

    def _md_traits(self) -> list[str]:
        lines = ["## 二、任务画像（0~5 分）", "",
                 "| 维度 | 评分 | 怎么读 |", "|---|---|---|"]
        for axis in TRAIT_AXES:
            v = self.traits[axis]
            lines.append("| %s | %.1f | %s |" % (TRAIT_LABEL[axis], v * 5, TRAIT_READING[axis]))
        lines.append("")
        return lines

    def _md_ranking(self) -> list[str]:
        lines = ["## 三、架构匹配排名", "",
                 "| 排名 | 架构 | 适配分 | 一句话 |", "|---|---|---|---|"]
        for i, (key, score) in enumerate(self.pattern_ranking, 1):
            p = PATTERN_INDEX[key]
            mark = " ← 当前" if key == self.current_pattern else ""
            lines.append("| %d | %s（`%s`）%s | %.2f | %s |"
                         % (i, p.name, key, mark, score, p.summary))
        lines.append("")
        return lines

    def _md_migration(self) -> list[str]:
        if self.current_pattern == self.recommended_pattern:
            return []
        lines = ["### 迁移路径（%s → %s）" % (PATTERN_INDEX[self.current_pattern].name,
                                           PATTERN_INDEX[self.recommended_pattern].name), ""]
        lines += ["%d. %s" % (i, s) for i, s in enumerate(self.migration, 1)]
        lines.append("")
        return lines

    def _md_items(self) -> list[str]:
        lines: list[str] = []
        groups = (("## 四、架构建议", ("架构",)),
                  ("## 五、技术优化建议", ("技术",)),
                  ("## 六、产品与商业建议", ("产品", "业务")),
                  ("## 七、评测建议", ("评测",)))
        for title, layers in groups:
            bucket = [i for i in self.items if i.layer in layers]
            if not bucket:
                continue
            lines += [title, ""]
            for i, it in enumerate(sorted(bucket, key=lambda x: x.priority), 1):
                lines.append("%d. **[%s · %s]** %s" % (i, it.priority, it.area, it.finding))
                lines.append("   - 做法：%s" % it.action)
            lines.append("")
        return lines

    def _md_eval_plan(self) -> list[str]:
        if not self.evaluation_plan:
            return []
        return ["## 八、下一步评测清单", ""] + ["- " + s for s in self.evaluation_plan] + [""]

    def _md_lessons(self) -> list[str]:
        if not self.lessons:
            return []
        lines = ["## 九、真实项目踩坑对照（可借鉴）", ""]
        for m in self.lessons:
            lines.append("### %s（%s · %s｜来源：%s）"
                         % (m["title"], m["priority"], m["layer"], m["source"]))
            lines.append("- **为什么相关**：%s" % m["reason"])
            lines.append("- **表现**：%s" % m["symptom"])
            lines.append("- **根因**：%s" % m["root_cause"])
            lines.append("- **做法**：")
            lines += ["  %d. %s" % (i, s) for i, s in enumerate(m["fix"], 1)]
            lines.append("- **验收**：%s" % m["verify"])
            lines.append("- **别踩反坑**：%s" % m["trap"])
            lines.append("")
        return lines

    def _md_domain(self) -> list[str]:
        lines = ["## 附：本领域硬指标与必备控制", "",
                 "- **产品指标**：" + " / ".join(self.domain_kpis),
                 "- **必须具备**："]
        lines += ["  - " + c for c in self.domain_controls]
        return lines


VERDICT_LABEL: dict[str, str] = {
    "well_fit": "匹配",
    "over_engineered": "过度设计",
    "under_engineered": "架构偏轻",
    "suboptimal": "可选更优",
}


# --------------------------------------------------------------------------
# 建议生成：架构 / 技术 / 产品
# --------------------------------------------------------------------------
def _architecture_items(profile: SystemProfile, cur: str, rec: str,
                        verdict: str) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    p_cur, p_rec = PATTERN_INDEX[cur], PATTERN_INDEX[rec]
    if verdict == "well_fit":
        items.append(ReviewItem(
            "P2", "架构", "架构选型", "当前「%s」与任务画像匹配（%s）" % (p_cur.name, p_cur.summary),
            "维持现状；按「%s」的已知失败模式做防御：%s"
            % (p_cur.name, "；".join(p_cur.failure_modes[:2]))))
        return items
    priority = "P0" if verdict in ("over_engineered", "under_engineered") else "P1"
    items.append(ReviewItem(
        priority, "架构", "架构选型",
        "当前「%s」→ 推荐「%s」：%s" % (p_cur.name, p_rec.name, p_rec.summary),
        "按迁移路径切换；重点补齐推荐架构的必备控制：%s" % "；".join(p_rec.controls[:3])))
    if verdict == "over_engineered":
        est = "通常可少 50%~80% 的模型调用"
        if cur in ("supervisor", "hierarchical", "debate"):
            est = "多专家并行/串行通常带来 2~5 倍模型调用，收回单链路后" + est
        items.append(ReviewItem(
            "P0", "架构", "成本与失败面",
            "多智能体每多一层就多一层汇总失真与成本：%s" % "；".join(p_cur.failure_modes[:2]),
            "先确认「%s」的哪些能力是真需求：若只是步骤多，用工作流；若只是知识多，用 RAG；"
            "把省下的调用预算花在评测集上。%s" % (p_rec.name, est)))
    if profile.agent_count >= 4 and cur in MULTI_PATTERNS:
        items.append(ReviewItem(
            "P1", "架构", "专家数量", "当前有 %d 个智能体，数量本身不产生价值，职责区分度才产生价值"
            % profile.agent_count,
            "用 alang.swarm.eval_mesh 检查专家输出重复率：若两个专家结论高度重合就合并"))
    return items


def _organization_items(profile: SystemProfile, cur: str) -> list[ReviewItem]:
    """组织级评测视角：多体不是「多个 agent」而是角色、信息流与治理。

    依据 2026 年四项多智能体实证研究，补齐 A-Lang 原 review 在组织层的盲区：
    TeamBench（arXiv:2605.07073）发现提示词隔离下 Verifier 试图改 Executor 代码的情况是
    沙箱隔离的 3.6 倍，且 LLM Verifier 通过了 49% 未通过确定性评分器的提交；
    Cooperation Bench（arXiv:2612.15271）把失败归为不问/不等/不告知；
    ORGWorld（arXiv:2612.04464）在 56 家模拟公司、18 个前沿模型上发现最高仅 69.6% 工作日完成；
    Multi-Agent Teams Hold Experts Back（arXiv:2602.01011）指出团队会稀释专家判断，
    团队表现可比最佳专家低最多 41.1%。
    """
    if cur not in MULTI_PATTERNS and profile.agent_count <= 1:
        return []
    return [
        ReviewItem(
            "P1", "架构", "组织·权限隔离",
            "角色边界如果只写在提示词里，验证者可能越权改执行者的产物、专家互相代答；"
            "TeamBench 中仅提示词约束时 Verifier 试图改 Executor 代码的情况是沙箱隔离的 3.6 倍",
            "把读需求、改工作区、评审认证分开授权：每个角色最小权限、工具白名单、写操作审计；"
            "验证者在独立只读环境看证据，越权尝试记违规并进 trace 断言"),
        ReviewItem(
            "P1", "评测", "组织·信息流",
            "多智能体最常见的失败不是工具调不通，而是「不问、不等、不告知」："
            "缺信息不找同事确认、审批/回复未到就继续、状态变化不通知受影响方",
            "任务包显式写三张清单：缺失信息找谁问（ask）、哪些审批或回复必须等待（wait）、结果通知谁（tell）；"
            "等待要建模为挂起/超时/重试状态，通知覆盖与确认回执纳入断言"),
        ReviewItem(
            "P1", "评测", "组织·团队净增益",
            "团队不会自动优于单体：单项任务单 Agent 已经强时，多专家折中反而更差；"
            "团队变大还会稀释专家意见（expertise dilution）",
            "同一评测集记录 solo 与 team 的任务结果、成本、延迟；按专长分配决策权并保留显式冲突；"
            "对每个角色做消融，只有净增益稳定为正才保留，否则回退单智能体/工作流"),
        ReviewItem(
            "P1", "评测", "组织·验证者门禁",
            "LLM 验证者不是确定性门禁：TeamBench 中它通过了 49% 未过确定性评分器的提交，"
            "去掉验证者反而提升平均 partial score",
            "先跑确定性评分器（单元测试、数值复算、schema、引用核验），不过直接拒；"
            "LLM verifier 只解释失败原因与给修改建议，统计其误通过率/误拒率，并禁止覆盖确定性失败"),
    ]


def _tool_items(profile: SystemProfile, traits: dict[str, float]) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    if profile.tool_count > 8:
        items.append(ReviewItem(
            "P1", "技术", "工具调用", "工具数 %d 个，超过 8 个后模型选错工具的概率明显上升"
            % profile.tool_count,
            "按领域归并/分组路由；工具描述写清「何时用/何时不用」，并用 eval_toolcalls 做参数回归"))
    if profile.tool_count == 0 and traits["tools"] >= 0.6:
        items.append(ReviewItem(
            "P1", "技术", "工具调用", "任务画像的工具依赖 %.1f/5，但画像里没有登记任何工具"
            % (traits["tools"] * 5),
            "补齐查数/查单/计算等确定性工具，别让模型靠记忆编数字"))
    if 0 < profile.tool_count <= 8:
        items.append(ReviewItem(
            "P2", "技术", "工具调用", "已有 %d 个工具，关键在契约而非数量" % profile.tool_count,
            "每个工具补 JSON schema、错误码、超时与幂等说明；写操作加二次确认；用 eval_toolcalls 回归"))
    return items


def _workflow_items(profile: SystemProfile, cur: str, rec: str) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    if profile.deterministic_checks == 0 and (cur != rec or cur in MULTI_PATTERNS):
        items.append(ReviewItem(
            "P1", "技术", "确定性校验", "确定性校验节点为 0：可复算的步骤如果都交给模型，数字错了没人拦",
            "把加总、勾稽、枚举匹配、格式校验下沉为代码/规则节点，模型只负责「取哪几个数、引哪一页」"))
    if profile.latency_budget_ms and profile.latency_budget_ms < 2000 and rec != cur:
        items.append(ReviewItem(
            "P1", "技术", "时延预算", "时延预算 %d ms，偏紧；当前多跳架构容易超时" % profile.latency_budget_ms,
            "按推荐架构减少串行调用；能并行的节点并行，能缓存的检索/关键词缓存"))
    return items


def _kb_items(profile: SystemProfile, traits: dict[str, float]) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    if traits["knowledge"] >= 0.7 and not profile.has_kb:
        items.append(ReviewItem(
            "P1", "技术", "知识库", "知识密度 %.1f/5 却没有知识库：答案只能靠模型记忆，无法引用"
            % (traits["knowledge"] * 5),
            "建知识库并做引用；用 alang tune 扫切片方式与向量维度，再决定上下文预算"))
    if profile.has_kb:
        items.append(ReviewItem(
            "P2", "技术", "知识库", "已接入知识库，但切片/维度/引用策略很少一次选对",
            "跑 python -m alang tune：看 recall@k、平均上下文（token 成本）、p95；"
            "按建议选切片方式与向量维度"))
    return items


def _guard_items(profile: SystemProfile, traits: dict[str, float]) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    if traits["risk"] >= 0.7 and not profile.has_hitl:
        items.append(ReviewItem(
            "P0", "业务", "人工闸门", "风险等级 %.1f/5 却没有人工复核入口" % (traits["risk"] * 5),
            "关键结论加「人工核对/驳回」；对外声明「辅助工具」而非最终结论"))
    if traits["determinism"] >= 0.7 and profile.deterministic_checks == 0:
        items.append(ReviewItem(
            "P0", "业务", "可复核性", "确定性需求高，但没有任何可执行复核（L4-L5）能力",
            "结论逐条给引用（页码/条款），能算的用代码复算；用 alang verify 把断言钉到 L4+"))
    if traits["multi_turn"] >= 0.7 and not profile.has_memory:
        items.append(ReviewItem(
            "P2", "技术", "多轮与记忆", "多轮场景没有长期记忆，用户每轮都要重述背景",
            "存会话摘要与用户偏好；敏感字段脱敏后再持久化"))
    return items


def _product_positioning(profile: SystemProfile, dom: Domain) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    if not profile.purpose.strip():
        items.append(ReviewItem(
            "P0", "产品", "定位", "没有写清「帮谁、在什么场景、完成什么任务」",
            "补一句可被用户复述的价值主张，例如：%s" % dom.purpose_example))
    if not profile.users.strip():
        items.append(ReviewItem(
            "P1", "产品", "目标用户", "没有明确首选用户，产品指标无法对齐",
            "只选一个核心角色做第一版（如：%s），别同时服务专家和大众" % dom.name))
    if profile.stage == "mvp" and profile.agent_count >= 3:
        items.append(ReviewItem(
            "P1", "产品", "产品节奏", "MVP 阶段就上了 %d 个智能体，首次可用时间被拉长" % profile.agent_count,
            "先交付一条端到端可用的最小链路证明价值，再讨论拆多智能体"))
    return items


def _product_trust(profile: SystemProfile, traits: dict[str, float]) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    if traits["risk"] >= 0.6:
        items.append(ReviewItem(
            "P1", "产品", "信任与解释", "高信任门槛场景：用户信的是「可核对」，不是「说得好」",
            "第一屏给结论，第二层给逐条依据（页码/来源），最后一层才是技术指标；无依据时明说"))
    if traits["cost_pressure"] >= 0.65:
        items.append(ReviewItem(
            "P2", "产品", "体验与成本", "用户对延迟/成本敏感，长链路会让体验崩",
            "给首屏结论设时延预算（如 3 秒内先出摘要），慢的部分流式补齐"))
    return items


def _product_business(profile: SystemProfile, dom: Domain) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    if not profile.business_model.strip():
        items.append(ReviewItem(
            "P2", "产品", "商业模式", "没有写清怎么收费；没有价格锚点就无法判断值不值得优化",
            "选一个锚点：按席位订阅 / 按任务量（份、单、次）/ 按结果节省；"
            "并绑定领域指标：%s" % " / ".join(dom.kpis[:3])))
    for risk in dom.product_risks[:2]:
        items.append(ReviewItem(
            "P2", "产品", "领域风险", "该领域常见坑：%s" % risk,
            "把它写进上线检查单与评测用例，避免等用户踩到"))
    return items


def _plan_items(profile: SystemProfile, dom: Domain, rec: str) -> list[ReviewItem]:
    items = [ReviewItem(
        "P1", "评测", "评测集", "没有领域评测集，任何架构结论都只是感觉",
        "先建 30~50 条真实任务集（含拒答/边界/对抗样本），用 alang suite 固化，断言到 L4 引用级")]
    if rec in MULTI_PATTERNS:
        items.append(ReviewItem(
            "P2", "评测", "多体评测", "多智能体还要测协作质量，不只测最终答案",
            "用 alang.swarm 的 eval_mesh / eval_routing / eval_consistency，"
            "对比单智能体基线的净增益与调用成本"))
    if profile.has_kb:
        items.append(ReviewItem(
            "P2", "评测", "RAG 评测", "知识库策略需要量化对比",
            "python -m alang tune；再看 eval_knowledge_base 的 recall@k 与引用准确率"))
    return items


def _rule_load_items(profile: SystemProfile) -> list[ReviewItem]:
    if profile.rule_count < 30:
        return []
    return [ReviewItem(
        "P1", "技术", "规则负荷",
        "手写规则 %d 条：规则越多，长尾误杀与规则互相冲突越可能出现" % profile.rule_count,
        "按「规则只管不能做什么、模型管判断、工具管计算」做规则体检：逐条统计命中率与误杀样本，"
        "把判断类规则降级为提示/清单，只保留安全边界与可判定校验（见第九节「规则过载」）")]


_PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2}


def _symptom_item(matches: list[dict[str, Any]]) -> ReviewItem | None:
    strong = [m for m in matches if m.get("weight") == 3]
    if not strong:
        return None
    top = min(strong, key=lambda m: _PRIORITY_RANK.get(m["priority"], 9))
    layer = top["layer"] if top["layer"] in ("架构", "技术", "产品", "业务") else "技术"
    return ReviewItem(
        top["priority"], layer, "真实踩坑",
        "命中历史踩坑症状：%s（详见第九节对照）" % "、".join(m["title"] for m in strong[:3]),
        "先按案例做法逐条自检：%s" % strong[0]["fix"][0])


def _evaluation_plan(profile: SystemProfile, dom: Domain, rec: str) -> list[str]:
    plan = ["任务完成度：python -m alang eval --suite <你的套件> --agent <被测>；"
            "断言至少到 L3（内容），有出处的要求到 L4（引用到文档）",
            "断言强度审计：python -m alang verify（确认这套断言撑得起质量结论）"]
    if profile.has_kb or "rag" in dom.typical:
        plan.append("RAG 调参：python -m alang tune --md tune.md --json tune.json（切片 × 维度 → 建议）")
    plan.append("稳定性与成本：python -m alang press --agent <被测> --qps 5 --duration 10 "
                "（看 p95、错误率与单任务成本）")
    plan.append("可观测性体检：python -m alang observe --trace spans.jsonl --md observe.md "
                "（慢在哪/错在哪/成本去向 + 7 维成熟度评分）")
    if rec in MULTI_PATTERNS or profile.agent_count > 1:
        plan.append("多体协作：alang.swarm eval_mesh / eval_routing / eval_consistency，"
                    "并和单智能体基线比较净增益")
    plan.append("领域重点：" + "；".join(dom.evaluation_focus))
    return plan


# --------------------------------------------------------------------------
# 主入口
# --------------------------------------------------------------------------
def review_agent(profile: SystemProfile | Mapping[str, Any]) -> AgentReview:
    """评审一个智能体：架构选型 + 技术优化 + 产品/商业建议 + 评测下一步。"""
    if isinstance(profile, Mapping):
        profile = build_profile(profile)
    dom = DOMAINS.get(profile.domain) or DOMAINS["general"]
    if profile.pattern not in PATTERN_INDEX:
        raise ValueError("未知架构 %r（可选：%s）" % (profile.pattern, " / ".join(PATTERN_INDEX)))
    rec, _, traits = _best_pattern(profile)
    ranking = rank_patterns(profile)
    cur_score = dict(ranking).get(profile.pattern, 0.0)
    arch_score = int(round(max(0.0, min(1.0, cur_score / max(ranking[0][1], 0.01))) * 100))
    verdict, verdict_text = _verdict(profile.pattern, rec)
    items: list[ReviewItem] = []
    items += _architecture_items(profile, profile.pattern, rec, verdict)
    items += _organization_items(profile, profile.pattern)
    items += _workflow_items(profile, profile.pattern, rec)
    items += _tool_items(profile, traits)
    items += _kb_items(profile, traits)
    items += _guard_items(profile, traits)
    items += _product_positioning(profile, dom)
    items += _product_trust(profile, traits)
    items += _product_business(profile, dom)
    items += _plan_items(profile, dom, rec)
    items += _rule_load_items(profile)
    matched = match_lessons(profile)
    symptom = _symptom_item(matched)
    if symptom is not None:
        items.append(symptom)
    items.sort(key=lambda it: it.priority)
    product_items = [it for it in items if it.layer in ("产品", "业务")]
    pen = sum({"P0": 12, "P1": 6}.get(it.priority, 2) for it in product_items)
    product_score = max(0, 100 - pen)
    return AgentReview(
        profile=profile, domain_key=dom.key, domain_name=dom.name, traits=traits,
        current_pattern=profile.pattern, recommended_pattern=rec, verdict=verdict,
        verdict_text=verdict_text, architecture_score=arch_score,
        product_score=product_score, pattern_ranking=ranking,
        migration=migration_steps(profile.pattern, rec), items=items,
        evaluation_plan=_evaluation_plan(profile, dom, rec),
        domain_kpis=list(dom.kpis), domain_controls=list(dom.must_have),
        lessons=matched)


# --------------------------------------------------------------------------
# 从自然语言/自由文本里猜测领域与架构（给 NL 兜底用）
# --------------------------------------------------------------------------
_DOMAIN_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("finance_verify", ("财报", "年报", "财务", "金融", "核验", "对账", "审计", "发票", "估值")),
    ("customer_service", ("客服", "售后", "退换货", "查单", "投诉")),
    ("knowledge_qa", ("知识问答", "制度问答", "内部问答", "文档问答")),
    ("research_analysis", ("研报", "产业研究", "行研", "投研", "尽调", "调研", "产业")),
    ("coding_assistant", ("代码", "编程", "研发助手", "bug", "程序")),
    ("data_analytics", ("取数", "数据分析", "报表", "sql", "sql")),
    ("sales_crm", ("销售", "crm", "线索", "商机")),
    ("education_tutor", ("辅导", "家教", "答疑", "题目", "学习")),
    ("healthcare_triage", ("医疗", "分诊", "症状", "挂号", "健康")),
    ("legal_review", ("法务", "合同", "法律", "条款审")),
    ("content_marketing", ("文案", "营销", "社媒", "种草", "内容创作")),
    ("ops_automation", ("运维", "告警", "巡检", "自动化", "发布")),
)

_PATTERN_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("supervisor", ("多智能体", "多 agent", "multi-agent", "专家团", "主管", "专家团队")),
    ("workflow", ("工作流", "workflow", "流水线", "pipeline", "固定流程")),
    ("router", ("路由", "router", "分发")),
    ("rag_qa", ("rag", "知识库问答", "检索问答")),
    ("plan_execute", ("规划", "plan")),
    ("debate", ("辩论", "交叉复核")),
    ("hierarchical", ("分层", "hierarchical")),
)


def guess_domain(text: str) -> str:
    """按关键词猜领域，猜不到回 general；仅作 NL 兜底，显式传 domain 永远优先。"""
    low = (text or "").lower()
    for key, words in _DOMAIN_HINTS:
        if any(w in low for w in words):
            return key
    return "general"


def guess_pattern(text: str) -> str:
    """按关键词猜当前架构，猜不到回 single_agent。"""
    low = (text or "").lower()
    for key, words in _PATTERN_HINTS:
        if any(w in low for w in words):
            return key
    return "single_agent"


# --------------------------------------------------------------------------
# 知识库浏览
# --------------------------------------------------------------------------
def list_domains() -> list[dict[str, Any]]:
    return [{"key": d.key, "name": d.name, "preferred": d.preferred,
             "typical": list(d.typical), "kpis": list(d.kpis)} for d in DOMAINS.values()]


def list_patterns() -> list[dict[str, Any]]:
    return [{"key": p.key, "name": p.name, "control": p.control, "cost": p.cost,
             "latency": p.latency, "summary": p.summary, "when": list(p.when),
             "avoid": list(p.avoid)} for p in PATTERNS]


def list_eval_axes() -> list[dict[str, Any]]:
    return [{"key": a.key, "name": a.name, "question": a.question,
             "metrics": list(a.metrics), "alang_tool": a.alang_tool} for a in EVAL_AXES]


def domain_brief(key: str) -> dict[str, Any]:
    dom = DOMAINS[key]
    return {"key": dom.key, "name": dom.name, "preferred": dom.preferred,
            "typical": list(dom.typical), "kpis": list(dom.kpis),
            "must_have": list(dom.must_have), "product_risks": list(dom.product_risks),
            "evaluation_focus": list(dom.evaluation_focus)}