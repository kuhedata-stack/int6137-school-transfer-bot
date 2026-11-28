"""把实验截图插入 PPT，作为可核验证据。页数保持 26 页。"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

PATH = "docs/ppt/INT6137_答辩PPT_26页.pptx"
A = "data/assets"
NAVY = RGBColor(0x16, 0x2B, 0x40)
GREY = RGBColor(0x5E, 0x6E, 0x7E)
GREEN = RGBColor(0x1E, 0x7B, 0x4F)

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
        p.alignment = PP_ALIGN.LEFT
        p.line_spacing = line
        p.space_after = Pt(0)
        r = p.add_run(); r.text = ln
        r.font.size = Pt(size); r.font.bold = bold; r.font.color.rgb = color
    return box


def place(s, img, x, y, w_in, h_max):
    pic = s.shapes.add_picture(f"{A}/{img}", Inches(x), Inches(y), width=Inches(w_in))
    hh = pic.height / 914400
    if hh > h_max:
        pic.width = int(pic.width * h_max / hh)
        pic.height = Inches(h_max)
        hh = h_max
        pic.left = Inches(x + (w_in - pic.width / 914400) / 2)
    return pic, hh


# ══════ P11：左栏下方放测试实录截图 ══════
s = prs.slides[10]
# 左栏正文缩短
for sh in s.shapes:
    if sh.has_text_frame and abs(sh.left / 914400 - 0.85) < 0.15 and abs(sh.top / 914400 - 3.00) < 0.15:
        sh.height = Inches(2.02)
        for p in sh.text_frame.paragraphs:
            p.line_spacing = 1.22
            for r in p.runs:
                r.font.size = Pt(9.0)

pic, hh = place(s, "test_run.png", 0.85, 5.06, 5.46, 0.92)
tb(s, 0.85, 5.06 + hh + 0.03, 5.46, 0.18,
   "实测输出：71/71 PASS，0 执行错误（app/tests/suite.py）",
   size=7.0, color=GREEN)
print(f"P11 已插入 test_run.png 高 {hh:.2f}in")

# ══════ P10：右侧空白放字段五态实录 ══════
s = prs.slides[9]
# 四条证据行下移到 5.62 之后，腾出中部
for sh in list(s.shapes):
    if sh.has_text_frame and sh.top / 914400 > 2.45 and sh.width / 914400 > 8.0:
        sh.top = sh.top + Inches(0.0)  # 保持

# 在右侧中部（4.16 之后）插入：需要先压缩 3.22/4.16/5.10 三行
# 简化：把截图放在底部空白处，x 从 4.10 起
pic2, hh2 = place(s, "sql_fields.png", 4.10, 5.66, 8.32, 0.90)
tb(s, 4.10, 5.66 + hh2 + 0.02, 8.32, 0.18,
   "实测输出：VALID 15,653 / 21,756；非 VALID 一律不对外输出",
   size=6.8, color=GREEN)
print(f"P10 已插入 sql_fields.png 高 {hh2:.2f}in")

prs.save(PATH)
print("已保存")
