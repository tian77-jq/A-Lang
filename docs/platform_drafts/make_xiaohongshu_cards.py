from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import math

W, H = 1080, 1440
OUT = Path(__file__).resolve().parent / "xiaohongshu"
OUT.mkdir(parents=True, exist_ok=True)

FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"


def font(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)


def bg():
    img = Image.new("RGB", (W, H), "#05070d")
    px = img.load()
    for y in range(H):
        for x in range(0, W, 2):
            t = y / H
            r = int(5 + 7 * (1 - t))
            g = int(8 + 10 * (1 - t))
            b = int(14 + 24 * (1 - t))
            px[x, y] = (r, g, b)
            if x + 1 < W:
                px[x + 1, y] = (r, g, b)
    # glow layers
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((620, -220, 1300, 520), fill=(98, 232, 255, 62))
    gd.ellipse((-380, 860, 380, 1680), fill=(155, 140, 255, 54))
    glow = glow.filter(ImageFilter.GaussianBlur(130))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    d = ImageDraw.Draw(img)
    # fine grid
    for x in range(0, W, 90):
        d.line((x, 0, x, H), fill=(18, 28, 44), width=1)
    for y in range(0, H, 90):
        d.line((0, y, W, y), fill=(18, 28, 44), width=1)
    return img


def rr(d, box, radius, fill, outline=None, width=1):
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def pill(d, x, y, text, color=(98, 232, 255), fg="#05070d", size=28, padx=24, pady=12):
    f = font(size, True)
    bbox = d.textbbox((0, 0), text, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    w = tw + padx * 2
    h = th + pady * 2
    rr(d, (x, y, x + w, y + h), h // 2, color)
    d.text((x + padx, y + pady - bbox[1]), text, font=f, fill=fg)
    return x + w


def footer(d, page, label="A-Lang · 从打分器到修改器"):
    d.text((72, H - 82), label, font=font(25), fill="#7f8ba6")
    d.text((W - 120, H - 82), f"{page}/6", font=font(25), fill="#7f8ba6")


def wrap_text(d, text, f, max_width):
    lines = []
    for paragraph in text.split("\n"):
        cur = ""
        for ch in paragraph:
            if d.textlength(cur + ch, font=f) <= max_width:
                cur += ch
            else:
                if cur:
                    lines.append(cur)
                cur = ch
        lines.append(cur)
    return lines


def text_block(d, x, y, text, f, fill, max_width, line_h=None, spacing=10):
    lines = wrap_text(d, text, f, max_width)
    line_h = line_h or int(f.size * 1.42)
    for i, line in enumerate(lines):
        d.text((x, y + i * (line_h + spacing)), line, font=f, fill=fill)
    return y + len(lines) * (line_h + spacing)


# 1. cover
img = bg()
d = ImageDraw.Draw(img)
pill(d, 72, 82, "A-Lang · 0.19.10 · 开源", (98, 232, 255), "#05070d", 27)
d.text((72, 222), "智能体评测的", font=font(88, True), fill="#f4f7ff")
d.text((72, 340), "100 分，", font=font(156, True), fill="#62e8ff")
d.text((72, 530), "可能是假的？", font=font(128, True), fill="#f4f7ff")
rr(d, (72, 718, W - 72, 874), 30, (16, 27, 50), (48, 75, 112), 2)
d.text((110, 752), "30 个「坏 Agent」反向测试判据", font=font(46, True), fill="#c4ff7a")
d.text((110, 816), "先看尺子有没有问题，再谈模型好不好", font=font(30), fill="#b5bfd6")
# ladder pills
levels = ["L0", "L1", "L2", "L3", "L4", "L5"]
x = 72
for i, lv in enumerate(levels):
    rr(d, (x, 973, x + 148, 1116), 24, (17, 26, 48) if i < 5 else (98, 232, 255), (46, 64, 96), 2)
    d.text((x + 29, 997), lv, font=font(46, True), fill="#f4f7ff" if i < 5 else "#05070d")
    d.text((x + 27, 1060), "断言", font=font(25), fill="#95a1bb" if i < 5 else "#0a1830")
    x += 160
d.text((72, 1212), "从「打分器」到「修改器」", font=font(48, True), fill="#f4f7ff")
d.text((72, 1282), "MIT 开源 · 纯 Python 标准库 · 离线可跑", font=font(29), fill="#95a1bb")
footer(d, 1)
img.save(OUT / "01_cover.png")

# 2. weak assertion 1
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "反直觉现象 01", (255, 197, 110), "#241500", 27)
d.text((72, 190), "只查「有没有返回」", font=font(76, True), fill="#f4f7ff")
d.text((72, 290), "会发生什么？", font=font(76, True), fill="#f4f7ff")
rr(d, (72, 442, W - 72, 720), 32, (16, 27, 50), (48, 75, 112), 2)
d.text((110, 486), "一个只会复读问题的 Agent", font=font(37), fill="#b5bfd6")
d.text((110, 566), "也能拿 100 分", font=font(76, True), fill="#ffc56e")
rr(d, (72, 784, W - 72, 1024), 32, (15, 27, 48), (44, 105, 136), 2)
d.text((110, 826), "问题不在模型", font=font(35), fill="#95a1bb")
d.text((110, 890), "而在判分器看不见错误", font=font(52, True), fill="#62e8ff")
d.text((72, 1110), "分数只能证明「程序没崩」，", font=font(42), fill="#f4f7ff")
d.text((72, 1172), "不能证明「回答得对」。", font=font(42, True), fill="#f4f7ff")
footer(d, 2)
img.save(OUT / "02_weak_liveness.png")

# 3. weak assertion 2
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "反直觉现象 02", (255, 197, 110), "#241500", 27)
d.text((72, 190), "只查「有引用」", font=font(80, True), fill="#f4f7ff")
d.text((72, 296), "也不行", font=font(112, True), fill="#ff7a90")
rr(d, (72, 472, W - 72, 716), 32, (16, 27, 50), (48, 75, 112), 2)
d.text((110, 512), "引用真实文档", font=font(42), fill="#f4f7ff")
d.text((110, 580), "但正文答的是另一件事", font=font(42), fill="#f4f7ff")
d.text((110, 658), "near_miss_cite = 100%", font=font(38, True), fill="#ff7a90")
rr(d, (72, 782, W - 72, 1044), 32, (15, 27, 48), (44, 105, 136), 2)
d.text((110, 824), "加入 citation_supports 后", font=font(35), fill="#95a1bb")
d.text((110, 890), "100% → 0%", font=font(88, True), fill="#62e8ff")
d.text((72, 1122), "引用存在 ≠ 引用支持答案", font=font(52, True), fill="#f4f7ff")
footer(d, 3)
img.save(OUT / "03_weak_citation.png")

