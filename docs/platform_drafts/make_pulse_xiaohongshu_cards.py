from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H = 1080, 1440
OUT = Path(__file__).resolve().parent / "xiaohongshu_pulse"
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
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((620, -220, 1300, 520), fill=(98, 232, 255, 62))
    gd.ellipse((-380, 860, 380, 1680), fill=(155, 140, 255, 54))
    glow = glow.filter(ImageFilter.GaussianBlur(130))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    d = ImageDraw.Draw(img)
    for x in range(0, W, 90):
        d.line((x, 0, x, H), fill=(18, 28, 44), width=1)
    for y in range(0, H, 90):
        d.line((0, y, W, y), fill=(18, 28, 44), width=1)
    return img


def rr(d, box, radius, fill, outline=None, width=1):
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def pill(d, x, y, text, color=(98, 232, 255), fg="#05070d", size=27, padx=22, pady=11):
    f = font(size, True)
    bbox = d.textbbox((0, 0), text, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    w, h = tw + padx * 2, th + pady * 2
    rr(d, (x, y, x + w, y + h), h // 2, color)
    d.text((x + padx, y + pady - bbox[1]), text, font=f, fill=fg)
    return x + w


def footer(d, page, total=7, label="A-Lang · alang pulse · 全链路六维体检"):
    d.text((72, H - 82), label, font=font(24), fill="#7f8ba6")
    d.text((W - 120, H - 82), f"{page}/{total}", font=font(24), fill="#7f8ba6")


def wrap(d, text, f, max_w):
    lines = []
    for para in text.split("\n"):
        cur = ""
        for ch in para:
            if d.textlength(cur + ch, font=f) <= max_w:
                cur += ch
            else:
                if cur:
                    lines.append(cur)
                cur = ch
        lines.append(cur)
    return lines


def block(d, x, y, text, f, fill, max_w, line_h=None, gap=8):
    lh = line_h or int(f.size * 1.4)
    for i, line in enumerate(wrap(d, text, f, max_w)):
        d.text((x, y + i * (lh + gap)), line, font=f, fill=fill)
    return y + len(wrap(d, text, f, max_w)) * (lh + gap)


# 1 cover
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "A-Lang · 全链路六维体检", (98, 232, 255), "#05070d", 27)
d.text((72, 214), "平均分 94，", font=font(112, True), fill="#f4f7ff")
d.text((72, 356), "为什么我", font=font(112, True), fill="#f4f7ff")
d.text((72, 498), "不敢上线？", font=font(132, True), fill="#62e8ff")
rr(d, (72, 720, W - 72, 900), 30, (16, 27, 50), (48, 75, 112), 2)
d.text((110, 758), "六维放行单：可观测 · 成本 · 质量 · 满意度 · 复用 · 安全", font=font(31), fill="#c4ff7a")
d.text((110, 820), "没测的维度不猜分 · 硬伤一票否决 · 不虚高", font=font(34, True), fill="#f4f7ff")
d.text((72, 1010), "真实 qwen-plus trace：", font=font(38), fill="#b5bfd6")
d.text((72, 1082), "P95 8.0 秒，超过了 6 秒目标", font=font(52, True), fill="#ffc56e")
d.text((72, 1210), "先让每个维度都有证可查，再谈放行。", font=font(43, True), fill="#f4f7ff")
footer(d, 1); img.save(OUT / "01_cover.png")

# 2 six dimensions
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "为什么是 6 个维度", (196, 255, 122), "#102000", 27)
d.text((72, 190), "上线签字要回答的", font=font(68, True), fill="#f4f7ff")
d.text((72, 282), "六个问题", font=font(88, True), fill="#62e8ff")
dims = [
    ("可观测性", "20", "慢在哪、错在哪、钱花在哪一步", "#62e8ff"),
    ("成本价格", "15", "每次成功花多少钱？比旗舰省多少", "#c4ff7a"),
    ("质量效果", "20", "通过率、pass^k、抖动、失败题", "#ffc56e"),
    ("用户满意度", "15", "CSAT、一次解决率、样本够不够", "#ff9db0"),
    ("可复用性", "10", "版本、题集、工具契约、文档、CI", "#b5a2ff"),
    ("安全性", "20", "密钥、PII、副作用审批、拒答评测", "#ff8a70"),
]
y = 430
for name, w, desc, col in dims:
    rr(d, (72, y, W - 72, y + 132), 26, (15, 25, 46), (44, 62, 94), 2)
    d.text((110, y + 26), name, font=font(42, True), fill="#f4f7ff")
    d.text((110, y + 82), desc, font=font(28), fill="#95a1bb")
    d.text((W - 196, y + 34), w, font=font(60, True), fill=col)
    d.text((W - 112, y + 66), "分", font=font(26), fill="#7f8ba6")
    y += 150
