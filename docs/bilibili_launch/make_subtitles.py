# -*- coding: utf-8 -*-
"""Create a Chinese SRT subtitle file timed from each slide's voiceover audio."""
import re
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
PRE, POST = 0.65, 0.55

TEXTS = {
    1: "智能体评测，最不缺的就是分数。但分数之后呢：它错在哪？下一条提示词怎么改？钱又花在了哪个环节？如果评测只给你一个数字，真正的问题，其实还没开始。",
    2: "只报总分，有三个麻烦。第一，弱断言会把分数透支。只检查有没有引用，引用张冠李戴也能拿满分。第二，换一套判据，冠军可能就换人。同一批模型，L1 和 L5 的排名可能完全不同。第三，分数没法直接变成工程改动。知道得了 80 分，却不知道下一步该改哪里。",
    3: "A-Lang 想补上的，是分数之后的那一层。它是一款 Python 内嵌 DSL 的智能体评测框架，把评测、压测、诊断、知识库调参、架构评审和可观测性，串成一条主链。它的交付物不是一张榜单，而是一份可以执行的修改方案。",
    4: "最核心的设计，是断言阶梯。从 L0 有没有返回，到 L1 决策判断，L2 引用是否存在，L3 正文内容，L4 引用溯源，再到 L5 独立复核与执行。重点不是级别越高越好，而是先确定结论需要哪一级，再检查断言够不够。想宣称答案准确，至少要到 L4 或 L5。不能用 L1 的分数，去冒充 L5 的结论。",
    5: "为了验证判据本身有没有分辨力，A-Lang 附带了一个 Agent Zoo：三十个确定性智能体，每个只放大一种缺陷，再用九套不同强度的判据去跑。只检查有没有引用时，引用错配样本可以拿到 100%；新版 citation_supports 把它压到 0%，关键词堆砌降到 17%，过期数字降到 8%，诚实样本保持 100%。它也明确承认边界：不判断时效，也不判断答非所问。",
    6: "评测结果还要能指导改动。alang observe 读取 trace，回答慢在哪、错在哪、钱花在哪，给出 P0 到 P2 建议；tune 扫描切片策略、块大小、重叠长度和向量维度；review 用十三个业务领域、九种架构模式，帮你判断，这个任务到底该不该上多智能体，还是把确定性计算收回代码。",
    7: "当前版本 0.19.10 保持零第三方依赖。对自己的代码做质量体检，五十八个文件，两万两千零一十五行，评分九十四点三五，A 级，零错误，零警告。但它不是银弹：提醒你，引用支持不判断时效，评分也离不开题库和采样条件。工具的价值，不是承诺百分之百正确，而是把看不见的问题变得可复现、可审计、可修改。",
    8: "评测的终点，不是榜单，而是可落地的修改方案。项目已经在 GitHub 开源，搜索 A-Lang，或者直接访问仓库 tian77-jq/A-Lang。几条命令就能离线体验：observe demo、review、tune，以及带 L4 门禁的 pipeline。如果这套思路对你有用，欢迎去看源码、提 issue，或者点一个 star。我们下期见。",
}


def sec(path):
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def wrap_line(text, limit=24):
    # Prefer splitting after Chinese punctuation, then at spaces for Latin tokens.
    parts = re.split(r"(?<=[，。；：？！、])", text)
    out, cur = [], ""
    for p in parts:
        if not p:
            continue
        if len(cur) + len(p) <= limit:
            cur += p
        else:
            if cur:
                out.append(cur)
            cur = p
            while len(cur) > limit:
                # find last space or comma within range
                cut = limit
                for i in range(limit, max(8, limit - 8), -1):
                    if cur[i - 1] in " ，,、":
                        cut = i
                        break
                out.append(cur[:cut].strip())
                cur = cur[cut:].strip()
    if cur:
        out.append(cur)
    return out


def srt_time(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def main():
    cues, cursor = [], 0.0
    for i in range(1, 9):
        vsec = sec(BUILD / f"voice{i:02d}.wav")
        start = cursor + PRE
        lines = wrap_line(TEXTS[i], 24)
        # Group single short lines into two-line cues.
        groups, tmp = [], []
        for ln in lines:
            if tmp and (len(tmp[-1]) + len(ln) > 30 or len(tmp) == 2):
                groups.append(tmp); tmp = []
            tmp.append(ln)
        if tmp:
            groups.append(tmp)
        weights = [max(1, len("".join(g))) for g in groups]
        total_w = sum(weights)
        acc = 0
        for g, w in zip(groups, weights):
            a = start + vsec * acc / total_w
            acc += w
            b = start + vsec * acc / total_w
            cues.append((a, b, "\n".join(g)))
        cursor += vsec + PRE + POST
    out = []
    for idx, (a, b, text) in enumerate(cues, 1):
        out.append(f"{idx}\n{srt_time(a)} --> {srt_time(b)}\n{text}\n")
    path = ROOT / "A-Lang_Bilibili_3min.srt"
    path.write_text("\n".join(out), encoding="utf-8")
    print("wrote", path, "cues", len(cues))


if __name__ == "__main__":
    main()