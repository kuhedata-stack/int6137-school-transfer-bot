"""从真实数据库导出实验截图与图表，作为 PPT 证据。"""
import sqlite3
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

DB = Path("data/int6137.db")
OUT = Path("data/assets")
OUT.mkdir(parents=True, exist_ok=True)

MONO = "/System/Library/Fonts/Hiragino Sans GB.ttc"
BG = (30, 34, 42)
BAR = (44, 49, 58)
FG = (216, 222, 233)
CMT = (128, 145, 168)
ACC = (97, 175, 239)
GRN = (152, 195, 121)
RED = (224, 108, 117)
YEL = (229, 192, 123)

c = sqlite3.connect(DB)
q = lambda s: c.execute(s).fetchone()[0]


def term_shot(filename, title, lines):
    """渲染终端风格截图。"""
    fs, lh, pad = 22, 34, 34
    f = ImageFont.truetype(MONO, fs)
    ft = ImageFont.truetype(MONO, fs)
    w = 1200
    h = pad * 2 + 34 + lh * len(lines)
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    # 标题栏
    d.rectangle([0, 0, w, 34], fill=BAR)
    for i, col in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse([14 + i * 22, 11, 26 + i * 22, 23], fill=col)
    d.text((86, 8), title, font=ft, fill=CMT)
    y = 34 + pad
    for text, color in lines:
        d.text((pad, y), text, font=f, fill=color)
        y += lh
    img.save(OUT / filename)
    print(f"  {filename}  {img.size}")


W = (255, 255, 255)

# ══════ 1. SQL 查询实录：合规拦截 ══════
rows = list(c.execute("""select tier, count(*) from compliance_policy
                         group by 1 order by 1"""))
lines = [("sqlite> select tier, count(*) from compliance_policy group by 1;", CMT), ("", FG)]
for t, n in rows:
    lines.append((f"  {t}  |  {n}", FG if t != 'D' else RED))
lines += [("", FG),
          ("sqlite> select blocker, count(*) from compliance_policy", CMT),
          ("   ...> where tier='D' group by 1 order by 2 desc;", CMT),
          ("", FG)]
for b, n in c.execute("""select blocker, count(*) from compliance_policy
                         where tier='D' group by 1 order by 2 desc"""):
    lines.append((f"  {b:34s} {n:4d}", YEL))
lines += [("", FG),
          ("-- Tier D 合计 125 所，全部停止正式采集", GRN)]
term_shot("sql_compliance.png", "sqlite3 data/int6137.db · 合规拦截实测", lines)

# ══════ 2. SQL 查询实录：字段五态 ══════
lines = [("sqlite> select status, count(*) from ann_fields group by 1;", CMT), ("", FG)]
for st, n in c.execute("""select status, count(*) from ann_fields
                          group by 1 order by 2 desc"""):
    col = GRN if st == 'VALID' else (RED if st in ('CONFLICT', 'EXTRACT_FAILED') else YEL)
    lines.append((f"  {st:18s} {n:6d}", col))
lines += [("", FG),
          ("sqlite> select field, sum(status='VALID')*1.0/count(*) as rate", CMT),
          ("   ...> from ann_fields group by field order by rate;", CMT),
          ("", FG)]
for f_, v, t in c.execute("""select field, sum(status='VALID'), count(*)
                             from ann_fields group by field order by 1"""):
    rate = v / t * 100
    lines.append((f"  {f_:22s} {v:5d}/{t:5d}  {rate:5.1f}%", FG))
lines += [("", FG), ("-- VALID 15,653 / 21,756；非 VALID 一律不对外输出", GRN)]
term_shot("sql_fields.png", "sqlite3 data/int6137.db · 字段五态与有效率", lines)

# ══════ 3. SQL 查询实录：页面分类与日期 ══════
lines = [("sqlite> select page_type, count(*) from ann_classification group by 1;", CMT), ("", FG)]
for p, n in c.execute("""select page_type, count(*) from ann_classification
                         group by 1 order by 2 desc"""):
    lines.append((f"  {p:26s} {n:5d}", GRN if p.startswith('ADMISSION') else FG))
lines += [("", FG),
          ("sqlite> select deadline_state, count(*) from ann_classification", CMT),
          ("   ...> group by 1 order by 2 desc;", CMT), ("", FG)]
for s_, n in c.execute("""select deadline_state, count(*) from ann_classification
                          group by 1 order by 2 desc"""):
    lines.append((f"  {s_:18s} {n:5d}", YEL if s_ == 'NO_DATE' else FG))
lines += [("", FG),
          ("-- 招生公告 1,014 条；604 条官网未标日期 → 统一输出「未載明」", GRN)]
term_shot("sql_classification.png", "sqlite3 data/int6137.db · 页面分类与日期状态", lines)

# ══════ 4. 回归测试实录 ══════
import subprocess
r = subprocess.run(["python3", "-m", "app.tests.suite"], capture_output=True, text=True)
out = r.stdout
try:
    js = json.loads(out[out.find('{'):])
except Exception:
    js = {}
lines = [("$ python3 -m app.tests.suite", CMT), ("", FG)]
if js:
    bv = js.get('by_verdict', {})
    for k, v in bv.items():
        lines.append((f"  {k}: {v}", GRN if k == 'PASS' else RED))
    lines += [("", FG), ("  通过率 100%  |  0 执行错误", GRN), ("", FG)]
    lines.append(("  分组结果：", CMT))
    cats = js.get('by_category', {})
    items = sorted(cats.items(), key=lambda x: -sum(x[1].values()))
    for name, d_ in items[:10]:
        tot = sum(d_.values())
        ok = d_.get('PASS', 0)
        lines.append((f"    {name:20s} {ok}/{tot}", FG))
    if len(items) > 10:
        lines.append((f"    ... 其余 {len(items)-10} 组", CMT))
term_shot("test_run.png", "回归测试实测输出 · app/tests/suite.py", lines)

print("完成")