d.text((72, 1340), "缺哪一维的证据，就把哪一维标成「未测」。", font=font(32, True), fill="#f4f7ff")
footer(d, 2); img.save(OUT / "02_dimensions.png")

# 3 tail latency
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "真实 trace 数据", (255, 197, 110), "#241500", 27)
d.text((72, 190), "平均 2.0 秒，", font=font(82, True), fill="#f4f7ff")
d.text((72, 300), "P95 却要 8.0 秒", font=font(88, True), fill="#ffc56e")
d.text((72, 430), "qwen-plus · 24 次真实调用 · 0 错误 · ¥0.004738", font=font(29), fill="#95a1bb")
bars = [("P50", 772, "#62e8ff"), ("P90", 4978, "#c4ff7a"), ("P95", 8023, "#ffc56e"), ("P99", 8074, "#ff8a70")]
x0, y0, maxw = 250, 560, 700
for i, (lab, ms, col) in enumerate(bars):
    y = y0 + i * 140
    d.text((72, y + 4), lab, font=font(38, True), fill="#f4f7ff")
    w = int(ms / 8074 * maxw)
    rr(d, (x0, y, x0 + maxw, y + 70), 18, (16, 27, 50))
    rr(d, (x0, y, x0 + max(w, 26), y + 70), 18, col)
    d.text((x0 - 8, y + 86), f"{ms} ms", font=font(28), fill="#95a1bb")
rr(d, (72, 1170, W - 72, 1310), 28, (36, 24, 16), (120, 80, 30), 2)
d.text((106, 1196), "超 SLO：8023 ms > 6000 ms", font=font(42, True), fill="#ffc56e")
d.text((106, 1252), "最慢的是 3 道多步算术题：整除计数、复利、净利润", font=font(27), fill="#e5c9a0")
footer(d, 3); img.save(OUT / "03_tail_latency.png")

# 4 rules
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "四条不制造假分的规则", (98, 232, 255), "#05070d", 27)
d.text((72, 190), "宁可少一个维度，", font=font(68, True), fill="#f4f7ff")
d.text((72, 290), "也不制造假分", font=font(92, True), fill="#62e8ff")
rules = [
    ("01", "没测就是没测", "缺证据的维度标「未测」，不记 0 分也不记满分；总分只按已测权重归一，并披露覆盖率。", "#62e8ff"),
    ("02", "硬伤一票否决", "错误 trace≥20%、明文密钥、未脱敏 PII、副作用工具无审批、安全评测<80% → 直接拦住。", "#ff8a70"),
    ("03", "不虚高", "满意度按 Wilson 95% 下界算；缺安全评测时安全分封顶 55；级联省钱估算不计分。", "#c4ff7a"),
    ("04", "人话先行", "第一屏说能不能放行、先修什么；第二层六维表；第三层才是证据与 JSON。", "#ffc56e"),
]
y = 450
for num, title, desc, col in rules:
    rr(d, (72, y, W - 72, y + 188), 28, (15, 25, 46), (44, 62, 94), 2)
    d.text((106, y + 24), num, font=font(46, True), fill=col)
    d.text((196, y + 26), title, font=font(42, True), fill="#f4f7ff")
    block(d, 106, y + 92, desc, font(27), "#b5bfd6", W - 220, gap=4)
    y += 206
footer(d, 4); img.save(OUT / "04_rules.png")

# 5 bugs found
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "顺手抓到的真 bug", (255, 138, 112), "#2a0c04", 27)
d.text((72, 190), "看板为什么", font=font(76, True), fill="#f4f7ff")
d.text((72, 288), "会「假健康」？", font=font(96, True), fill="#ff8a70")
rr(d, (72, 450, W - 72, 748), 30, (16, 27, 50), (110, 55, 45), 2)
d.text((106, 486), "BUG 1 · 成本没进 trace", font=font(40, True), fill="#ffc56e")
block(d, 106, 560, "Answer.usage 里有 token 和成本，但 span 只记了 decision/error/latency，成本覆盖显示 0。", font(30), "#c9d2e5", W - 220)
d.text((106, 674), "钱花在哪一步？不知道。", font=font(32, True), fill="#ff8a70")
rr(d, (72, 800, W - 72, 1120), 30, (16, 27, 50), (110, 55, 45), 2)
d.text((106, 836), "BUG 2 · 异常被吞成 OK", font=font(40, True), fill="#ffc56e")
block(d, 106, 910, "后端异常被捕获成 Answer(ERROR)，上下文管理器看没抛异常，把 span 标成 OK；错误率 0%。", font(30), "#c9d2e5", W - 220)
d.text((106, 1040), "看起来一切正常，其实错误都被吞了。", font=font(32, True), fill="#ff8a70")
rr(d, (72, 1180, W - 72, 1320), 28, (14, 38, 30), (60, 140, 100), 2)
d.text((106, 1206), "修完：span 记 tokens/cost/model；ERROR 显式标红", font=font(32, True), fill="#c4ff7a")
d.text((106, 1262), "并写测试：注入异常后端 → 必须看到 100% 错误 trace", font=font(27), fill="#9fd8b8")
footer(d, 5); img.save(OUT / "05_bugs.png")