# 4. table
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "实测证据", (196, 255, 122), "#102000", 27)
d.text((72, 188), "30 个「坏 Agent」", font=font(76, True), fill="#f4f7ff")
d.text((72, 284), "把判据盲区打了出来", font=font(60, True), fill="#f4f7ff")
# table card
rr(d, (56, 420, W - 56, 1150), 32, (15, 25, 46), (48, 68, 100), 2)
cols = [90, 470, 720]
headers = ["测试样本", "旧口径", "citation_supports"]
for i, h in enumerate(headers):
    d.text((cols[i], 458), h, font=font(28, True), fill="#95a1bb")
d.line((88, 516, W - 88, 516), fill=(52, 70, 102), width=2)
rows = [
    ("诚实样本", "100%", "100%", "#c4ff7a"),
    ("引用错配", "100%", "0%", "#ff7a90"),
    ("关键词堆砌", "100%", "17%", "#ffc56e"),
    ("复读加引用", "100%", "33%", "#ffc56e"),
    ("过期数字", "100%", "8%", "#ff7a90"),
]
y = 544
for name, old, new, color in rows:
    d.text((cols[0], y + 8), name, font=font(34, True), fill="#f4f7ff")
    d.text((cols[1], y + 8), old, font=font(34), fill="#95a1bb")
    d.text((cols[2], y + 8), new, font=font(38, True), fill=color)
    d.line((88, y + 74, W - 88, y + 74), fill=(30, 44, 68), width=1)
    y += 96
