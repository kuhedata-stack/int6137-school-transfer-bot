"""把 P23/P24 的伪代码替换为真实源码截图，并新增 GitHub 仓库页。"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

SRC = "INT6137 改版.pptx"
OUT = "INT6137 改版.pptx"
A = "/Users/pengjianhui/Desktop/6136/data/assets"

CARD = RGBColor(0xF1, 0xF5, 0xF9)
NAVY = RGBColor(0x16, 0x2B, 0x40)
GREY = RGBColor(0x5E, 0x6E, 0x7E)
GREEN = RGBColor(0x1E, 0x7B, 0x4F)
DARK = RGBColor(0x1E, 0x22, 0x2A)

prs = Presentation(SRC)


def replace_code(idx, left_img, right_img, subtitle):
    """替换指定页的两个代码块为图片。"""
    s = prs.slides[idx]
    # 改副标题
    for sh in s.shapes:
        if sh.has_text_frame and sh.text_frame.text.startswith("Python 风格伪代码"):
            for p in sh.text_frame.paragraphs:
                for r in p.runs:
                    r.text = subtitle
            break
    # 删掉代码文本与深色底
    kill = []
    for sh in s.shapes:
        if not sh.has_text_frame:
            continue
        t = sh.text_frame.text.strip()
        if t.startswith("policy =") or t.startswith("text = normal") or \
           t.startswith("filters =") or t.startswith("if not source_span"):
            kill.append(sh)
    # 删除原先的深色代码容器（在代码文本下方、宽 5.47 高 2.93）
    for sh in s.shapes:
        if sh.has_text_frame:
            continue
        w, h = sh.width / 914400, sh.height / 914400
        if abs(w - 5.47) < 0.05 and abs(h - 2.93) < 0.05:
            kill.append(sh)
    for sh in kill:
        sh._element.getparent().remove(sh._element)

    # 放图片
    for img, x in ((left_img, 0.87), (right_img, 6.99)):
        pic = s.shapes.add_picture(f"{A}/{img}", Inches(x), Inches(2.79),
                                   width=Inches(5.47))
        # 居中垂直对齐
        target_h = 2.93
        if pic.height / 914400 > target_h:
            pic.width = int(pic.width * target_h / (pic.height / 914400))
            pic.height = Inches(target_h)
            pic.left = Inches(x + (5.47 - pic.width / 914400) / 2)
        else:
            pic.top = Inches(2.79 + (target_h - pic.height / 914400) / 2)
    print(f"P{idx+1} 已替换为真实源码截图")


replace_code(22, "code_compliance.png", "code_dedup.png",
             "真实项目源码截图 · 取自仓库 app/identity/verify.py 与 app/monitor/dedup.py")
replace_code(23, "code_status.png", "code_clarify.png",
             "真实项目源码截图 · 取自仓库 app/config.py 与 app/api/chatbot.py")

# ── 新增 GitHub 仓库页（插到最后附錄之后、参考资料之前）
slide = prs.slides.add_slide(prs.slides[22].slide_layout)
for sh in list(slide.shapes):
    sh._element.getparent().remove(sh._element)


def tb(x, y, w, h, s, size=11, bold=False, color=NAVY, align=PP_ALIGN.LEFT,
       anchor=MSO_ANCHOR.TOP, line=1.24):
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
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y),
                                Inches(w), Inches(h))
    sh.fill.solid(); sh.fill.fore_color.rgb = color
    sh.line.fill.background(); sh.shadow.inherit = False
    return sh


tb(0.65, 0.31, 11.90, 0.32, "附錄/不占正式講解時間  彭建輝", size=9, color=GREY)
tb(0.65, 0.80, 12.00, 0.62, "附錄 F｜開源倉庫與可核驗證據", size=24, bold=True, color=NAVY)
tb(0.65, 1.50, 12.00, 0.46,
   "全部源碼、數據管道與評估記錄已開源，評審可自行 clone 覆核每一項聲明",
   size=11, color=GREY)

# 仓库卡
rect(0.65, 2.10, 12.02, 1.22, DARK)
tb(0.92, 2.28, 11.50, 0.30, "GitHub · PUBLIC", size=10, bold=True, color=RGBColor(0x7E, 0xD3, 0x8A))
tb(0.92, 2.62, 11.50, 0.42,
   "github.com/kuhedata-stack/int6137-school-transfer-bot",
   size=19, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
tb(0.92, 3.04, 11.50, 0.24,
   "135 個檔案 · 完整提交歷史 · MIT 授權 · 可直接 clone 覆核",
   size=9, color=RGBColor(0x9A, 0xA8, 0xBC))

# 四张卡：可核验什么
items = [
    ("源碼", "app/ 下 8 個模組\n合規、抽取、去重、查詢\nP23/P24 截圖即取自於此"),
    ("數據管道", "scripts/ 與 data/kb/\n抓取、分類、知識庫生成\n每步可重跑"),
    ("評估記錄", "data/kb/ 下 15 份 JSON\n黃金測試集、七輪迭代\nP12/P13 數字來源"),
    ("文檔", "README、部署指南\n系統測試報告、迭代歷史\n口徑與局限均寫明"),
]
x = 0.65
for title, body in items:
    rect(x, 3.52, 2.88, 1.86, CARD)
    rect(x, 3.52, 0.04, 1.86, GREEN)
    tb(x + 0.20, 3.68, 2.50, 0.28, title, size=12, bold=True, color=NAVY)
    tb(x + 0.20, 4.02, 2.52, 1.24, body, size=8.6, color=GREY, line=1.34)
    x += 3.02

# 底部三个数字
tb(0.65, 5.62, 3.80, 0.26, "可當場核驗", size=10, bold=True, color=GREEN)
tb(0.65, 5.92, 3.80, 0.52,
   "① P23/P24 截圖中的函數名\n    可在倉庫對應檔案搜到",
   size=8.6, color=GREY, line=1.30)
tb(4.60, 5.62, 3.90, 0.26, "可重現", size=10, bold=True, color=GREEN)
tb(4.60, 5.92, 3.90, 0.52,
   "② 評估 JSON 完整保留\n    12 用例 36 試次可重跑",
   size=8.6, color=GREY, line=1.30)
tb(8.60, 5.62, 4.00, 0.26, "可追溯", size=10, bold=True, color=GREEN)
tb(8.60, 5.92, 4.00, 0.52,
   "③ 每次修復都有對應 commit\n    訊息寫明改動與驗證方式",
   size=8.6, color=GREY, line=1.30)

tb(0.65, 6.62, 11.90, 0.30,
   "評審如需核驗任一頁的數字，均可在倉庫中找到對應的代碼、數據或日誌。",
   size=9, color=GREY)

tb(12.15, 7.10, 0.50, 0.28, "25", size=10, color=GREY, align=PP_ALIGN.RIGHT)

# 移到倒数第二位（参考资料之前）
lst = prs.slides._sldIdLst
items_xml = list(lst)
lst.remove(items_xml[-1])
lst.insert(len(items_xml) - 1, items_xml[-1])

# 后续页码
for idx in range(24, len(prs.slides)):
    for sh in prs.slides[idx].shapes:
        if sh.has_text_frame:
            t = sh.text_frame.text.strip()
            if t.isdigit() and len(t) <= 2 and sh.top / 914400 > 6.8:
                for p in sh.text_frame.paragraphs:
                    for r in p.runs:
                        if r.text.strip().isdigit():
                            r.text = str(int(t) + 1)

prs.save(OUT)
print("已保存")

chk = Presentation(OUT)
print("总页数:", len(chk.slides))
for i, s in enumerate(chk.slides, 1):
    if i >= 22:
        hs = [sh.text_frame.text.strip().split("\n")[0][:44]
              for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
        pics = sum(1 for sh in s.shapes if sh.shape_type == 13)
        print(f"  {i:2d}. [图{pics}] " + " | ".join(hs[:1])[:70])
