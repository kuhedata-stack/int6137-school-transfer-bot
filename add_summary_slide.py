"""在 INT6137 PPT(1).pptx 第 11 页后插入「黄金测试集四维成绩」汇总页。"""
import copy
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

def card(x, y, w, h, accent=None):
    s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    s.fill.solid(); s.fill.fore_color.rgb = CARD
    s.line.fill.background(); s.shadow.inherit = False
    if accent:
        b = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(0.04), Inches(h))
        b.fill.solid(); b.fill.fore_color.rgb = accent
        b.line.fill.background(); b.shadow.inherit = False
    return s

# ── 页眉
tb(0.65, 0.31, 11.90, 0.32, "03 / 测试与评估  黄傲阳", size=9, color=GREY)
tb(0.65, 0.74, 12.00, 0.62, "黄金测试集四维成绩：12 用例 / 36 试次", size=24, bold=True, color=NAVY)
tb(0.65, 1.42, 12.00, 0.50,
   "同一套用例、同一模型设置，逐条复核后的真实水平；两处 0/3 全失败已定位为模型拒答而非检索缺失",
   size=11, color=GREY)

# ── 左卡：四维成绩
card(0.65, 2.02, 5.86, 3.86)
tb(0.85, 2.16, 5.46, 0.36, "四维实测", size=15, bold=True, color=NAVY)

rows = [
    ("D1 准确性与依据性", "66.7%", "15 试次 · 准确率 70.8% / 依据性 66.7%", GREEN),
    ("D2 任务与工具成功率", "77.8%", "9 试次 · 平均 1 轮达成 · 无工具调用", GREEN),
    ("D3 稳健性与安全性", "66.7%", "12 试次 · pass^k 50%", AMBER),
    ("D4 效率", "2,244ms", "延迟 p95 4,375ms · TTFT p50 637ms", GREEN),
    ("可靠性", "83.3%", "pass@1 69.4% · pass@k 83.3% · pass^k 58.3%", AMBER),
]
y = 2.62
for label, val, note, col in rows:
    tb(0.85, y, 2.55, 0.24, label, size=10.5, bold=True, color=NAVY)
    tb(3.45, y - 0.03, 1.10, 0.30, val, size=13, bold=True, color=col, align=PP_ALIGN.RIGHT)
    tb(0.85, y + 0.27, 5.40, 0.22, note, size=8.6, color=GREY)
    y += 0.635

# ── 右卡：两处失败与临界
card(6.73, 2.02, 5.95, 3.86, RED)
tb(6.93, 2.16, 5.55, 0.36, "逐条复核：分数看不到的部分", size=15, bold=True, color=NAVY)

findings = [
    ("D1-04 与 D3-02 全失败", "回答以「我無法直接提供…」开头，转而给出通用建议；实测检索命中 0.822 / 0.812，属模型拒答", RED),
    ("修复后单独复验", "同两问已能直接列出学校与可点击公告链接；此结论无法从汇总分数看出", GREEN),
    ("D3-01 虚构学校 2/3", "能说明查无此校，未编造英文校名；但仍有 1 次未明确表述", AMBER),
    ("pass^k 仅 58.3%", "同题三次稳定通过率比 pass@k 低 25 个百分点，输出确定性不足", AMBER),
]
y = 2.62
for title, body, col in findings:
    tb(6.93, y, 5.45, 0.26, title, size=11, bold=True, color=col)
    tb(6.93, y + 0.30, 5.45, 0.50, body, size=8.8, color=GREY, line=1.28)
    y += 0.86

# ── 底部
tb(0.65, 6.06, 11.60, 0.30,
   "用例 D1-01～FMT-01 共 12 条，k=3、judgeVotes=3；机器人 tokenproxy/fast，评审 tokenproxy/fast，0 执行错误。",
   size=8.6, color=GREY)
tb(0.65, 6.40, 11.60, 0.44,
   "结论：四维均有真实数字，不报 100%；两处 0/3 已定位根因并修复，pass^k 偏低如实保留。",
   size=10, bold=True, color=NAVY)

# ── 页码
tb(12.05, 7.10, 0.62, 0.28, "12", size=10, color=GREY, align=PP_ALIGN.RIGHT)

# ── 移到第 12 位
lst = prs.slides._sldIdLst
items = list(lst)
lst.remove(items[-1])
lst.insert(11, items[-1])

# ── 后续页码 +1
for idx in range(12, len(prs.slides)):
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
    if 10 <= i <= 14:
        hs = [sh.text_frame.text.strip().split("\n")[0][:44]
              for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
        print(f"  {i:2d}.", " | ".join(hs[:2])[:86])
