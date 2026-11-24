"""在 INT6137 PPT(1).pptx 第 12 页后插入「实验修改过程」页。"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

SRC = "INT6137 PPT(1).pptx"
OUT = "INT6137 PPT(1).pptx"

CARD  = RGBColor(0xF1, 0xF5, 0xF9)
NAVY  = RGBColor(0x16, 0x2B, 0x40)
GREY  = RGBColor(0x5E, 0x6E, 0x7E)
GREEN = RGBColor(0x1E, 0x7B, 0x4F)
RED   = RGBColor(0xB3, 0x3A, 0x2E)
AMBER = RGBColor(0xA8, 0x6A, 0x0F)

prs = Presentation(SRC)
slide = prs.slides.add_slide(prs.slides[10].slide_layout)
for sh in list(slide.shapes):
    sh._element.getparent().remove(sh._element)

def tb(x, y, w, h, s, size=10, bold=False, color=NAVY, align=PP_ALIGN.LEFT,
       anchor=MSO_ANCHOR.TOP, line=1.2):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = align
    p.line_spacing = line
    r = p.add_run(); r.text = s
    r.font.size = Pt(size); r.font.bold = bold; r.font.color.rgb = color
    return box

def rect(x, y, w, h, color):
    s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    s.fill.solid(); s.fill.fore_color.rgb = color
    s.line.fill.background(); s.shadow.inherit = False
    return s

# ── 页眉
tb(0.65, 0.31, 11.90, 0.32, "03 / 测试与评估  黄傲阳", size=9, color=GREY)
tb(0.65, 0.72, 12.00, 0.62, "实验修改过程：七次迭代，每次都因真实数据被打回", size=24, bold=True, color=NAVY)
tb(0.65, 1.40, 12.00, 0.46,
   "每一行都是一次单变量改动 + 一次复测；被标红的是「以为修好了、其实没有」的轮次",
   size=11, color=GREY)

# ── 表头
hdr_y = 1.94
rect(0.65, hdr_y, 12.02, 0.30, NAVY)
tb(0.78, hdr_y + 0.055, 0.62, 0.22, "轮次", size=9, bold=True, color=RGBColor(0xFF,0xFF,0xFF))
tb(1.50, hdr_y + 0.055, 3.32, 0.22, "改动的变量", size=9, bold=True, color=RGBColor(0xFF,0xFF,0xFF))
tb(4.95, hdr_y + 0.055, 3.28, 0.22, "复测结果", size=9, bold=True, color=RGBColor(0xFF,0xFF,0xFF))
tb(8.36, hdr_y + 0.055, 4.22, 0.22, "结论与下一步", size=9, bold=True, color=RGBColor(0xFF,0xFF,0xFF))

rows = [
    ("R1", "source_url 替代 website_norm",
     "88/90 条从首页改为公告深链",
     "深链可用，但公告日期普遍缺失", GREEN),
    ("R2", "知识库 90 → 746 所",
     "721 条深链（97%）", "覆盖面解决，质量仍未知", GREEN),
    ("R3", "换 vision 评审 + 禁同模型自判",
     "AI 4 PASS，人工 2 FAIL", "AI 评审不可信，须人工复核", RED),
    ("R4", "修正 PRIMACY 拼写错误",
     "学段过滤恢复，小学不再混入中学", "一处拼写让整条规则静默失效", AMBER),
    ("R5", "输出字段 11 → 3–5 行",
     "[phone] 27 次 → 1 次", "字段过多致模型退化为槽位填充", GREEN),
    ("R6", "按英文名消歧同名学校",
     "喇沙链接不再指向他校", "向量检索分不清 5 所「喇沙」", GREEN),
    ("R7", "禁止拒答 + 链接不可截断",
     "D1-04、D3-02 由 0/3 转为可直接列出", "本轮修复，尚未重跑对照", AMBER),
]

y = hdr_y + 0.34
for i, (tag, var, res, concl, col) in enumerate(rows):
    h = 0.545
    if i % 2 == 0:
        rect(0.65, y, 12.02, h, CARD)
    rect(0.65, y, 0.035, h, col)
    tb(0.78, y + 0.055, 0.62, 0.24, tag, size=10, bold=True, color=col)
    tb(1.50, y + 0.05, 3.34, 0.44, var, size=8.8, color=NAVY, line=1.22)
    tb(4.95, y + 0.05, 3.30, 0.44, res, size=8.8, color=NAVY, line=1.22)
    tb(8.36, y + 0.05, 4.20, 0.44, concl, size=8.6, color=GREY, line=1.22)
    y += h + 0.03

# ── 底部要点
by = 6.34
tb(0.65, by, 5.85, 0.26, "被数据打回的三轮（R3 / R4 / R5）", size=10, bold=True, color=RED)
tb(0.65, by + 0.30, 5.80, 0.62,
   "R3：AI 判 4 条 PASS，人工判 2 条 FAIL —— 同模型评审会自我确认。\n"
   "R4：PRIMACY 一处拼写，让学段过滤整条规则静默失效，日志上完全看不出来。\n"
   "R5：要求 11 个字段，模型转为槽位填充，用真实电话去顶替缺失项，反被平台脱敏成 [phone]。",
   size=8.4, color=GREY, line=1.34)

tb(6.72, by, 5.95, 0.26, "可复用的方法", size=10, bold=True, color=GREEN)
tb(6.72, by + 0.30, 5.90, 0.62,
   "① 单变量改动 + 立即复测，不同时改两处，否则无法归因；\n"
   "② 汇总分数会藏住缺陷，必须逐条读回答原文（D1-04 就是这样发现的）；\n"
   "③ 拒绝「AI 说 PASS」当结论，人工抽检必须保留。",
   size=8.4, color=GREY, line=1.34)

# ── 页码
tb(12.05, 7.10, 0.62, 0.28, "13", size=10, color=GREY, align=PP_ALIGN.RIGHT)

# ── 移到第 13 位
lst = prs.slides._sldIdLst
items = list(lst)
lst.remove(items[-1])
lst.insert(12, items[-1])

for idx in range(13, len(prs.slides)):
    for sh in prs.slides[idx].shapes:
        if sh.has_text_frame:
            t = sh.text_frame.text.strip()
            if t.isdigit() and len(t) <= 2 and sh.top / 914400 > 6.8:
                for p in sh.text_frame.paragraphs:
                    for r in p.runs:
                        if r.text.strip().isdigit():
                            r.text = str(int(t) + 1)

prs.save(OUT)
print("已插入")

chk = Presentation(OUT)
print("总页数:", len(chk.slides))
for i, s in enumerate(chk.slides, 1):
    if 10 <= i <= 15:
        hs = [sh.text_frame.text.strip().split("\n")[0][:46]
              for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
        print(f"  {i:2d}.", " | ".join(hs[:2])[:88])
