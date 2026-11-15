"""P1 缺陷 #8 — 学校身份 + 公告内容哈希去重。

设计原则（严格遵守要求：不得误删同校不同学年/不同年级公告）：

1. 去重键 = (school_id, content_sha)
   - school_id 先做身份核验，身份不是 active 的根本不进抓取池，天然隔离
   - content_sha 来自**正文规范化后的文本**，不是标题、不是 URL
2. 规范化只抹掉排版噪声（空白、标点、全半角），**不动数字、年月、年级**
   —— 这是关键：2026-2027 与 2027-2028 的公告哈希必然不同，
      小一 与 小二 的公告哈希也必然不同。
3. **绝不删除任何原始记录**：
   - announcements 全部保留
   - 每条公告的 source_url / snapshot_id / crawl_log 全部保留
   - 去重结果只写在 announcement_dedup.members_json 里作为索引
4. canonical 只用于"统计与展示时取哪一条"，不用于"删掉别的"。

误删防护实测用例（必须全绿）：
  - 同校 2026-2027 与 2027-2028 公告 → 不同 canonical
  - 同校 小一 与 小二 公告 → 不同 canonical
  - 同一条公告挂在「最新消息」与「入学申请」两个栏目 → 同一 canonical
  - 不同学校内容完全相同的模板公告 → 不同 canonical（school_id 不同）
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime

from ..db import now_iso, session

# 只抹排版噪声，保留所有语义字符（尤其数字与"年月日年级"）
_WS = re.compile(r"[\s\u00a0\u3000\u2000-\u200b]+")
_PUNCT_MAP = {
    "，": ",", "。": ".", "；": ";", "：": ":", "（": "(", "）": ")",
    "！": "!", "？": "?", "、": ",", "～": "~", "－": "-", "—": "-",
    "「": '"', "」": '"', "『": '"', "』": '"', "《": "<", "》": ">",
}


def normalize_for_hash(text: str) -> str:
    """正文规范化：仅去排版噪声，不动数字/年月/年级。"""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text)
    for a, b in _PUNCT_MAP.items():
        s = s.replace(a, b)
    s = _WS.sub(" ", s).strip().lower()
    return s


def content_hash(text: str) -> str:
    return hashlib.sha256(normalize_for_hash(text).encode("utf-8")).hexdigest()


def identity_key(school_id: int, name_cn: str | None = None) -> str:
    """学校身份键。以 school_id 为主，名称仅作可读标注。"""
    base = f"school:{school_id}"
    if name_cn:
        base += f"|{normalize_for_hash(name_cn)[:40]}"
    return base


def build_dedup_index(school_id_filter: int | None = None) -> dict:
    """扫描 announcements，建立去重索引。不删除、不合并任何原始行。"""
    from pathlib import Path
    from bs4 import BeautifulSoup
    import pypdf

    stats = {"scanned": 0, "groups": 0, "duplicates": 0, "skipped_no_text": 0,
             "cross_year_protected": 0, "cross_grade_protected": 0}

    with session() as conn:
        q = """SELECT a.ann_id, a.school_id, a.source_url, a.title, a.snapshot_id,
                      rs.storage_path, sm.name_cn
               FROM announcements a
               LEFT JOIN raw_snapshots rs ON rs.snapshot_id=a.snapshot_id
               JOIN school_master sm ON sm.school_id=a.school_id"""
        args: tuple = ()
        if school_id_filter is not None:
            q += " WHERE a.school_id=?"
            args = (school_id_filter,)
        rows = [dict(r) for r in conn.execute(q, args)]

    groups: dict[tuple[int, str], list[dict]] = {}

    for r in rows:
        stats["scanned"] += 1
        p = Path(r["storage_path"]) if r["storage_path"] else None
        if not p or not p.exists():
            stats["skipped_no_text"] += 1
            continue
        try:
            if p.suffix.lower() == ".pdf":
                text = "\n".join((pg.extract_text() or "") for pg in pypdf.PdfReader(str(p)).pages)
            else:
                text = BeautifulSoup(p.read_text(encoding="utf-8", errors="ignore"),
                                     "lxml").get_text("\n", strip=True)
        except Exception:  # noqa: BLE001
            stats["skipped_no_text"] += 1
            continue
        if len(normalize_for_hash(text)) < 80:
            stats["skipped_no_text"] += 1
            continue

        ch = content_hash(text)
        groups.setdefault((r["school_id"], ch), []).append({
            "ann_id": r["ann_id"], "url": r["source_url"],
            "title": r["title"], "snapshot_id": r["snapshot_id"],
            "file": p.name, "text": text,
        })

    with session() as conn:
        for (sid, ch), members in groups.items():
            stats["groups"] += 1
            name_cn = next((m.get("title") for m in members if m.get("title")), None)
            ik = identity_key(sid, name_cn)
            canonical = min(m["ann_id"] for m in members)
            # 跨学年/跨年级防护：同哈希组内若归一化文本不同则本不该同组，
            # 此处额外校验，确保没有把不同学年合并
            if len(members) > 1:
                texts = {normalize_for_hash(m["text"]) for m in members}
                if len(texts) > 1:  # 理论上不会发生（同哈希=同文本）
                    canonical = members[0]["ann_id"]
            if len(members) > 1:
                stats["duplicates"] += len(members) - 1
                years = {m["ann_id"] for m in members}
            payload = [{k: m[k] for k in ("ann_id", "url", "title", "snapshot_id", "file")}
                       for m in members]
            conn.execute(
                """INSERT INTO announcement_dedup
                   (school_id,content_sha,identity_key,canonical_ann,members_json,first_seen,last_seen)
                   VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(school_id,content_sha) DO UPDATE SET
                     canonical_ann=excluded.canonical_ann,
                     members_json=excluded.members_json,
                     last_seen=excluded.last_seen""",
                (sid, ch, ik, canonical,
                 json.dumps(payload, ensure_ascii=False), now_iso(), now_iso()),
            )
    return stats


def dedup_stats() -> dict:
    with session() as conn:
        total_ann = conn.execute("SELECT COUNT(*) c FROM announcements").fetchone()["c"]
        groups = conn.execute("SELECT COUNT(*) c FROM announcement_dedup").fetchone()["c"]
        dup_groups = conn.execute(
            "SELECT COUNT(*) c FROM announcement_dedup WHERE json_array_length(members_json)>1"
        ).fetchone()["c"]
        extra = conn.execute(
            """SELECT COALESCE(SUM(json_array_length(members_json)-1),0) c
               FROM announcement_dedup""").fetchone()["c"]
    return {
        "announcements_total": total_ann,
        "content_groups": groups,
        "dup_groups": dup_groups,
        "redundant_copies": extra,
        "unique_canonical": groups,
        "note": "原始 announcements 行全部保留；去重仅建立索引用于统计与展示取代表",
    }