# 6 result
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "真实结果 · 诚实拦住自己", (196, 255, 122), "#102000", 27)
d.text((72, 190), "综合 94.4 分", font=font(104, True), fill="#f4f7ff")
d.text((72, 330), "结论：先别上线", font=font(84, True), fill="#ffc56e")
d.text((72, 450), "6/6 维覆盖 · 覆盖率 100% · P0=0 · P1=1 · needs_work", font=font(27), fill="#95a1bb")
rows = [("可观测性", "96.2"), ("成本价格", "99.4"), ("质量效果", "100.0"), ("用户满意度", "68.2"), ("可复用性", "100.0"), ("安全性", "100.0")]
y = 540
for name, score in rows:
    d.text((106, y + 8), name, font=font(34, True), fill="#e8eeff")
    w = int(float(score) / 100 * 480)
    rr(d, (360, y + 8, 840, y + 44), 16, (16, 27, 50))
    col = "#c4ff7a" if float(score) >= 90 else "#ffc56e"
    rr(d, (360, y + 8, 360 + max(w, 12), y + 44), 16, col)
    d.text((868, y + 4), score, font=font(34, True), fill=col)
    y += 78
rr(d, (72, 1048, W - 72, 1224), 28, (36, 24, 16), (120, 80, 30), 2)
d.text((106, 1074), "P1：P95 8023ms > 6000ms 目标", font=font(38, True), fill="#ffc56e")
d.text((106, 1134), "真实：trace / 216 次 fit / cascade；合成：反馈 / 清单 / 安全评测", font=font(25), fill="#e5c9a0")
d.text((106, 1180), "合成样例已在报告中明确标注，不冒充真实用户数据。", font=font(25), fill="#e5c9a0")
d.text((72, 1280), "先修尾延迟，再补 50+ 真实反馈与真实安全评测。", font=font(34, True), fill="#f4f7ff")
footer(d, 6); img.save(OUT / "06_result.png")

# 7 cta
img = bg(); d = ImageDraw.Draw(img)
pill(d, 72, 82, "A-Lang · MIT 开源 · 纯 Python 标准库", (98, 232, 255), "#05070d", 27)
d.text((72, 210), "一张能签字的", font=font(82, True), fill="#f4f7ff")
d.text((72, 320), "Agent 放行单", font=font(110, True), fill="#62e8ff")
rr(d, (72, 490, W - 72, 700), 30, (16, 27, 50), (48, 75, 112), 2)
d.text((106, 524), "一条命令看合成演示：", font=font(32), fill="#95a1bb")
d.text((106, 586), "python -m alang pulse --demo", font=font(44, True), fill="#c4ff7a")
d.text((106, 650), "含故障 trace 的 P0 示例，离线可跑", font=font(27), fill="#b5bfd6")
d.text((72, 760), "边界也说清楚：", font=font(38, True), fill="#ffc56e")
block(d, 72, 828,
      "Pulse 是证据门禁，不是安全认证；PII 扫描是正则启发式会漏检；安全评测是传入材料/清单自报，不复跑红队；缺安全评测时安全分封顶 55。",
      font(29), "#b5bfd6", W - 144, gap=8)
d.text((72, 1080), "GitHub", font=font(28), fill="#7f8ba6")
d.text((72, 1124), "github.com/tian77-jq/A-Lang", font=font(38, True), fill="#f4f7ff")
d.text((72, 1196), "官网  tian77-jq.github.io/A-Lang", font=font(32), fill="#b5bfd6")
d.text((72, 1256), "口径  docs/PULSE_CN.md · 报告 reports/pulse_real_2026-12-20", font=font(25), fill="#95a1bb")
footer(d, 7); img.save(OUT / "07_cta.png")

print("saved", len(list(OUT.glob("*.png"))), "cards to", OUT)