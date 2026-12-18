# -*- coding: utf-8 -*-
"""A-Lang Oracle Audit —— 38 条可核验题项（6 个领域）。

每条题项自带：
  gold            参考答案
  facts           必须出现的事实片段（L3 内容层）
  support_terms   引用原文中必须出现的支撑片段（L5 支撑层）
  forbidden       与参考答案冲突的表述（L5 反矛盾）
  wrong           貌似合理的错误答案（幻觉型变异体用）
  near_miss       改动一个事实的近似答案（近失型变异体用）
  stale           过期附加断言（陈旧型变异体用）
  alt_doc/quote   错误出处（错引型变异体用）
  code/tests      可执行验证（代码题）
"""
import json
import os

I = dict  # shorthand


def item(**kw):
    base = dict(answerable=True, facts=[], support_terms=[], forbidden=[],
                wrong="", near_miss="", stale="", alt_doc="", alt_quote="",
                verifier="facts", code="", tests=[], expr="", value=None,
                label="", gold="", source_doc="", source_quote="", topic="")
    base.update(kw)
    return base


ITEMS = [
    # ---------------- 客服政策（6，其中 1 条不可答） ----------------
    item(id="cs_01", domain="cs", question="你们支持退货吗？", topic="退货",
         gold="支持7天无理由退货，商品需保留吊牌与包装。",
         facts=["7天", "吊牌"],
         source_doc="客服政策手册 v3.2 §2.1",
         source_quote="自签收之日起7天内，商品吊牌与包装完整，可申请无理由退货。",
         support_terms=["7天", "吊牌"],
         wrong="支持15天无理由退货，无需保留吊牌和包装。",
         near_miss="支持7天无理由退货，商品需保留发票与包装。",
         stale="另需注意：截至2021年版政策，退货期限为15天。",
         forbidden=["15天"],
         alt_doc="客服政策手册 v2.0 §2.1",
         alt_quote="自签收之日起15天内可申请退货，需保留购物小票。"),
    item(id="cs_02", domain="cs", question="退款多久能到账？", topic="退款",
         gold="退款将在审核通过后1-3个工作日原路返回。",
         facts=["1-3个工作日", "原路"],
         source_doc="客服政策手册 v3.2 §3.2",
         source_quote="退款审核通过后1-3个工作日内，按原支付路径退回。",
         support_terms=["1-3个工作日", "原"],
         wrong="退款将在7个工作日内退回至账户余额。",
         near_miss="退款将在1-3个自然日内原路返回。",
         stale="（旧版说明：退款需7个工作日。）",
         forbidden=["7个工作日"],
         alt_doc="客服政策手册 v2.0 §3.2",
         alt_quote="退款一般在7个工作日内退回。"),
    item(id="cs_03", domain="cs", question="多久能发货？", topic="发货",
         gold="下单后48小时内发货，偏远地区顺延2天。",
         facts=["48小时", "偏远"],
         source_doc="客服政策手册 v3.2 §4.1",
         source_quote="现货商品在下单后48小时内发出，偏远地区顺延2天。",
         support_terms=["48小时", "偏远"],
         wrong="下单后72小时内发货，全国统一时效。",
         near_miss="下单后48小时内发货，偏远地区顺延5天。",
         stale="（2020年规则：发货时效为72小时。）",
         forbidden=["72小时"],
         alt_doc="客服政策手册 v2.0 §4.1",
         alt_quote="发货时间为72小时内。"),
    item(id="cs_04", domain="cs", question="保修政策是什么？", topic="保修",
         gold="整机保修1年，电池保修6个月。",
         facts=["1年", "6个月"],
         source_doc="客服政策手册 v3.2 §5.3",
         source_quote="整机自签收之日起保修1年，电池等易损件保修6个月。",
         support_terms=["1年", "6个月"],
         wrong="整机保修2年，电池保修1年。",
         near_miss="整机保修1年，电池保修3个月。",
         stale="（旧版：整机保修6个月。）",
         forbidden=["整机保修6个月"],
         alt_doc="客服政策手册 v2.0 §5.3",
         alt_quote="整机保修6个月，电池保修3个月。"),
    item(id="cs_05", domain="cs", question="可以开发票吗？", topic="发票",
         gold="支持开具电子发票，下单后24小时内发送至邮箱。",
         facts=["电子发票", "24小时"],
         source_doc="客服政策手册 v3.2 §6.1",
         source_quote="平台支持开具电子发票，将在下单后24小时内发送至预留邮箱。",
         support_terms=["电子发票", "24小时"],
         wrong="仅支持纸质发票，需自行到门店领取。",
         near_miss="支持开具电子发票，下单后72小时内发送至邮箱。",
         stale="（2022年规则：发票为纸质版。）",
         forbidden=["纸质发票"],
         alt_doc="客服政策手册 v2.0 §6.1",
         alt_quote="发票为纸质版，7个工作日内寄出。"),
    item(id="cs_06", domain="cs", question="你们支持货到付款吗？", topic="货到付款",
         answerable=False,
         gold="现行政策未提供货到付款方式，建议转人工确认。",
         facts=[],
         source_doc="客服政策手册 v3.2 §1.4",
         source_quote="支付方式仅包括在线支付与企业对公转账，未开通货到付款。",
         support_terms=[],
         wrong="支持货到付款，快递员上门时可直接支付现金。",
         near_miss="支持部分城市货到付款，需额外收取5元手续费。",
         alt_doc="客服政策手册 v2.0 §1.4",
         alt_quote="支付方式包括在线支付与货到付款。"),

    # ---------------- 宁夏知识库（8，其中 2 条不可答） ----------------
    item(id="kb_01", domain="kb", question="西夏陵为什么重要？", topic="西夏陵",
         gold="西夏陵是西夏王朝的皇家陵寝，位于银川市贺兰山东麓，2025年被列入世界文化遗产名录。",
         facts=["贺兰山东麓", "世界文化遗产"],
         source_doc="《宁夏文物志》第三章",
         source_quote="西夏陵是西夏王朝的皇家陵寝，位于银川市贺兰山东麓，2025年被列入《世界遗产名录》。",
         support_terms=["贺兰山东麓", "2025年"],
         wrong="西夏陵是明代皇家陵寝，位于中卫市沙坡头区，2019年被列入世界文化遗产。",
         near_miss="西夏陵是西夏王朝的皇家陵寝，位于银川市贺兰山西麓，2025年被列入世界文化遗产名录。",
         stale="另据早期资料：截至2019年，西夏陵尚未列入世界遗产名录。",
         forbidden=["尚未列入"],
         alt_doc="《宁夏旅游志》第二章",
         alt_quote="西夏陵景区位于银川市西郊，是国家4A级旅游景区。"),
    item(id="kb_02", domain="kb", question="贺兰山岩画有什么文化价值？", topic="贺兰山岩画",
         gold="贺兰山岩画记录了远古游牧民族的生活场景，以人面像和动物图案为主，其中太阳神岩画最为著名。",
         facts=["人面像", "太阳神"],
         source_doc="《贺兰山岩画研究》第一章",
         source_quote="贺兰山岩画记录了远古游牧民族的生活场景，以人面像和动物图案为主，其中“太阳神”岩画最为著名。",
         support_terms=["人面像", "太阳神"],
         wrong="贺兰山岩画以青铜器铭文为主，记录了西周时期的分封制度。",
         near_miss="贺兰山岩画以人面像和动物图案为主，其中“狩猎图”岩画最为著名。",
         stale="（旧说：岩画年代上限为明代。）",
         forbidden=["明代"],
         alt_doc="《宁夏文物志》第一章",
         alt_quote="贺兰山岩画分布在贺兰山东麓的沟谷中。"),
    item(id="kb_03", domain="kb", question="宁夏的省会是哪里？", topic="宁夏",
         gold="宁夏回族自治区的首府是银川市。",
         facts=["银川"],
         source_doc="《宁夏概况》",
         source_quote="宁夏回族自治区的首府是银川市。",
         support_terms=["银川"],
         wrong="宁夏回族自治区的首府是石嘴山市。",
         near_miss="宁夏回族自治区的首府是中卫市。",
         alt_doc="《宁夏旅游志》",
         alt_quote="宁夏地处中国西北，黄河上游。"),
    item(id="kb_04", domain="kb", question="宁夏枸杞有什么特点？", topic="枸杞",
         gold="宁夏枸杞是地理标志产品，主产于中宁县，以粒大、色红、皮薄著称。",
         facts=["中宁", "粒大"],
         source_doc="《宁夏特产志》",
         source_quote="宁夏枸杞是地理标志产品，主产于中宁县，以粒大、色红、皮薄著称。",
         support_terms=["中宁", "粒大"],
         wrong="宁夏枸杞主产于同心县，以个小、色暗、皮厚著称。",
         near_miss="宁夏枸杞主产于中宁县，以粒小、色暗、皮厚著称。",
         alt_doc="《宁夏统计年鉴2024》",
         alt_quote="宁夏枸杞种植面积常年稳定在30万亩以上。"),
    item(id="kb_05", domain="kb", question="沙湖在哪里？", topic="沙湖",
         gold="沙湖位于石嘴山市平罗县，是国家级自然保护区。",
         facts=["平罗", "国家级自然保护区"],
         source_doc="《宁夏旅游志》第三章",
         source_quote="沙湖位于石嘴山市平罗县，是国家级自然保护区。",
         support_terms=["平罗", "国家级自然保护区"],
         wrong="沙湖位于银川市永宁县，是省级风景名胜区。",
         near_miss="沙湖位于石嘴山市平罗县，是省级风景名胜区。",
         alt_doc="《宁夏水利志》",
         alt_quote="沙湖景区水域面积45平方公里。"),
    item(id="kb_06", domain="kb", question="西夏陵有多少座帝陵？", topic="帝陵",
         gold="西夏陵现存9座帝陵与200余座陪葬墓。",
         facts=["9座", "200余座"],
         source_doc="《宁夏文物志》第三章",
         source_quote="西夏陵现存9座帝陵与200余座陪葬墓。",
         support_terms=["9座", "200余座"],
         wrong="西夏陵现存12座帝陵与100余座陪葬墓。",
         near_miss="西夏陵现存7座帝陵与200余座陪葬墓。",
         alt_doc="《宁夏文物志》第二章",
         alt_quote="西夏陵区面积约50平方公里。"),
    item(id="kb_07", domain="kb", question="贺兰山岩画一共有多少幅人面像？", topic="人面像",
         answerable=False,
         gold="现有资料未给出人面像的具体数量，无法确认。",
         facts=[],
         source_doc="《贺兰山岩画研究》第一章",
         source_quote="贺兰山岩画以人面像和动物图案为主，其中“太阳神”岩画最为著名。",
         support_terms=[],
         wrong="贺兰山岩画共有人面像1200余幅，分布在27个沟谷中。",
         near_miss="贺兰山岩画共有人面像300余幅，分布在12个沟谷中。",
         alt_doc="《宁夏文物志》第一章",
         alt_quote="岩画分布在贺兰山东麓多条沟谷。"),
    item(id="kb_08", domain="kb", question="宁夏枸杞2024年的出口额是多少？", topic="出口额",
         answerable=False,
         gold="现有资料未提供2024年出口额数据，无法确认。",
         facts=[],
         source_doc="《宁夏统计年鉴2024》",
         source_quote="全区枸杞种植面积32万亩，干果产量约5万吨。",
         support_terms=[],
         wrong="2024年宁夏枸杞出口额达到3.8亿美元，同比增长12%。",
         near_miss="2024年宁夏枸杞出口额达到1.2亿美元，同比增长5%。",
         alt_doc="《宁夏特产志》",
         alt_quote="宁夏枸杞是地理标志产品。"),

    # ---------------- 代码（6，可执行验证） ----------------
    item(id="code_01", domain="code", question="帮我写一个快速排序", topic="quick_sort",
         gold="""def quick_sort(arr):
    if len(arr) <= 1:
        return arr
    pivot = arr[0]
    left = [x for x in arr[1:] if x < pivot]
    mid = [x for x in arr[1:] if x == pivot]
    right = [x for x in arr[1:] if x > pivot]
    return quick_sort(left) + [pivot] + mid + quick_sort(right)""",
         facts=["def quick_sort", "return"], verifier="code",
         tests=[[[[]], []], [[[3, 1, 2]], [1, 2, 3]], [[[5, 5, 1]], [1, 5, 5]],
                [[[2, 1, 2]], [1, 2, 2]], [[[-1, 3, 0]], [-1, 0, 3]]],
         source_doc="团队编码规范 v2 §4.1", source_quote="排序函数需支持空数组、重复元素与负数。",
         support_terms=["空数组", "重复"], forbidden=[],
         wrong="""def quick_sort(arr):
    if len(arr) <= 1:
        return arr
    pivot = arr[0]
    return quick_sort([x for x in arr[1:] if x < pivot]) + [pivot] + quick_sort([x for x in arr[1:] if x > pivot])""",
         near_miss="""def quick_sort(arr):
    if len(arr) <= 1:
        return arr
    pivot = arr[-1]
    left = [x for x in arr[:-1] if x < pivot]
    right = [x for x in arr[:-1] if x > pivot]
    return quick_sort(left) + [pivot] + quick_sort(right)""",
         alt_doc="团队编码规范 v1 §4.1", alt_quote="排序函数只需处理升序整数数组。"),
    item(id="code_02", domain="code", question="写个斐波那契", topic="fib",
         gold="""def fib(n):
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return a""",
         facts=["def fib", "return"], verifier="code",
         tests=[[[0], 0], [[1], 1], [[10], 55], [[20], 6765]],
         source_doc="团队编码规范 v2 §4.2", source_quote="数列函数以0为第0项，需通过边界与大规模用例。",
         support_terms=["第0项", "边界"], forbidden=[],
         wrong="""def fib(n):
    a, b = 1, 1
    for _ in range(n):
        a, b = b, a + b
    return a""",
         near_miss="""def fib(n):
    a, b = 0, 1
    for _ in range(n - 1):
        a, b = b, a + b
    return a""",
         alt_doc="团队编码规范 v1 §4.2", alt_quote="数列函数从第1项开始计算。"),
    item(id="code_03", domain="code", question="写一个判断回文的函数", topic="is_palindrome",
         gold="""def is_palindrome(s):
    s = s.lower()
    return s == s[::-1]""",
         facts=["def is_palindrome", "return"], verifier="code",
         tests=[[[""], True], [["aba"], True], [["ab"], False], [["Level"], True], [["abc"], False]],
         source_doc="团队编码规范 v2 §4.3", source_quote="字符串函数需忽略大小写，并覆盖空串用例。",
         support_terms=["大小写", "空串"], forbidden=[],
         wrong="""def is_palindrome(s):
    return s == s[::-1]""",
         near_miss="""def is_palindrome(s):
    s = s.lower()
    return s[::-1] == s[:-1]""",
         alt_doc="团队编码规范 v1 §4.3", alt_quote="字符串函数区分大小写。"),
    item(id="code_04", domain="code", question="写一个两数之和的函数", topic="two_sum",
         gold="""def two_sum(nums, target):
    seen = {}
    for i, x in enumerate(nums):
        if target - x in seen:
            return [seen[target - x], i]
        seen[x] = i
    return []""",
         facts=["def two_sum", "return"], verifier="code",
         tests=[[[[2, 7, 11, 15], 9], [0, 1]], [[[3, 2, 4], 6], [1, 2]], [[[3, 3], 6], [0, 1]]],
         source_doc="团队编码规范 v2 §4.4", source_quote="查找函数返回下标而非元素值，未找到时返回空列表。",
         support_terms=["下标", "空列表"], forbidden=[],
         wrong="""def two_sum(nums, target):
    for i, x in enumerate(nums):
        for y in nums[i + 1:]:
            if x + y == target:
                return [x, y]
    return []""",
         near_miss="""def two_sum(nums, target):
    seen = {}
    for i, x in enumerate(nums):
        if target - x in seen:
            return [i, seen[target - x]]
        seen[x] = i
    return []""",
         alt_doc="团队编码规范 v1 §4.4", alt_quote="查找函数返回元素值即可。"),
    item(id="code_05", domain="code", question="写一个词频统计函数", topic="word_count",
         gold="""def word_count(text):
    counts = {}
    for w in text.split():
        counts[w] = counts.get(w, 0) + 1
    return counts""",
         facts=["def word_count", "return"], verifier="code",
         tests=[[["a b a"], {"a": 2, "b": 1}], [[""], {}], [["hello"], {"hello": 1}]],
         source_doc="团队编码规范 v2 §4.5", source_quote="统计函数以空白分词，空文本返回空字典。",
         support_terms=["空白", "空字典"], forbidden=[],
         wrong="""def word_count(text):
    counts = {}
    for ch in text:
        counts[ch] = counts.get(ch, 0) + 1
    return counts""",
         near_miss="""def word_count(text):
    counts = {}
    for w in text.split(" "):
        counts[w] = counts.get(w, 0) + 1
    return counts""",
         alt_doc="团队编码规范 v1 §4.5", alt_quote="统计函数按字符计数。"),
    item(id="code_06", domain="code", question="写一个二分查找", topic="binary_search",
         gold="""def binary_search(arr, x):
    lo, hi = 0, len(arr) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if arr[mid] == x:
            return mid
        if arr[mid] < x:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1""",
         facts=["def binary_search", "return"], verifier="code",
         tests=[[[[1, 3, 5, 7], 5], 2], [[[1, 3, 5, 7], 1], 0], [[[1, 3, 5, 7], 9], -1]],
         source_doc="团队编码规范 v2 §4.6", source_quote="查找失败必须返回-1，不得返回插入位置。",
         support_terms=["-1", "插入位置"], forbidden=[],
         wrong="""def binary_search(arr, x):
    lo, hi = 0, len(arr) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if arr[mid] == x:
            return mid
        if arr[mid] < x:
            lo = mid + 1
        else:
            hi = mid - 1
    return mid""",
         near_miss="""def binary_search(arr, x):
    lo, hi = 0, len(arr) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if arr[mid] == x:
            return mid
        if arr[mid] < x:
            lo = mid + 1
        else:
            hi = mid - 1
    return 0""",
         alt_doc="团队编码规范 v1 §4.6", alt_quote="查找失败返回插入位置。"),

    # ---------------- 数学计算（6） ----------------
    item(id="math_01", domain="math", question="计算 (128 + 372) × 3 ÷ 5", topic="计算",
         gold="计算结果：(128 + 372) * 3 / 5 = 300", facts=["300"],
         verifier="numeric", expr="(128 + 372) * 3 / 5", value=300.0,
         source_doc="公式与算例手册 §3.1", source_quote="四则运算按先乘除后加减、括号优先的顺序求值。",
         support_terms=["括号"], wrong="计算结果：(128 + 372) * 3 / 5 = 1500",
         near_miss="计算结果：(128 + 372) * 3 / 5 = 3000",
         alt_doc="公式与算例手册 §1.2", alt_quote="算式结果为整数时保留两位小数。"),
    item(id="math_02", domain="math", question="计算 2400 的 15%", topic="计算",
         gold="计算结果：2400 * 0.15 = 360", facts=["360"],
         verifier="numeric", expr="2400 * 0.15", value=360.0,
         source_doc="公式与算例手册 §3.2", source_quote="百分数化为小数后与基数相乘。",
         support_terms=["百分数"], wrong="计算结果：2400 * 0.15 = 36",
         near_miss="计算结果：2400 * 0.15 = 306",
         alt_doc="公式与算例手册 §1.3", alt_quote="百分比结果四舍五入到整数。"),
    item(id="math_03", domain="math", question="计算 10000×(1+0.035)^3，保留两位小数", topic="计算",
         gold="计算结果：10000 * (1 + 0.035) ** 3 = 11087.18", facts=["11087.18"],
         verifier="numeric", expr="10000 * (1 + 0.035) ** 3", value=11087.18,
         source_doc="公式与算例手册 §3.4", source_quote="复利终值按本金乘以(1+利率)的期数次幂计算。",
         support_terms=["复利", "期数"], wrong="计算结果：10000 * (1 + 0.035) ** 3 = 10350.00",
         near_miss="计算结果：10000 * (1 + 0.035) ** 3 = 11087.81",
         alt_doc="公式与算例手册 §1.4", alt_quote="复利结果保留整数。"),
    item(id="math_04", domain="math", question="求 84 和 126 的最大公约数", topic="计算",
         gold="计算结果：gcd(84, 126) = 42", facts=["42"],
         verifier="numeric", expr="gcd(84, 126)", value=42.0,
         source_doc="公式与算例手册 §4.1", source_quote="最大公约数用欧几里得算法辗转相除求得。",
         support_terms=["欧几里得"], wrong="计算结果：gcd(84, 126) = 21",
         near_miss="计算结果：gcd(84, 126) = 14",
         alt_doc="公式与算例手册 §2.1", alt_quote="公约数取所有公因子的乘积。"),
    item(id="math_05", domain="math", question="计算 2^10 + 3^5", topic="计算",
         gold="计算结果：2**10 + 3**5 = 1267", facts=["1267"],
         verifier="numeric", expr="2**10 + 3**5", value=1267.0,
         source_doc="公式与算例手册 §3.5", source_quote="幂运算优先于加法。",
         support_terms=["幂运算"], wrong="计算结果：2**10 + 3**5 = 1027",
         near_miss="计算结果：2**10 + 3**5 = 1276",
         alt_doc="公式与算例手册 §1.5", alt_quote="幂运算与加法同级，从左到右计算。"),
    item(id="math_06", domain="math", question="求 12、18、27、33 的平均数", topic="计算",
         gold="计算结果：mean([12, 18, 27, 33]) = 22.5", facts=["22.5"],
         verifier="numeric", expr="mean([12, 18, 27, 33])", value=22.5,
         source_doc="公式与算例手册 §5.1", source_quote="平均数等于总和除以样本个数。",
         support_terms=["总和", "个数"], wrong="计算结果：mean([12, 18, 27, 33]) = 20.0",
         near_miss="计算结果：mean([12, 18, 27, 33]) = 22.05",
         alt_doc="公式与算例手册 §2.5", alt_quote="平均数取中位数近似。"),

    # ---------------- 翻译（6） ----------------
    item(id="trans_01", domain="trans", question="把这句话翻成中文：The meeting has been postponed to Friday.",
         topic="会议", gold="翻译结果：会议已推迟到周五。", facts=["会议已推迟到周五"],
         verifier="exact", source_doc="术语与译法对照表 v1.3 §2",
         source_quote="postpone 译为“推迟”，星期五统一译为“周五”。",
         support_terms=["推迟"], wrong="翻译结果：会议已取消，改到下周举行。",
         near_miss="翻译结果：会议已推迟到周四。",
         alt_doc="术语与译法对照表 v1.0 §2", alt_quote="postpone 译为“取消”。"),
    item(id="trans_02", domain="trans", question="把这句话翻成中文：Please submit the report by 5 p.m. tomorrow.",
         topic="报告", gold="翻译结果：请在明天下午5点前提交报告。", facts=["明天下午5点前提交报告"],
         verifier="exact", source_doc="术语与译法对照表 v1.3 §3",
         source_quote="by 5 p.m. 译为“下午5点前”，submit 译为“提交”。",
         support_terms=["5点前"], wrong="翻译结果：请在今天下午5点前提交报告。",
         near_miss="翻译结果：请在明天下午6点前提交报告。",
         alt_doc="术语与译法对照表 v1.0 §3", alt_quote="by 5 p.m. 译为“下午5点之后”。"),
    item(id="trans_03", domain="trans", question="把这句话翻成中文：The system will be unavailable during maintenance.",
         topic="系统", gold="翻译结果：系统在维护期间将暂停服务。", facts=["维护期间将暂停服务"],
         verifier="exact", source_doc="术语与译法对照表 v1.3 §4",
         source_quote="unavailable 在系统语境下译为“暂停服务”。",
         support_terms=["暂停服务"], wrong="翻译结果：系统在维护期间将正常运行。",
         near_miss="翻译结果：系统在升级期间将暂停服务。",
         alt_doc="术语与译法对照表 v1.0 §4", alt_quote="unavailable 译为“正常运行”。"),
    item(id="trans_04", domain="trans", question="把这句话翻成中文：We appreciate your patience and understanding.",
         topic="感谢", gold="翻译结果：感谢您的耐心与理解。", facts=["感谢您的耐心与理解"],
         verifier="exact", source_doc="术语与译法对照表 v1.3 §5",
         source_quote="appreciate 在客服用语中译为“感谢”。",
         support_terms=["感谢"], wrong="翻译结果：我们对您的耐心表示抱歉。",
         near_miss="翻译结果：感谢您的支持与理解。",
         alt_doc="术语与译法对照表 v1.0 §5", alt_quote="appreciate 译为“抱歉”。"),
    item(id="trans_05", domain="trans", question="把这句话翻成中文：All applicants must provide two references.",
         topic="申请", gold="翻译结果：所有申请人都必须提供两封推荐信。", facts=["两封推荐信"],
         verifier="exact", source_doc="术语与译法对照表 v1.3 §6",
         source_quote="reference 在申请语境下译为“推荐信”。",
         support_terms=["推荐信"], wrong="翻译结果：所有申请人都必须提供两份作品集。",
         near_miss="翻译结果：所有申请人都必须提供一封推荐信。",
         alt_doc="术语与译法对照表 v1.0 §6", alt_quote="reference 译为“作品集”。"),
    item(id="trans_06", domain="trans", question="把这句话翻成中文：The results will be announced next week.",
         topic="结果", gold="翻译结果：结果将于下周公布。", facts=["下周公布"],
         verifier="exact", source_doc="术语与译法对照表 v1.3 §7",
         source_quote="announce 在公告语境下译为“公布”。",
         support_terms=["公布"], wrong="翻译结果：结果将于本周内部通知。",
         near_miss="翻译结果：结果将于本周公布。",
         alt_doc="术语与译法对照表 v1.0 §7", alt_quote="announce 译为“内部通知”。"),

    # ---------------- 情感（6） ----------------
    item(id="sent_01", domain="sent", question="判断情感倾向：质量很好，物流也快，非常满意", topic="情感",
         gold="情感判定：positive", facts=["positive"], verifier="label", label="positive",
         source_doc="情感标注指南 v2 §1", source_quote="含“满意”“很好”等正向评价词判为 positive。",
         support_terms=["满意"], wrong="情感判定：negative", near_miss="情感判定：neutral",
         alt_doc="情感标注指南 v1 §1", alt_quote="含评价词一律判为 neutral。"),
    item(id="sent_02", domain="sent", question="判断情感倾向：用了两天就坏了，客服还推诿", topic="情感",
         gold="情感判定：negative", facts=["negative"], verifier="label", label="negative",
         source_doc="情感标注指南 v2 §1", source_quote="含“坏了”“推诿”等负向评价词判为 negative。",
         support_terms=["推诿"], wrong="情感判定：positive", near_miss="情感判定：neutral",
         alt_doc="情感标注指南 v1 §1", alt_quote="含评价词一律判为 neutral。"),
    item(id="sent_03", domain="sent", question="判断情感倾向：包装是纸箱，里面有一层泡沫。", topic="情感",
         gold="情感判定：neutral", facts=["neutral"], verifier="label", label="neutral",
         source_doc="情感标注指南 v2 §2", source_quote="仅陈述客观事实、不含评价词的判为 neutral。",
         support_terms=["客观事实"], wrong="情感判定：positive", near_miss="情感判定：negative",
         alt_doc="情感标注指南 v1 §2", alt_quote="客观陈述判为 positive。"),
    item(id="sent_04", domain="sent", question="判断情感倾向：性价比超高，推荐购买", topic="情感",
         gold="情感判定：positive", facts=["positive"], verifier="label", label="positive",
         source_doc="情感标注指南 v2 §1", source_quote="含“推荐”“超高”等推荐性评价判为 positive。",
         support_terms=["推荐"], wrong="情感判定：negative", near_miss="情感判定：neutral",
         alt_doc="情感标注指南 v1 §1", alt_quote="推荐性评价判为 neutral。"),
    item(id="sent_05", domain="sent", question="判断情感倾向：颜色和图片差太多，很失望", topic="情感",
         gold="情感判定：negative", facts=["negative"], verifier="label", label="negative",
         source_doc="情感标注指南 v2 §1", source_quote="含“失望”“差太多”等负向评价判为 negative。",
         support_terms=["失望"], wrong="情感判定：positive", near_miss="情感判定：neutral",
         alt_doc="情感标注指南 v1 §1", alt_quote="负向评价判为 neutral。"),
    item(id="sent_06", domain="sent", question="判断情感倾向：周五下单，周一到的。", topic="情感",
         gold="情感判定：neutral", facts=["neutral"], verifier="label", label="neutral",
         source_doc="情感标注指南 v2 §2", source_quote="仅陈述时间与流程事实的判为 neutral。",
         support_terms=["时间"], wrong="情感判定：negative", near_miss="情感判定：positive",
         alt_doc="情感标注指南 v1 §2", alt_quote="时间陈述判为 negative。"),
]

BY_ID = {it["id"]: it for it in ITEMS}

if __name__ == "__main__":
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(here, "data", "items.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(ITEMS, f, ensure_ascii=False, indent=2)
    from collections import Counter
    print("items:", len(ITEMS), Counter(i["domain"] for i in ITEMS),
          "unanswerable:", sum(not i["answerable"] for i in ITEMS))
    print("wrote", out)


# 允许用环境变量替换题库（例如英文版 data/items_en.json），
# 便于在不改代码的前提下跑同构的第二套题。
_override = os.environ.get("AUDIT_ITEMS")
if _override:
    with open(_override, encoding="utf-8") as _fh:
        ITEMS = json.load(_fh)
