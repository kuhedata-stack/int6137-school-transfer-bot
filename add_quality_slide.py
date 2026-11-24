"""在第 14 页后插入「质量改进实录」页，保持与原有版式一致。"""
import copy
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

SRC = "INT6137_Final_Presentation.pptx"
OUT = "INT6137_Final_Presentation.pptx"

RED   = RGBColor(0xC0, 0x39, 0x2B)
CARD  = RGBColor(0xF2, 0xF4, 0xF7)
GREEN = RGBColor(0x1E, 0x7B, 0x4F)
NAVY  = RGBColor(0x14, 0x2A, 0x4A)
GREY  = RGBColor(0x5A, 0x64, 0x70)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT = RGBColor(0xE8, 0xEE, 0xF3)

prs = Presentation(SRC)
src_layout = prs.slides[13].slide_layout
slide = prs.slides.add_slide(src_layout)

# 清空占位符
for sh in list(slide.shapes):
    sh._element.getparent().remove(sh._element)

def text(x, y, w, h, s, size=12, bold=False, color=NAVY, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.TOP, line=1.18, space_after=0):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = align
    p.line_spacing = line
    p.space_after = Pt(space_after)
    r = p.add_run(); r.text = s
    r.font.size = Pt(size); r.font.bold = bold; r.font.color.rgb = color
    return tb

def rect(x, y, w, h, color):
    s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    s.fill.solid(); s.fill.fore_color.rgb = color
    s.line.fill.background(); s.shadow.inherit = False
    return s

# ── 页眉（与原版一致）
rect(0, 0, 13.33, 0.12, RED)
text(0.70, 0.45, 9.60, 0.40,
     "七轮评审把「看起来能用」逼成「每一条缺陷都有根因」，最后剩下一个平台限制",
     size=14, color=GREY)
text(0.70, 0.78, 11.90, 0.60,
     "QUALITY  ·  质量改进实录：从 27 次占位符到 0 处坏链",
     size=28, bold=True, color=NAVY)
text(9.90, 0.50, 3.10, 0.34, "评分项③ 测试评估与现场Demo（12分）",
     size=11, color=RED, align=PP_ALIGN.RIGHT)

# ── 左栏：四个指标
top = 1.62
text(0.70, top, 4.05, 0.30, "修复前后（同一批 5 条问句，逐字核验）",
     size=12, bold=True, color=NAVY)

metrics = [
    ("27 → 1", "[phone] 占位符", "仅存 1 例在网址路径内\n属平台把 2027-2028 当电话脱敏"),
    ("19 → 0", "URL 内部空格", "源文件 751 条链接零空格\n空格来自检索层格式化"),
    ("0/5 → 5/5", "快照声明", "每条以「非即時」开头\n不再把历史数据当现状"),
    ("90 → 746", "知识库覆盖校数", "公告深链 2% → 97%\n每条可点开核对原文"),
]
y = top + 0.38
for big, label, note in metrics:
    rect(0.70, y, 4.10, 1.02, CARD)
    rect(0.70, y, 0.09, 1.02, GREEN)
    text(0.90, y + 0.10, 1.55, 0.34, big, size=17, bold=True, color=GREEN)
    text(2.48, y + 0.11, 2.20, 0.26, label, size=11, bold=True, color=NAVY)
    text(0.90, y + 0.48, 3.75, 0.48, note, size=8.8, color=GREY, line=1.25)
    y += 1.12

# ── 右栏：根因表
text(5.30, top, 7.30, 0.30, "每条缺陷都追到了根因，而不是「再调一调提示词」",
     size=12, bold=True, color=NAVY)

rows = [
    ("学段过滤全线失效", "提示词把 PRIMARY 写成 PRIMACY", "修正拼写，小学不再混入中学记录"),
    ("答错学校、链到他校", "全港 5 所「喇沙」校名极似，向量检索分不清", "每条记录加英文名唯一标识，强制交叉核对"),
    ("占位符 27 次", "一次要求输出 11 个字段，模型退化为槽位填充", "精简为 3–5 行核心字段，其余有空才写"),
    ("链接指向首页", "脚本误用 website_norm 而非 source_url", "改用公告页地址，深链比例升至 97%"),
    ("AI 评审 4 条全 PASS", "评审与答题同模型，准则未含来源要求", "换 vision 模型，人工复核 2 例 FAIL"),
]
hy = top + 0.38
rect(5.30, hy, 7.30, 0.29, NAVY)
text(5.42, hy + 0.055, 1.75, 0.22, "现象", size=9, bold=True, color=WHITE)
text(7.28, hy + 0.055, 2.75, 0.22, "根因", size=9, bold=True, color=WHITE)
text(10.10, hy + 0.055, 2.45, 0.22, "修复动作", size=9, bold=True, color=WHITE)
ry = hy + 0.31
for i, (a, b, c) in enumerate(rows):
    hh = 0.72
    if i % 2 == 0:
        rect(5.30, ry, 7.30, hh, CARD)
    text(5.42, ry + 0.09, 1.80, 0.56, a, size=9.3, bold=True, color=RED, line=1.2)
    text(7.28, ry + 0.09, 2.72, 0.56, b, size=9.0, color=NAVY, line=1.22)
    text(10.10, ry + 0.09, 2.42, 0.56, c, size=9.0, color=GREEN, line=1.22)
    ry += hh + 0.035

# ── 底部方法论
by = 6.42
rect(0.70, by, 11.90, 0.62, LIGHT)
rect(0.70, by, 0.09, 0.62, RED)
text(0.92, by + 0.075, 11.50, 0.50,
     "三条方法性结论：① 75.6% 的通过率背后藏着一处「链接跳到他校」，只看汇总分数发现不了，必须逐句比对原文；"
     "② 同批数据 AI 判 4 条 PASS、人工判 2 条 FAIL —— AI 评审不能替代人工核验；"
     "③ 分数从 75.6% 落到 7% 是准则变严，不是机器人变差，同口径基线是 5.1% → 25.0%。",
     size=9.6, color=NAVY, line=1.36)

# ── 页码
text(12.30, 6.85, 0.80, 0.40, "15", size=11, color=GREY, align=PP_ALIGN.RIGHT)

# ── 移到第 15 位（索引 14）
xml_slides = prs.slides._sldIdLst
slides = list(xml_slides)
xml_slides.remove(slides[-1])
xml_slides.insert(14, slides[-1])

# ── 后续页码 +1
for idx in range(15, len(prs.slides)):
    for sh in prs.slides[idx].shapes:
        if sh.has_text_frame:
            t = sh.text_frame.text.strip()
            if t.isdigit() and len(t) <= 2 and sh.top.inches > 6.5:
                for p in sh.text_frame.paragraphs:
                    for r in p.runs:
                        if r.text.strip().isdigit():
                            r.text = str(int(t) + 1)

prs.save(OUT)
print("已插入并保存")

# ── 验证
chk = Presentation(OUT)
print("总页数:", len(chk.slides))
for i, s in enumerate(chk.slides, 1):
    if 13 <= i <= 17:
        heads = [sh.text_frame.text.strip().split("\n")[0][:44]
                 for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
        print(f"  {i:2d}.", " | ".join(heads[:2])[:88])
