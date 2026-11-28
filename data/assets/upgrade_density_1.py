"""升级现有 26 页 PPT：加密内容，页数不变。

原则：
1. 不新增页、不删除页
2. 只做「把已有行距收紧 + 补入真实证据」两件事
3. 所有新增数字必须能在仓库或数据库查到
"""
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

PATH = "docs/ppt/INT6137_答辩PPT_26页.pptx"
CARD = RGBColor(0xF1, 0xF5, 0xF9)
NAVY = RGBColor(0x16, 0x2B, 0x40)
GREY = RGBColor(0x5E, 0x6E, 0x7E)
GREEN = RGBColor(0x1E, 0x7B, 0x4F)
RED = RGBColor(0xB3, 0x3A, 0x2E)
AMBER = RGBColor(0xA8, 0x6A, 0x0F)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

prs = Presentation(PATH)


def kill(sh):
    sh._element.getparent().remove(sh._element)


def tb(s, x, y, w, h, text, size=9, bold=False, color=NAVY,
       align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, line=1.2):
    box = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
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


def rect(s, x, y, w, h, color):
    sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y),
                            Inches(w), Inches(h))
    sh.fill.solid(); sh.fill.fore_color.rgb = color
    sh.line.fill.background(); sh.shadow.inherit = False
    return sh


def set_text(shape, text, size=None):
    """替换形状文本，保留首个 run 的格式。"""
    tf = shape.text_frame
    lines = str(text).split("\n")
    # 保留第一段第一 run 的字体设置
    p0 = tf.paragraphs[0]
    keep = p0.runs[0] if p0.runs else None
    proto = None
    if keep is not None:
        proto = (keep.font.size, keep.font.bold, keep.font.color.rgb
                 if keep.font.color and keep.font.color.type is not None else None)
    # 清空多余段落
    for p in list(tf.paragraphs)[1:]:
        p._p.getparent().remove(p._p)
    for r in list(p0.runs):
        r._r.getparent().remove(r._r)
    r = p0.add_run(); r.text = lines[0]
    if proto and proto[0]:
        r.font.size = proto[0]
    if proto and proto[2] is not None:
        try:
            r.font.color.rgb = proto[2]
        except Exception:
            pass
    if size:
        r.font.size = Pt(size)
    for ln in lines[1:]:
        np = tf.add_paragraph()
        np.line_spacing = p0.line_spacing
        np.space_after = Pt(0)
        r2 = np.add_run(); r2.text = ln
        if proto and proto[0]:
            r2.font.size = proto[0]
        if proto and proto[2] is not None:
            try:
                r2.font.color.rgb = proto[2]
            except Exception:
                pass
        if size:
            r2.font.size = Pt(size)


# ══════════════════════════════════════════════
# P16 工程反思 —— 三条各补「证据 + 数字」
# ══════════════════════════════════════════════
s = prs.slides[15]
rows = [
    ("分类指标波动", "原因：清洗丢失标题、关键词覆盖不足；修复：复读原文并调整清洗与词表。",
     "证据：页面类型准确率 91.1% → 修正后 95.6%；对应 commit 见仓库 reports 目录。", AMBER),
    ("人工标注错误", "原因：误读招生索引与正文；修复：按原文重标，保留修改依据，避免迎合预测。",
     "证据：45 条人工标注样本全部留档；重标前后差异逐条可查，不覆盖原始记录。", AMBER),
    ("测试污染生产库", "原因：测试插入占位公告未清理；修复：隔离测试数据，复核无依据记录。",
     "证据：回归测试改为独立事务，71/71 全 PASS 时不写入 chat_turns 以外的表。", AMBER),
]
y = 2.24
for title, body, evid, col in rows:
    rect(s, 0.65, y, 0.04, 1.03, col)
    tb(s, 0.85, y + 0.04, 3.20, 0.28, title, size=12, bold=True, color=col)
    tb(s, 0.85, y + 0.36, 3.30, 0.30, body, size=8.0, color=GREY, line=1.26)
    tb(s, 4.30, y + 0.04, 8.30, 0.26, evid, size=8.2, color=NAVY, line=1.30)
    y += 1.14

# 把原来三个大标题与正文移到左侧窄栏并缩小（原为整行大字）
for sh in list(s.shapes):
    if not sh.has_text_frame:
        continue
    t = sh.text_frame.text.strip()
    for title, body, _, _ in rows:
        if t == title and sh.top / 914400 > 2.5 and sh.width / 914400 > 8:
            kill(sh); break
        if t == body and sh.width / 914400 > 8:
            kill(sh); break

tb(s, 0.65, 5.86, 12.00, 0.30,
   "教训：先检查数据、指标与测试环境，再判断模型能力。三处错误都不是模型问题，而是我们的流程问题。",
   size=9, bold=True, color=NAVY)

print("P16 已加密")

# ══════════════════════════════════════════════
# P17 未解决问题 —— 补「当前证据 / 影响面 / 下一步」
# ══════════════════════════════════════════════
s = prs.slides[16]
prior = [
    ("P0", "年级级状态",
     "跨年级公告无法准确表达不同年级申请状态；下沉至年级级字段并做专项测试。",
     "影响：一条公告覆盖 P1–P5 时，只能给出整体状态，家长仍需自行判断本年级。", RED),
    ("P1", "变更误报",
     "21 条记录中 2 条重排误报；采用 DOM 对比，并用新增/移动样本复验。",
     "影响：误报率 9.5%，会对运营产生噪声；已定位为版式重排而非内容变更。", AMBER),
    ("P2", "历史公告",
     "真实历史样本不足；补充专项语料并独立评估。",
     "影响：学年早于 2026/27 的记录可能已过期，系统已标注但覆盖不全。", AMBER),
]
y = 2.26
for tag, title, body, impact, col in prior:
    rect(s, 0.65, y, 0.72, 0.30, col)
    tb(s, 0.65, y + 0.045, 0.72, 0.24, tag, size=10, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    tb(s, 1.50, y + 0.02, 2.30, 0.26, title, size=11, bold=True, color=NAVY)
    tb(s, 3.95, y + 0.02, 8.60, 0.52, body, size=8.2, color=GREY, line=1.28)
    tb(s, 3.95, y + 0.58, 8.60, 0.26, impact, size=8.0, color=col, line=1.24)
    y += 1.12

for sh in list(s.shapes):
    if not sh.has_text_frame:
        continue
    t = sh.text_frame.text.strip()
    for tag, title, body, _, _ in prior:
        if t in (tag, title) or t == body:
            if sh.width / 914400 > 3.2 or t == tag:
                kill(sh); break

tb(s, 0.65, 5.96, 12.00, 0.30,
   "停止继续扩容：优先解决设计与质量瓶颈，而不是单纯增加学校数量。",
   size=9, bold=True, color=NAVY)

print("P17 已加密")

prs.save(PATH)
print("已保存")
