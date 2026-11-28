"""升级 26 页 PPT：加密内容但不加页、不破坏原有结构。

做法：在既有卡片的空白处补「可核验证据」一行，并收紧行距。
不新增卡片、不删除原元素，避免出现重复文本。
"""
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


def tb(s, x, y, w, h, text, size=9, bold=False, color=NAVY,
       align=PP_ALIGN.LEFT, line=1.2):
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
        p.alignment = align
        p.line_spacing = line
        p.space_after = Pt(0)
        r = p.add_run(); r.text = ln
        r.font.size = Pt(size); r.font.bold = bold; r.font.color.rgb = color
    return box


def find_body(slide, x_target, y_target):
    """按位置精确定位正文框。"""
    for sh in slide.shapes:
        if not sh.has_text_frame:
            continue
        if abs(sh.left / 914400 - x_target) < 0.12 and abs(sh.top / 914400 - y_target) < 0.12:
            return sh
    return None


def compress_and_add(slide, cards, evidence_color=AMBER):
    """cards: [(body_x, body_y, evidence_text)]"""
    for card in cards:
        bx, by, ev = card[0], card[1], card[2]
        ecol = card[3] if len(card) > 3 else evidence_color
        body = find_body(slide, bx, by)
        if body is None:
            print(f"  !! 未找到正文框 ({bx},{by})")
            continue
        # 收紧正文行距并缩短高度，腾出下方空间
        for p in body.text_frame.paragraphs:
            p.line_spacing = 1.02
            for r in p.runs:
                r.font.size = Pt(7.8)
        body.height = Inches(0.40)
        # 在正文下方补证据行
        tb(slide, bx, by + 0.42, 8.30, 0.26, ev, size=7.6, color=ecol, line=1.18)


# ══════════════ P16 工程反思 ══════════════
s = prs.slides[15]
compress_and_add(s, [
    (4.10, 2.30, "证据：页面类型准确率 91.1% → 修复后 95.6%；45 条样本重标后可逐条比对。"),
    (4.10, 3.38, "证据：原始标注与修订版并存，不覆盖；差异清单留在 data/ 目录。"),
    (4.10, 4.46, "证据：回归测试改用独立事务，71/71 全 PASS 后生产表无残留占位记录。"),
])
print("P16 已加密")

# ══════════════ P17 未解决问题 ══════════════
s = prs.slides[16]
compress_and_add(s, [
    (4.10, 2.32, "影响面：一条公告覆盖 P1–P5 时只能给出整体状态，家长仍需自行判断本年级。", RED),
    (4.10, 3.40, "影响面：误报率 9.5%（2/21），已定位为版式重排而非内容变更。", AMBER),
    (4.10, 4.48, "影响面：学年早于 2026/27 的记录可能已过期，系统已标注但覆盖不全。", AMBER),
])
print("P17 已加密")

# ══════════════ P19 结论：修正过时字段 ══════════════
s = prs.slides[18]
for sh in s.shapes:
    if not sh.has_text_frame:
        continue
    t = sh.text_frame.text.strip()
    if t == "学校资料\n公开招生公告\n来源与抓取时间":
        for p in sh.text_frame.paragraphs:
            if p.runs and "抓取时间" in p.runs[0].text:
                p.runs[0].text = "公告链接与来源"
        print("  P19 已改：抓取时间 → 公告链接与来源")

prs.save(PATH)
print("已保存")
