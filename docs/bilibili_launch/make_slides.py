# -*- coding: utf-8 -*-
"""Render 1920x1080 slide images for the A-Lang Bilibili launch video."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H = 1920, 1080
ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
BUILD.mkdir(parents=True, exist_ok=True)

FONT_R = r"C:\Windows\Fonts\msyh.ttc"
FONT_B = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_L = r"C:\Windows\Fonts\msyhl.ttc"
FONT_M = r"C:\Windows\Fonts\consola.ttf"
FONT_MB = r"C:\Windows\Fonts\consolab.ttf"

BG0 = (8, 10, 26)
BG1 = (15, 18, 46)
WHITE = (244, 247, 255)
MUTED = (166, 178, 214)
DIM = (112, 124, 168)
PURPLE = (124, 92, 255)
CYAN = (82, 229, 255)
GREEN = (72, 231, 163)
AMBER = (255, 204, 92)
RED = (255, 115, 132)
LINE = (124, 92, 255, 62)


def font(size, kind="r"):
    path = {"r": FONT_R, "b": FONT_B, "l": FONT_L, "m": FONT_M, "mb": FONT_MB}[kind]
    return ImageFont.truetype(path, size)


def base_canvas():
    im = Image.new("RGBA", (W, H), BG0 + (255,))
    px = im.load()
    for y in range(H):
        t = y / (H - 1)
        # ease-in blend from deep navy to blue-violet
        te = t * t * (3 - 2 * t)
        r = int(BG0[0] + (BG1[0] - BG0[0]) * te)
        g = int(BG0[1] + (BG1[1] - BG0[1]) * te)
        b = int(BG0[2] + (BG1[2] - BG0[2]) * te)
        for x in range(W):
            px[x, y] = (r, g, b, 255)

    # soft glows
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((1180, -380, 2280, 720), fill=(91, 61, 255, 95))
    gd.ellipse((1300, 240, 2260, 1200), fill=(36, 181, 255, 55))
    gd.ellipse((-500, 620, 760, 1680), fill=(121, 71, 255, 42))
    glow = glow.filter(ImageFilter.GaussianBlur(190))
    im = Image.alpha_composite(im, glow)

    # faint grid
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for x in range(0, W + 1, 80):
        od.line((x, 0, x, H), fill=(143, 162, 255, 10), width=1)
    for y in range(0, H + 1, 80):
        od.line((0, y, W, y), fill=(143, 162, 255, 10), width=1)
    # top-left accent line
    od.line((118, 112, 262, 112), fill=PURPLE + (230,), width=4)
    im = Image.alpha_composite(im, ov)
    return im.convert("RGB")


def overlay(im, fn):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fn(ImageDraw.Draw(ov))
    return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")


def alpha_rect(im, box, fill=(255, 255, 255, 14), outline=(124, 92, 255, 62), radius=28, width=2):
    def f(d):
        d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)
    return overlay(im, f)


def header(im, title, subtitle=None, page=2, total=8):
    d = ImageDraw.Draw(im)
    d.text((120, 56), "A-LANG  /  0.19.10", font=font(27, "b"), fill=MUTED)
    d.text((1800, 56), f"{page:02d} / {total:02d}", font=font(26, "m"), fill=DIM, anchor="ra")
    d.text((120, 142), title, font=font(72, "b"), fill=WHITE)
    if subtitle:
        d.text((124, 238), subtitle, font=font(30, "r"), fill=MUTED)
    d.text((120, 1020), "A-Lang · 智能体评测的下一层", font=font(23, "r"), fill=(100, 112, 152))
    d.text((1800, 1020), "evaluation → action", font=font(23, "m"), fill=(100, 112, 152), anchor="ra")


def wrap(d, text, fnt, width):
    lines, cur = [], ""
    for ch in text:
        test = cur + ch
        if d.textlength(test, font=fnt) <= width:
            cur = test
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def slide01():
    # Use the generated cover as the opening frame.
    im = Image.open(ROOT / "cover.png").convert("RGB")
    im = im.resize((W, H), Image.LANCZOS)
    d = ImageDraw.Draw(im)
    d.rectangle((0, H - 8, W, H), fill=(10, 12, 32))
    d.rectangle((0, H - 8, int(W * 0.02), H), fill=CYAN)
    im.save(BUILD / "slide01.png")


def slide02():
    im = base_canvas()
    header(im, "只报总分，问题才刚开始", page=2)
    cards = [
        ("01", "弱断言透支分数", "只查“有没有引用”，引用张冠李戴也能拿满分；弱判据把高分做成了空壳。", AMBER),
        ("02", "换判据，换冠军", "同一批模型，L1 与 L5 的排名可能完全不同；只报一个总分，甚至不知道排名代表什么。", CYAN),
        ("03", "分数变不成改动", "知道得了 80 分，却不知道下一条提示词怎么改、钱花在哪个环节、代码先动哪里。", PURPLE),
    ]
    for i, (num, t, body, accent) in enumerate(cards):
        x = 120 + i * 573
        im = alpha_rect(im, (x, 300, x + 533, 720), fill=(255, 255, 255, 11), outline=accent + (70,), radius=30)
        # accent top strip
        im = overlay(im, lambda d, x=x, accent=accent: d.rounded_rectangle((x + 30, 300, x + 110, 308), radius=4, fill=accent + (255,)))
        d = ImageDraw.Draw(im)
        d.text((x + 34, 330), num, font=font(30, "m"), fill=accent)
        d.text((x + 34, 388), t, font=font(46, "b"), fill=WHITE)
        for li, line in enumerate(wrap(d, body, font(30, "r"), 460)):
            d.text((x + 34, 490 + li * 48), line, font=font(30, "r"), fill=MUTED)
    im = overlay(im, lambda dr: dr.rounded_rectangle((120, 790, 1800, 900), radius=26, fill=(255, 255, 255, 11), outline=(255, 204, 92, 66), width=2))
    d = ImageDraw.Draw(im)
    d.rectangle((150, 818, 156, 872), fill=AMBER)
    d.text((184, 820), "如果评测只给你一个数字，真正的问题还没开始。", font=font(42, "b"), fill=WHITE)
    im.save(BUILD / "slide02.png")


def slide03():
    im = base_canvas()
    header(im, "A-Lang：分数之后的评测层", "Python 内嵌 DSL · 把评测、诊断与改造串成一条主链", page=3)
    chips = [
        ("eval", "评测", CYAN),
        ("press", "压测", PURPLE),
        ("tune", "调参", CYAN),
        ("review", "评审", AMBER),
        ("observe", "可观测", PURPLE),
    ]
    for i, (cmd, zh, accent) in enumerate(chips):
        x = 120 + i * 336
        im = alpha_rect(im, (x, 326, x + 300, 436), fill=(255, 255, 255, 12), outline=accent + (80,), radius=24)
        d = ImageDraw.Draw(im)
        d.text((x + 26, 346), cmd, font=font(27, "m"), fill=accent)
        d.text((x + 26, 384), zh, font=font(34, "b"), fill=WHITE)
        if i < 4:
            d.text((x + 307, 358), "→", font=font(38, "r"), fill=(129, 143, 191))
    # three layers
    layers = [
        ("输入", "套件 / 断言 / trace / 任务画像"),
        ("分析", "断言强度 · 知识库 · 架构 · 成本"),
        ("输出", "P0 / P1 / P2 修改建议"),
    ]
    for i, (k, v) in enumerate(layers):
        x = 120 + i * 573
        im = alpha_rect(im, (x, 492, x + 533, 626), fill=(8, 10, 28, 120), outline=(129, 143, 191, 42), radius=24)
        d = ImageDraw.Draw(im)
        d.text((x + 30, 512), k, font=font(24, "b"), fill=DIM)
        d.text((x + 30, 556), v, font=font(29, "r"), fill=WHITE)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((120, 690, 1800, 906), radius=30, fill=(15, 20, 48, 190), outline=(82, 229, 255, 62), width=2)
    d.text((160, 720), "交付物不是一张榜单，", font=font(58, "b"), fill=WHITE)
    d.text((160, 800), "而是一份可执行的修改方案。", font=font(58, "b"), fill=CYAN)
    d.text((1635, 760), "→", font=font(120, "b"), fill=(82, 229, 255, 90))
    im.save(BUILD / "slide03.png")


def slide04():
    im = base_canvas()
    header(im, "先问结论需要哪一级，再看断言够不够", "六级断言阶梯：级别不是越高越好，而是要和你要下的结论匹配", page=4)
    levels = [
        ("L0", "Liveness", "有没有返回", 150, (92, 105, 156)),
        ("L1", "Decision", "决策与错误", 220, (102, 100, 206)),
        ("L2", "Attribution", "引用是否存在", 300, (105, 100, 238)),
        ("L3", "Content", "正文内容", 390, (84, 136, 248)),
        ("L4", "Provenance", "引用指向文档", 490, (70, 188, 246)),
        ("L5", "Verification", "独立复核 · 执行", 600, (69, 224, 224)),
    ]
    base_y = 870
    for i, (lv, name, zh, hgt, color) in enumerate(levels):
        x = 140 + i * 277
        y = base_y - hgt
        im = alpha_rect(im, (x, y, x + 246, base_y), fill=color + (46,), outline=color + (150,), radius=22)
        d = ImageDraw.Draw(im)
        d.text((x + 22, y + 20), lv, font=font(42, "mb"), fill=WHITE)
        d.text((x + 22, y + 78), name, font=font(24, "b"), fill=color)
        for j, line in enumerate(wrap(d, zh, font(26, "r"), 200)):
            d.text((x + 22, y + 122 + j * 34), line, font=font(26, "r"), fill=MUTED)
    im = overlay(im, lambda dr: dr.rounded_rectangle((120, 900, 1800, 980), radius=22, fill=(255, 204, 92, 20), outline=(255, 204, 92, 76), width=2))
    d = ImageDraw.Draw(im)
    d.text((154, 918), "宣称「答案准确」", font=font(32, "r"), fill=AMBER)
    d.text((470, 918), "→", font=font(34, "r"), fill=AMBER)
    d.text((530, 914), "至少到 L4 / L5", font=font(40, "b"), fill=WHITE)
    d.text((1180, 920), "不能用 L1 的分数，去冒充 L5 的结论", font=font(29, "r"), fill=MUTED)
    im.save(BUILD / "slide04.png")


def slide05():
    im = base_canvas()
    header(im, "判据本身，也要被评测", "Agent Zoo：用已知缺陷的智能体，反向检验评测口径的分辨力", page=5)
    # left card
    im = alpha_rect(im, (120, 300, 730, 820), fill=(255, 255, 255, 10), outline=(82, 229, 255, 60), radius=30)
    d = ImageDraw.Draw(im)
    d.text((156, 328), "AGENT ZOO", font=font(28, "mb"), fill=CYAN)
    d.text((154, 360), "30", font=font(148, "b"), fill=WHITE)
    d.text((410, 430), "个确定性智能体", font=font(34, "b"), fill=WHITE)
    d.text((156, 548), "每个只放大一种缺陷", font=font(30, "r"), fill=MUTED)
    d.text((156, 602), "假引用 · 关键词堆砌 · 过期数字", font=font(27, "r"), fill=MUTED)
    d.text((156, 644), "张冠李戴 · 工具假轨迹 · 复读机", font=font(27, "r"), fill=MUTED)
    d.text((156, 730), "同一批题 × 9 套判据强度", font=font(30, "b"), fill=AMBER)
    # right card
    im = alpha_rect(im, (780, 300, 1800, 820), fill=(255, 255, 255, 10), outline=(124, 92, 255, 62), radius=30)
    d = ImageDraw.Draw(im)
    d.text((818, 328), "citation_supports 实测", font=font(31, "b"), fill=CYAN)
    d.text((1420, 332), "越高越会“支持答案”", font=font(24, "r"), fill=DIM)
    rows = [
        ("诚实样本", 100, GREEN),
        ("引用错配", 0, RED),
        ("关键词堆砌", 17, AMBER),
        ("过期数字", 8, RED),
    ]
    for i, (label, val, color) in enumerate(rows):
        y = 404 + i * 82
        d.text((818, y + 6), label, font=font(29, "r"), fill=WHITE)
        bx, bw = 1010, 570
        d.rounded_rectangle((bx, y + 12, bx + bw, y + 36), radius=12, fill=(38, 46, 78))
        if val > 0:
            d.rounded_rectangle((bx, y + 12, bx + max(22, int(bw * val / 100)), y + 36), radius=12, fill=color)
        d.text((1716, y + 2), f"{val}%", font=font(34, "mb"), fill=color, anchor="ra")
    d.text((818, 748), "数字要在被引文档中出现；再检查最长连续匹配比例", font=font(25, "r"), fill=MUTED)
    # quote
    im = overlay(im, lambda dr: dr.rounded_rectangle((120, 858, 1800, 974), radius=24, fill=(255, 255, 255, 9), outline=(82, 229, 255, 42)))
    d = ImageDraw.Draw(im)
    d.text((150, 874), "旧口径：只查“有没有引用” → 引用错配样本也能拿 100%", font=font(27, "r"), fill=MUTED)
    d.text((150, 918), "边界：不判断时效，也不判断答非所问。判据的价值，也在于它诚实说出自己抓不住什么。", font=font(28, "b"), fill=WHITE)
    im.save(BUILD / "slide05.png")


def slide06():
    im = base_canvas()
    header(im, "从 trace 到改造清单", "不是告诉你“得了多少分”，而是告诉你“下一步改什么”", page=6)
    cards = [
        ("alang observe", "慢在哪 · 错在哪 · 钱花在哪", ["P50–P99 / 关键路径", "成本按模型、按环节归因", "输出 P0 / P1 / P2 建议"], CYAN),
        ("alang tune", "切片 × 块大小 × 重叠 × 向量维度", ["recall@k / precision / MRR", "句尾完整性、平均上下文成本", "把参数扫描变成可执行建议"], PURPLE),
        ("alang review", "13 领域 × 9 架构 × 9 维度", ["匹配 / 过度设计 / 架构偏轻", "迁移路径与产品就绪度", "先判断该不该上多智能体"], AMBER),
    ]
    for i, (cmd, lead, bullets, accent) in enumerate(cards):
        x = 120 + i * 573
        im = alpha_rect(im, (x, 300, x + 533, 790), fill=(255, 255, 255, 11), outline=accent + (70,), radius=30)
        d = ImageDraw.Draw(im)
        d.text((x + 32, 330), "TOOL", font=font(23, "mb"), fill=accent)
        d.text((x + 32, 370), cmd, font=font(37, "mb"), fill=WHITE)
        d.rounded_rectangle((x + 32, 434, x + 500, 436), radius=1, fill=accent + (100,))
        for j, line in enumerate(wrap(d, lead, font(29, "b"), 460)):
            d.text((x + 32, 464 + j * 42), line, font=font(29, "b"), fill=accent)
        yy = 568
        for b in bullets:
            d.text((x + 32, yy), "·", font=font(30, "b"), fill=accent)
            for j, line in enumerate(wrap(d, b, font(26, "r"), 430)):
                d.text((x + 58, yy + j * 37), line, font=font(26, "r"), fill=MUTED)
            yy += 64
    im = overlay(im, lambda dr: dr.rounded_rectangle((120, 836, 1800, 952), radius=24, fill=(6, 8, 24, 210), outline=(82, 229, 255, 58), width=2))
    d = ImageDraw.Draw(im)
    d.text((154, 872), "$", font=font(36, "mb"), fill=GREEN)
    d.text((194, 870), "python -m alang observe --demo", font=font(37, "m"), fill=WHITE)
    d.text((1460, 878), "trace JSONL / OTel 风格字段", font=font(23, "r"), fill=DIM)
    im.save(BUILD / "slide06.png")


def slide07():
    im = base_canvas()
    header(im, "工程基本盘与诚实边界", "可复现、可审计、可修改，比“承诺 100% 正确”更重要", page=7)
    metrics = [
        ("58 / 22,015", "文件 / 行代码", CYAN),
        ("94.35", "代码质量评分 · A", GREEN),
        ("0 / 0", "error / warning", AMBER),
        ("0", "第三方依赖", PURPLE),
    ]
    for i, (big, small, accent) in enumerate(metrics):
        col, row = i % 2, i // 2
        x, y = 120 + col * 420, 300 + row * 278
        im = alpha_rect(im, (x, y, x + 392, y + 244), fill=(255, 255, 255, 10), outline=accent + (65,), radius=26)
        d = ImageDraw.Draw(im)
        d.text((x + 30, y + 36), big, font=font(66 if i else 56, "b"), fill=accent if i else WHITE)
        d.text((x + 32, y + 158), small, font=font(26, "r"), fill=MUTED)
    # right card
    im = alpha_rect(im, (980, 300, 1800, 822), fill=(255, 255, 255, 10), outline=(124, 92, 255, 62), radius=30)
    d = ImageDraw.Draw(im)
    d.text((1020, 330), "边界写清楚，工具才可信", font=font(38, "b"), fill=WHITE)
    lines = [
        "评分离不开题库与采样条件，不能脱离条件当普遍真理",
        "citation_supports 不判断时效，也不判断答非所问",
        "它需要评测方显式提供语料，短句天然宽松",
        "0.19.10 已发布在 GitHub Release",
        "评测不是银弹，而是一套可复现的工程反馈",
    ]
    for i, line in enumerate(lines):
        y = 404 + i * 74
        d.ellipse((1022, y + 12, 1038, y + 28), fill=CYAN if i < 4 else AMBER)
        for j, ln in enumerate(wrap(d, line, font(28, "r"), 700)):
            d.text((1058, y + j * 38), ln, font=font(28, "r"), fill=MUTED if i < 3 else WHITE)
    im = overlay(im, lambda dr: dr.rounded_rectangle((120, 846, 1800, 968), radius=26, fill=(255, 255, 255, 10), outline=(82, 229, 255, 60), width=2))
    d = ImageDraw.Draw(im)
    d.text((152, 868), "工具的价值，不是承诺 100% 正确，", font=font(39, "b"), fill=WHITE)
    d.text((152, 922), "而是把看不见的问题变得可复现、可审计、可修改。", font=font(34, "r"), fill=CYAN)
    im.save(BUILD / "slide07.png")


def slide08():
    im = base_canvas()
    header(im, "评测的终点，是下一次改动", page=8)
    d = ImageDraw.Draw(im)
    d.text((122, 320), "评测的终点", font=font(88, "b"), fill=WHITE)
    d.text((122, 428), "不是榜单，", font=font(88, "b"), fill=WHITE)
    d.text((122, 536), "而是可落地的", font=font(78, "b"), fill=WHITE)
    d.text((122, 636), "修改方案。", font=font(96, "b"), fill=CYAN)
    d.rounded_rectangle((122, 804, 930, 878), radius=37, fill=(124, 92, 255, 44), outline=(124, 92, 255, 140), width=2)
    d.text((160, 820), "GitHub · tian77-jq/A-Lang", font=font(31, "mb"), fill=WHITE)
    d.text((124, 910), "搜索 A-Lang  ·  欢迎 Issue / Star", font=font(30, "r"), fill=MUTED)
    # quick start terminal
    im = alpha_rect(im, (1010, 300, 1800, 900), fill=(5, 7, 22, 220), outline=(82, 229, 255, 78), radius=28)
    d = ImageDraw.Draw(im)
    d.text((1052, 330), "QUICK START", font=font(26, "mb"), fill=CYAN)
    d.rounded_rectangle((1052, 378, 1756, 380), radius=1, fill=(82, 229, 255, 75))
    lines = [
        ("$ ", True),
        ("python -m alang observe --demo", False),
    ]
    cmds = [
        "python -m alang observe --demo",
        "python -m alang review --preset fin_multiagent",
        "    --md review.md",
        "python -m alang tune --k 3 --md tune.md",
        "    --json tune.json",
        "python -m alang pipeline --agent mock",
        "    --require-level L4",
    ]
    y = 408
    for line in cmds:
        if line.startswith("    "):
            d.text((1108, y), line[4:], font=font(25, "m"), fill=(180, 192, 226))
        else:
            d.text((1052, y), "$", font=font(27, "mb"), fill=GREEN)
            d.text((1084, y), line, font=font(25, "m"), fill=WHITE)
        y += 55
    d.text((1052, 828), "离线可跑  ·  GitHub Release v0.19.10", font=font(24, "r"), fill=DIM)
    im.save(BUILD / "slide08.png")


def main():
    slide01(); slide02(); slide03(); slide04()
    slide05(); slide06(); slide07(); slide08()
    print("rendered:", ", ".join(p.name for p in sorted(BUILD.glob("slide*.png"))))


if __name__ == "__main__":
    main()