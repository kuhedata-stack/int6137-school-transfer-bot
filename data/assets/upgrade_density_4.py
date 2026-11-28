"""P19 / P8 加密：补可核验事实与数据口径。"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

PATH = "docs/ppt/INT6137_答辩PPT_26页.pptx"
NAVY = RGBColor(0x16, 0x2B, 0x40)
GREY = RGBColor(0x5E, 0x6E, 0x7E)
GREEN = RGBColor(0x1E, 0x7B, 0x4F)
RED = RGBColor(0xB3, 0x3A, 0x2E)
AMBER = RGBColor(0xA8, 0x6A, 0x0F)

prs = Presentation(PATH)


def tb(s, x, y, w, h, text, size=8, bold=False, color=NAVY, line=1.2):
    box = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    first = True
    for ln in str(text).split("\n"):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.line_spacing = line
        p.space_after = Pt(0)
        r = p.add_run(); r.text = ln
        r.font.size = Pt(size); r.font.bold = bold; r.font.color.rgb = color
    return box


def rect(s, x, y, w, h, color):
    from pptx.enum.shapes import MSO_SHAPE
    sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid(); sh.fill.fore_color.rgb = color
    sh.line.fill.background(); sh.shadow.inherit = False
    return sh


# ═════════ P19 结论：三卡下方补「当前实际数字」 ═════════
s = prs.slides[18]
rect(s, 0.65, 4.86, 12.03, 1.20, RGBColor(0xF1, 0xF5, 0xF9))
tb(s, 0.85, 4.98, 11.60, 0.26,
   "三句话各自的当前证据（数字均可在仓库 database 查询）", size=9, bold=True, color=NAVY)

data = [
    (0.85, "能提供", "1,169 所学校主数据 / 1,014 条招生公告 / 721 条公告深链", GREEN),
    (4.94, "不能保证", "608 条公告官网未标日期 / 官方明确「尚有学额」仅 6 条", RED),
    (9.03, "下一步", "年级级状态 P0 / 变更误报 2-21 P1 / 历史语料 P2", AMBER),
]
for x, tag, body, col in data:
    tb(s, x, 5.30, 3.45, 0.22, tag, size=8.6, bold=True, color=col)
    tb(s, x, 5.56, 3.45, 0.42, body, size=7.8, color=GREY, line=1.26)
print("P19 已补三句证据")

# ═════════ P8 补口径说明 ═════════
s = prs.slides[7]
rect(s, 0.65, 5.50, 12.03, 0.72, RGBColor(0xF1, 0xF5, 0xF9))
tb(s, 0.85, 5.60, 11.60, 0.22,
   "口径说明：以上 3,108 条公告中，214 + 196 + 604 = 1,014 条为招生公告；"
   "其余 2,094 条为不适用页面（首页、新闻列表等），不参与日期判断。",
   size=8.2, color=GREY, line=1.30)
tb(s, 0.85, 5.88, 11.60, 0.22,
   "604 条「公告无日期」全部标为「未载明」，系统不按抓取时间倒推发布日期。",
   size=8.2, color=RED, line=1.30)
print("P8 已补口径说明")

prs.save(PATH)
print("已保存")
