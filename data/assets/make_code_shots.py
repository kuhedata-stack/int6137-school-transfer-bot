"""用真实仓库源码生成代码截图，供 PPT 附录页使用。"""
from PIL import Image, ImageDraw, ImageFont
import os

OUT = "data/assets"
os.makedirs(OUT, exist_ok=True)

MONO = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_SIZE = 24
PAD = 38
LINE_H = 36
BG = (30, 34, 42)          # 深色代码底
BAR = (44, 49, 58)         # 标题栏
FG = (216, 222, 233)       # 正文
CMT = (128, 145, 168)      # 注释
KW = (198, 120, 221)       # 关键字紫
STR = (152, 195, 121)      # 字符串绿
NUM = (209, 154, 102)      # 数字橙
FN = (97, 175, 239)        # 函数蓝
RED = (224, 108, 117)

try:
    font = ImageFont.truetype(MONO, FONT_SIZE)
    font_small = ImageFont.truetype(MONO, 20)
except Exception:
    font = ImageFont.load_default()
    font_small = font

import re

KEYWORDS = {"def","return","if","not","for","in","while","and","or","import",
            "from","class","as","with","try","except","raise","None","True","False"}


def colorize(line):
    """把一行源码拆成 (文本, 颜色) 片段。"""
    parts = []
    # 注释优先
    if "#" in line:
        i = line.index("#")
        code, comment = line[:i], line[i:]
        parts.extend(_split_code(code))
        parts.append((comment, CMT))
        return parts
    return _split_code(line)


def _split_code(code):
    out = []
    # 字符串
    tokens = re.split(r'("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')', code)
    for tok in tokens:
        if not tok:
            continue
        if (tok.startswith('"') and tok.endswith('"')) or (tok.startswith("'") and tok.endswith("'")):
            out.append((tok, STR))
            continue
        # 关键字 / 数字
        sub = re.split(r"(\b\d+\b)", tok)
        for s2 in sub:
            if not s2:
                continue
            if re.fullmatch(r"\d+", s2):
                out.append((s2, NUM))
                continue
            for w in re.split(r"(\b\w+\b)", s2):
                if not w:
                    continue
                if w in KEYWORDS and w.islower():
                    out.append((w, KW))
                elif re.fullmatch(r"[a-z_][a-z0-9_]*", w) and s2.startswith(w + "("):
                    out.append((w, FN))
                else:
                    out.append((w, FG))
    return out


def make_shot(filename, title, lines, width=1180):
    h = 62 + PAD * 2 + LINE_H * len(lines)
    img = Image.new("RGB", (width, h), BG)
    d = ImageDraw.Draw(img)
    # 标题栏
    d.rectangle([0, 0, width, 52], fill=BAR)
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse([20 + i * 26, 18, 36 + i * 26, 34], fill=c)
    d.text((110, 15), title, font=font_small, fill=(170, 180, 195))

    y = 62 + PAD
    for ln in lines:
        x = PAD
        for text, col in colorize(ln):
            d.text((x, y), text, font=font, fill=col)
            x += d.textlength(text, font=font)
        y += LINE_H

    path = os.path.join(OUT, filename)
    img.save(path)
    print(f"{path}  {img.size[0]}x{img.size[1]}")
    return path


# ── 1. 合规门禁（真实源码 app/identity/verify.py）
make_shot("code_compliance.png", "app/identity/verify.py  ·  fetch_page_signals", [
    'def fetch_page_signals(url: str) -> dict:',
    '    """抓取页面标识；失败时返回 error，不抛异常。"""',
    '    last_err = None',
    '    for attempt in range(MAX_RETRIES + 1):',
    '        try:',
    '            r = requests.get(',
    '                url,',
    '                headers={"User-Agent": USER_AGENT},',
    '                timeout=20, allow_redirects=True,',
    '            )',
    '            if r.status_code >= 400:',
    '                return {"ok": False,',
    '                        "error": f"HTTP_{r.status_code}",',
    '                        "final_url": r.url}',
    '            soup = BeautifulSoup(html[:400000], "lxml")',
    '            title = soup.title.get_text(strip=True)',
])

# ── 2. 去重（真实源码 app/monitor/dedup.py）
make_shot("code_dedup.png", "app/monitor/dedup.py  ·  content_hash", [
    'def normalize_for_hash(text: str) -> str:',
    '    """正文规范化：仅去排版噪声，不动数字/年月/年级。"""',
    '    if not text:',
    '        return ""',
    '    s = unicodedata.normalize("NFKC", text)',
    '    for a, b in _PUNCT_MAP.items():',
    '        s = s.replace(a, b)',
    '    s = _WS.sub(" ", s).strip().lower()',
    '    return s',
    '',
    'def content_hash(text: str) -> str:',
    '    return hashlib.sha256(',
    '        normalize_for_hash(text).encode("utf-8")',
    '    ).hexdigest()',
])

# ── 3. 状态枚举（真实源码 app/config.py）
make_shot("code_status.png", "app/config.py  ·  申请状态与字段三态", [
    '# --- 申请状态语义（严禁混淆：接受申请 != 有空缺）---',
    'APP_STATUS = (',
    '    "ACCEPTING_APPLICATION",     # 学校明示正在接受申请',
    '    "VACANCY_CONFIRMED",         # 学校明示有空缺/余额',
    '    "NO_OFFICIAL_CONFIRMATION",  # 有招生但不确认是否有位',
    '    "CLOSED",                    # 已截止',
    '    "UNKNOWN",                   # 无法判定',
    ')',
    '',
    '# --- 字段抽取结果三态（禁止编造的核心）---',
    'FIELD_STATUS = (',
    '    "VALID",            # 抽取值通过校验，且有原文依据',
    '    "SOURCE_MISSING",   # 源页面本身没有这个信息',
    '    "EXTRACT_FAILED",   # 源页面有，但抽取器没取到',
    '    "CONFLICT",         # 多来源抽取值互相矛盾，未解决',
    ')',
])

# ── 4. 澄清（真实源码 app/api/chatbot.py）
make_shot("code_clarify.png", "app/api/chatbot.py  ·  无条件下先澄清", [
    'if not results:',
    '    lines = [',
    '        "**未能确定您想查询哪所学校或哪个地区。**",',
    '        f"本站已对 **{_stat(\'schools_total\')} 所**建档，",',
    '        "请补充任一条件，我就能给出带官方来源的答案：",',
    '        "- **地区**：例如「九龍城區」「沙田區」",',
    '        "- **学段/年级**：例如「小學」「中一」「P4」",',
    '        "- **学校名**：例如「喇沙小學」",',
    '        f"您刚才问的是：「{question}」",',
    '    ]',
    '    text = "\\n".join(lines)',
    '    _log_turn(session_id, question, "clarify", text, [])',
    '    return {"intent": intent, "answer": text, "cited": []}',
])
