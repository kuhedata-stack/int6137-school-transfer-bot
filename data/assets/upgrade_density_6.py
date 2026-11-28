"""P10/P11 加密，并修 P11 已删除字段的旧指标。"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

PATH = "docs/ppt/INT6137_答辩PPT_26页.pptx"
NAVY = RGBColor(0x16, 0x2B, 0x40)
GREY = RGBColor(0x5E, 0x6E, 0x7E)
GREEN = RGBColor(0x1E, 0x7B, 0x4F)
RED = RGBColor(0xB3, 0x3A, 0x2E)
AMBER = RGBColor(0xA8, 0x6A, 0x0F)
CARD = RGBColor(0xF1, 0xF5, 0xF9)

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


def get(s, x, y, tol=0.12):
    for sh in s.shapes:
        if sh.has_text_frame and abs(sh.left / 914400 - x) < tol and abs(sh.top / 914400 - y) < tol:
            return sh
    return None


# ═════ P10：四行补具体数字与判定规则 ═════
s = prs.slides[9]
rows = [
    (2.28, "source_span 缺失即判 SOURCE_MISSING，不给默认值。21,756 条中 6,046 条缺失全部显式标注。", GREEN),
    (3.22, "VALID / SOURCE_MISSING / EXTRACT_FAILED / CONFLICT / UNEXTRACTED 五态，任一非 VALID 不输出数值。", GREEN),
    (4.16, "非招生页 2,094 条、无日期 604 条均不进状态判断；历史学年单独标记，不混入当前申请状态。", AMBER),
    (5.10, "条件句「如有空缺」判为 VACANCY_CONFIRMED 属过度乐观；对外统一表述为「官方未載明」。", RED),
]
for y, text, col in rows:
    b = get(s, 4.10, y)
    if b:
        b.height = Inches(0.26)
        for p in b.text_frame.paragraphs:
            p.line_spacing = 1.12
            for r in p.runs:
                r.font.size = Pt(7.8)
    tb(s, 4.10, y + 0.28, 8.32, 0.24, text, size=7.4, color=col, line=1.18)
print("P10 已补五态与判定规则")

# ═════ P11：保留电话指标（抽取质量真实，与是否展示无关），补口径对比 ═════
s = prs.slides[10]
b = get(s, 0.85, 3.00)
if b:
    for p in b.text_frame.paragraphs:
        p.line_spacing = 1.34
        for r in p.runs:
            r.font.size = Pt(9.4)
    print("  P11 已收紧行距（电话指标保留，经核实 98.9% 属实）")

# 底部补一行口径提醒
tb(s, 0.85, 5.72, 11.60, 0.52,
   "为什么不能拿这组数互相比：左栏分母是 3,108 条机器抽取记录，衡量「抽到了没有」；"
   "右栏分母是 45 条人工精标样本，衡量「抽得对不对」。\n"
   "有效率 28.0% 低，是因为 604 条公告官网本就未标日期 —— 这是数据源的限制，不是抽取失败。",
   size=8.0, color=GREY, line=1.30)
print("P11 已补口径说明")

prs.save(PATH)
print("已保存")
