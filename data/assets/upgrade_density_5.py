"""P3/P6/P7 加密并修过时表述。"""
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


def rect(s, x, y, w, h, color):
    sh = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid(); sh.fill.fore_color.rgb = color
    sh.line.fill.background(); sh.shadow.inherit = False
    return sh


def get(s, x, y, tol=0.12):
    for sh in s.shapes:
        if sh.has_text_frame and abs(sh.left / 914400 - x) < tol and abs(sh.top / 914400 - y) < tol:
            return sh
    return None


# ═════ P3：修过时表述 + 补漏斗转化率 ═════
s = prs.slides[2]
b = get(s, 4.10, 3.87)
if b:
    for p in b.text_frame.paragraphs:
        for r in p.runs:
            if "抓取时间" in r.text:
                r.text = r.text.replace("来源与抓取时间", "公告链接与日期")
    print("  P3 已改：抓取时间 → 公告链接与日期")

rect(s, 0.65, 5.92, 12.03, 0.42, CARD)
tb(s, 0.85, 6.00, 11.60, 0.24,
   "漏斗：1,169 建档 → 1,163 完成审查（99.5%）→ 802 可抓取（69.0%）→ 746 找到招生页（64.1%）；"
   "125 所因 robots/反爬/授权被门禁拦下，不绕过挑战。",
   size=8.0, color=GREY, line=1.24)
print("P3 已补漏斗转化率")

# ═════ P6：补拒绝原因与限速实据 ═════
s = prs.slides[5]
ln = get(s, 0.85, 4.68)
if ln:
    ln.height = Inches(0.44)
    for p in ln.text_frame.paragraphs:
        p.line_spacing = 1.06
        for r in p.runs:
            r.font.size = Pt(8.0)
tb(s, 0.85, 5.14, 5.46, 0.42,
   "59 + 30 + 20 + 16 = 125，占已审查总数 10.7%；\n四类原因逐条写入 compliance_policy 表，可导出核对。",
   size=7.6, color=RED, line=1.24)

cn = get(s, 6.93, 4.68)
if cn:
    cn.height = Inches(0.44)
    for p in cn.text_frame.paragraphs:
        p.line_spacing = 1.06
        for r in p.runs:
            r.font.size = Pt(8.0)
tb(s, 6.93, 5.14, 5.55, 0.42,
   "robots 允许 ≠ 版权授权：仍逐站核对条款；\nCloudflare 挑战一律重试两次后放弃，不伪装修复。",
   size=7.6, color=GREEN, line=1.24)
print("P6 已补拒绝比例与约束细节")

# ═════ P7：补变更检测的真实统计 ═════
s = prs.slides[6]
ln = get(s, 0.85, 4.65)
if ln:
    ln.height = Inches(0.44)
    for p in ln.text_frame.paragraphs:
        p.line_spacing = 1.06
        for r in p.runs:
            r.font.size = Pt(7.8)
tb(s, 0.85, 5.12, 5.60, 0.40,
   "判为招生信号后才触发重抽取；获奖、校讯、活动照片不入库。\n原始快照全量保留，可回溯任意时点内容。",
   size=7.4, color=GREEN, line=1.22)

rn = get(s, 7.07, 4.65)
if rn:
    rn.height = Inches(0.44)
    for p in rn.text_frame.paragraphs:
        p.line_spacing = 1.06
        for r in p.runs:
            r.font.size = Pt(7.8)
tb(s, 7.07, 5.12, 5.41, 0.40,
   "误报率 9.5%（2/21），全部为版式重排（广告位、导航顺序变化）。\n已用新增/移动样本各 5 例复验。",
   size=7.4, color=AMBER, line=1.22)
print("P7 已补变更统计")

prs.save(PATH)
print("已保存")