d.text((72, 1196), "同一个 Agent，换一把尺子，分数就变了。", font=font(37), fill="#b5bfd6")
footer(d, 4)
img.save(OUT / "04_evidence_table.png")

# 5. L0-L5 ladder
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "核心设计", (155, 140, 255), "#f4f7ff", 27)
d.text((72, 188), "先问一句：", font=font(56), fill="#b5bfd6")
d.text((72, 266), "你的断言够硬吗？", font=font(76, True), fill="#f4f7ff")
items = [
    ("L0", "有没有返回", "只看程序是否活着"),
    ("L1", "decision / no_error", "只看该拒答有没有拒答"),
    ("L2", "引用 id 是否存在", "能抓空引用"),
    ("L3", "正文是否包含金标事实", "能抓数字错"),
    ("L4", "引用是否指向具体文档", "能抓张冠李戴"),
    ("L5", "独立复核 / 重算 / 执行", "才能接近真实可靠"),
]
y = 408
for i, (lv, title, desc) in enumerate(items):
    active = i >= 4
    rr(d, (72, y, W - 72, y + 126), 26, (16, 28, 52) if active else (13, 20, 36), (54, 135, 165) if active else (46, 64, 96), 2)
    rr(d, (98, y + 24, 196, y + 102), 20, (98, 232, 255) if active else (37, 52, 80))
    d.text((115, y + 34), lv, font=font(42, True), fill="#05070d" if active else "#f4f7ff")
    d.text((236, y + 22), title, font=font(36, True), fill="#f4f7ff")
    d.text((236, y + 74), desc, font=font(26), fill="#95a1bb")
    y += 146
d.text((72, 1316), "不能拿 L1 的分数，去和 L5 的分数直接比较。", font=font(31), fill="#c4ff7a")
footer(d, 5)
img.save(OUT / "05_ladder.png")

# 6. CTA
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "A-Lang · 开源", (98, 232, 255), "#05070d", 27)
d.text((72, 196), "评测的终点", font=font(88, True), fill="#f4f7ff")
d.text((72, 316), "不是榜单", font=font(112, True), fill="#f4f7ff")
d.text((72, 466), "是修改方案", font=font(112, True), fill="#62e8ff")
rr(d, (72, 660, W - 72, 930), 32, (8, 12, 22), (54, 72, 104), 2)
d.text((110, 696), "安装：GitHub Release v0.19.10 wheel", font=font(31, True), fill="#c4ff7a")
d.text((110, 764), "$ python -m alang observe --demo", font=font(31), fill="#d8e0f2")
d.text((110, 830), "$ python -m alang pipeline \\", font=font(31), fill="#d8e0f2")
d.text((110, 874), "    --agent mock --require-level L4", font=font(31), fill="#d8e0f2")
rr(d, (72, 1004, W - 72, 1182), 30, (16, 27, 50), (48, 75, 112), 2)
d.text((110, 1040), "官网：tian77-jq.github.io/A-Lang/", font=font(32, True), fill="#f4f7ff")
d.text((110, 1098), "GitHub：github.com/tian77-jq/A-Lang", font=font(32, True), fill="#f4f7ff")
d.text((72, 1260), "从打分器，到修改器。", font=font(42, True), fill="#95a1bb")
footer(d, 6)
img.save(OUT / "06_cta.png")

print("saved", len(list(OUT.glob("*.png"))), "cards to", OUT)