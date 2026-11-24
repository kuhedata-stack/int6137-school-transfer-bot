"""把 kb_schools_final.md 拆成 ≤185k 的分片，供 kb_text_add 导入。"""
import re, os

SRC = "data/kb/kb_schools_final.md"
OUT = "data/kb/parts"
LIMIT = 185000

os.makedirs(OUT, exist_ok=True)
for f in os.listdir(OUT):
    os.remove(os.path.join(OUT, f))

s = open(SRC, encoding="utf-8").read()
secs = [(m.start(), m.group(1)) for m in re.finditer(r"^## (.+)$", s, re.M)]
head = s[: secs[0][0]]

parts, cur, cur_len = [], [], len(head)
for i, (pos, name) in enumerate(secs):
    end = secs[i + 1][0] if i + 1 < len(secs) else len(s)
    body = s[pos:end]
    if cur and cur_len + len(body) > LIMIT:
        parts.append(cur)
        cur, cur_len = [], 0
    cur.append(body)
    cur_len += len(body)
if cur:
    parts.append(cur)

for n, chunk in enumerate(parts, 1):
    txt = (head if n == 1 else "") + "".join(chunk)
    path = f"{OUT}/kb_part{n}.md"
    open(path, "w", encoding="utf-8").write(txt)
    print(f"part{n}: {len(txt)} 字符 -> {path}")

print(f"共 {len(parts)} 片，单片均 ≤ {LIMIT}")
