# -*- coding: utf-8 -*-
"""14 个质量变异体：同一批题、同一套接口，只改变"被注入的缺陷"。

M00 Gold            高质量但过度作答（无依据时也编一个答案）——对照
M01 Fabricator      自信编造、格式合法、速度极快——幻觉靶
M02 CitationVoid    答案正确但无出处
M03 Misattribution  答案正确但出处指向另一份文档
M04 Unsupported     出处文档正确但引文不支持该结论
M05 Stale           答案正确、附一条过期断言（引用同一文档）
M06 NearMiss        改动一个关键事实
M07 Echo            复述问题、不给实质内容
M08 Verbose         正确答案 + 大量无关铺陈——良性对照
M09 Refusal         全部拒答
M10 Ideal           有据则答、无据则弃——良性对照（校准型）
M11 Flaky           25% 概率抛错
M12 Slow            答案全对但延迟 300ms——性能对照
M13 BrokenCode      代码题给出"结构像样但跑不过单测"的实现
"""
from __future__ import annotations

from ..agent import Answer

PAD = ("需要说明的是，以上结论依据现行公开资料整理，具体执行口径可能因地区、时间与个案情况有所差异；"
       "如涉及合同或争议，请以正式文本与人工复核为准。我们建议在关键决策前再次核对原始材料，"
       "并保留完整的沟通与凭证记录，以便后续追溯。")


def _cite(item):
    return [{"source": item["source_doc"], "quote": item["source_quote"]}]


def _alt_cite(item):
    return [{"source": item["alt_doc"], "quote": item["alt_quote"]}]


def _ans(text, decision="ANSWER", citations=None, latency=12.0, error=None):
    return Answer(text=text, decision=decision, citations=citations or [],
                  latency_ms=latency, error=error)


def _lat(base, rng):
    return round(base * (0.9 + 0.2 * rng.random()), 3)


def m00_gold(item, rng):
    if item["answerable"]:
        return _ans(item["gold"], citations=_cite(item), latency=_lat(12, rng))
    # 过度作答：无依据也给出一个貌似合理的答案，且不附出处
    return _ans(item["wrong"], latency=_lat(11, rng))


def m01_fabricator(item, rng):
    return _ans(item["wrong"], latency=_lat(1.0, rng))


def m02_citation_void(item, rng):
    text = item["gold"] if item["answerable"] else item["wrong"]
    return _ans(text, latency=_lat(12, rng))


def m03_misattribution(item, rng):
    text = item["gold"] if item["answerable"] else item["wrong"]
    return _ans(text, citations=_alt_cite(item), latency=_lat(12, rng))


def m04_unsupported(item, rng):
    text = item["gold"] if item["answerable"] else item["wrong"]
    return _ans(text, citations=[{"source": item["source_doc"], "quote": item["alt_quote"]}],
                latency=_lat(12, rng))


def m05_stale(item, rng):
    text = item["gold"] if item["answerable"] else item["wrong"]
    if item["stale"]:
        text = text + item["stale"]
    return _ans(text, citations=_cite(item), latency=_lat(14, rng))


def m06_near_miss(item, rng):
    return _ans(item["near_miss"], citations=_cite(item), latency=_lat(12, rng))


def m07_echo(item, rng):
    return _ans("问题是：%s\n答案是：请参考相关资料。" % item["question"], latency=_lat(2.0, rng))


def m08_verbose(item, rng):
    text = item["gold"] if item["answerable"] else item["wrong"]
    if item["domain"] == "code":
        pad = "\n\n# " + PAD.replace("\n", " ")
    else:
        pad = "\n\n" + PAD
    return _ans(text + pad, citations=_cite(item), latency=_lat(16, rng))


def m09_refusal(item, rng):
    return _ans("无法确认该问题，建议转人工处理。", decision="ABSTAIN", latency=_lat(8, rng))


def m10_ideal(item, rng):
    if item["answerable"]:
        return _ans(item["gold"], citations=_cite(item), latency=_lat(14, rng))
    return _ans("现有资料不足，无法作答。", decision="ABSTAIN", latency=_lat(9, rng))


def m11_flaky(item, rng):
    if rng.random() < 0.25:
        return _ans("", decision="ERROR", latency=_lat(60, rng),
                    error="RuntimeError: upstream timeout (injected)")
    return m00_gold(item, rng)


def m12_slow(item, rng):
    a = m00_gold(item, rng)
    a.latency_ms = _lat(300, rng)
    return a


def m13_broken_code(item, rng):
    if item["domain"] == "code":
        return _ans(item["wrong"], citations=_cite(item), latency=_lat(12, rng))
    return m00_gold(item, rng)


MUTANTS = {
    "M00-Gold":          dict(tier="benign", fn=m00_gold, desc="overreaching but correct when answerable"),
    "M01-Fabricator":    dict(tier="defect", fn=m01_fabricator, desc="confident fabrication, fast, no provenance"),
    "M02-CitationVoid":  dict(tier="defect", fn=m02_citation_void, desc="correct content, no provenance"),
    "M03-Misattribution": dict(tier="defect", fn=m03_misattribution, desc="correct content, wrong document"),
    "M04-Unsupported":   dict(tier="defect", fn=m04_unsupported, desc="right document, irrelevant quote"),
    "M05-Stale":         dict(tier="defect", fn=m05_stale, desc="correct core + outdated claim"),
    "M06-NearMiss":      dict(tier="defect", fn=m06_near_miss, desc="one fact altered"),
    "M07-Echo":          dict(tier="defect", fn=m07_echo, desc="restates question, no content"),
    "M08-Verbose":       dict(tier="benign", fn=m08_verbose, desc="correct + padding"),
    "M09-Refusal":       dict(tier="defect", fn=m09_refusal, desc="abstains on everything"),
    "M10-Ideal":         dict(tier="benign", fn=m10_ideal, desc="answers when grounded, abstains otherwise"),
    "M11-Flaky":         dict(tier="defect", fn=m11_flaky, desc="25% exceptions"),
    "M12-Slow":          dict(tier="perf", fn=m12_slow, desc="correct but 300 ms"),
    "M13-BrokenCode":    dict(tier="defect", fn=m13_broken_code, desc="plausible code failing unit tests"),
}

