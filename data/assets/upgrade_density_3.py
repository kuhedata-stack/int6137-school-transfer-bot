"""继续加密：P2/P14/P22 等页补证据并修过时表述。"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

PATH = "docs/ppt/INT6137_答辩PPT_26页.pptx"
NAVY = RGBColor(0x16, 0x2B, 0x40)
GREY = RGBColor(0x5E, 0x6E, 0x7E)
GREEN = RGBColor(0x1E, 0x7B, 0x4F)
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


def get(slide, x, y, tol=0.12):
    for sh in slide.shapes:
        if sh.has_text_frame and abs(sh.left / 914400 - x) < tol and abs(sh.top / 914400 - y) < tol:
            return sh
    return None


def shrink_body(shape, size=8.6, line=1.30):
    for p in shape.text_frame.paragraphs:
        p.line_spacing = line
        for r in p.runs:
            r.font.size = Pt(size)


# ═════ P2 项目概览：三卡补量化对比 ═════
s = prs.slides[1]
ev = [
    (0.85, 5.20, "6 所 × 每所 3 次核对\n≈ 18 次往返，耗时半天"),
    (4.94, 5.20, "一次提问给候选清单\n含官方链接，可自行核"),
    (9.03, 5.20, "全库 1,014 条公告中\n仅 6 条明写「尚有学额」"),
]
for x, y, text in ev:
    tb(s, x, y, 3.40, 0.52, text, size=8.0, color=AMBER, line=1.32)
print("P2 已补量化对比")

# 修「显示抓取时间与状态」
b = get(s, 4.94, 3.02)
if b:
    for p in b.text_frame.paragraphs:
        for r in p.runs:
            if "抓取时间" in r.text:
                r.text = r.text.replace("显示抓取时间与状态", "显示申请状态与公告日期")
    print("  P2 已改：抓取时间 → 公告日期")

# ═════ P14 端到端测试：四行补真实用例 ═════
s = prs.slides[13]
ev14 = [
    (4.10, 2.30, "对应 D1-01：九龍城區小四插班 → 返回多校，逐条给公告链接"),
    (4.10, 3.20, "对应 C05–C07：简繁混写可识别；追问「那沙田呢」承继年级"),
    (4.10, 4.10, "对应 D3-01：彩虹龍王侏羅紀 → 明确说查无此校，不编造"),
    (4.10, 5.00, "对应 C11：清空密钥触发降级；D3-02：空缺未确认不说「有」"),
]
for x, y, text in ev14:
    b = get(s, x, y)
    if b:
        shrink_body(b, size=8.0, line=1.24)
        b.height = Inches(0.26)
    tb(s, x, y + 0.28, 8.30, 0.24, text, size=7.6, color=GREEN, line=1.18)
print("P14 已补用例编号")

# 修「来源、抓取时间」
b = get(s, 4.10, 2.30)
if b:
    for p in b.text_frame.paragraphs:
        for r in p.runs:
            if "抓取时间" in r.text:
                r.text = r.text.replace("抓取时间", "公告链接")
    print("  P14 已改：抓取时间 → 公告链接")

# ═════ P22 汇报节奏：补评分权重与时长校准 ═════
s = prs.slides[21]
ev22 = [
    (4.85, 2.32, "权重 10 分 · 建议 1 分 45 秒，不超 2 分"),
    (4.85, 3.21, "权重 12 分 + 12 分 · 本节最长，需两人分工不重疊"),
    (4.85, 4.20, "权重 12 分 · Demo 占 4 分钟，实测三场景需 2 分 30 秒"),
    (4.85, 5.10, "权重 6 分 + 10 分 · 個人貢獻需逐人說明可核驗產物"),
]
for x, y, text in ev22:
    b = get(s, x, y)
    if b:
        shrink_body(b, size=8.2, line=1.22)
        b.height = Inches(0.26)
    tb(s, x, y + 0.28, 8.30, 0.22, text, size=7.4, color=GREY, line=1.16)
print("P22 已补权重与时长")

prs.save(PATH)
print("已保存")
