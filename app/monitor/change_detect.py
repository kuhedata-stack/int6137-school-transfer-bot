"""P1 要求：监测周期之间的更新检测。

此前 content_changes 表没有任何写入者 —— 表建了但从未用过，
所以"能检测公告变化"这一条只有说法没有证据。
本模块补上写入端：对比同一 URL 的历史快照，只记录**真实内容变化**。

口径：
  - 只比较同一 school_id + url 的相邻两次快照
  - 变化判定用规范化正文哈希，不是字节哈希（否则时间戳/随机广告位会误报）
  - 只在哈希不同才写 content_changes，写明旧新哈希与变更摘要
"""
from __future__ import annotations

import difflib
import json

from ..db import now_iso, session
from ..monitor.dedup import normalize_for_hash


def _load_text(path: str) -> str:
    from pathlib import Path
    p = Path(path)
    if not p.exists():
        return ""
    try:
        if p.suffix.lower() == ".pdf":
            import pypdf
            return "\n".join((pg.extract_text() or "") for pg in pypdf.PdfReader(str(p)).pages)
        from bs4 import BeautifulSoup
        return BeautifulSoup(p.read_text(encoding="utf-8", errors="ignore"),
                             "lxml").get_text("\n", strip=True)
    except Exception:  # noqa: BLE001
        return ""


def detect_changes(limit_schools: int | None = None) -> dict:
    import hashlib

    stats = {"pairs_compared": 0, "changes_detected": 0, "skipped": 0, "schools": 0}

    with session() as conn:
        q = """SELECT school_id, url, snapshot_id, storage_path, captured_at
               FROM raw_snapshots
               WHERE storage_path IS NOT NULL
               ORDER BY school_id, url, captured_at"""
        rows = [dict(r) for r in conn.execute(q)]

    by_key: dict[tuple, list] = {}
    for r in rows:
        by_key.setdefault((r["school_id"], r["url"]), []).append(r)

    if limit_schools:
        keep_schools = sorted({k[0] for k in by_key})[:limit_schools]
        by_key = {k: v for k, v in by_key.items() if k[0] in keep_schools}

    stats["schools"] = len({k[0] for k in by_key})

    out = []
    for (sid, url), snaps in by_key.items():
        if len(snaps) < 2:
            continue
        prev = None
        for s in snaps:
            text = _load_text(s["storage_path"])
            if not text:
                stats["skipped"] += 1
                continue
            h = hashlib.sha256(normalize_for_hash(text).encode()).hexdigest()
            if prev is not None:
                stats["pairs_compared"] += 1
                if h != prev["hash"]:
                    stats["changes_detected"] += 1
                    d = difflib.unified_diff(
                        prev["text"][:4000].splitlines(), text[:4000].splitlines(),
                        lineterm="", n=1)
                    diff_lines = list(d)[:40]
                    summary = "\n".join(diff_lines)
                    # 重排版识别：新增集合与删除集合完全相同（仅顺序变化）时，
                    # 内容其实没变，标记出来避免家长被"公告已更新"误导。
                    adds = sorted(x[1:].strip() for x in diff_lines
                                  if x.startswith("+") and not x.startswith("+++"))
                    dels = sorted(x[1:].strip() for x in diff_lines
                                  if x.startswith("-") and not x.startswith("---"))
                    if adds and adds == dels:
                        summary = "[重排版/仅有顺序变化，内容实质未改]\n" + summary
                    out.append((sid, url, prev["sid"], s["snapshot_id"],
                                prev["hash"], h, summary))
            prev = {"hash": h, "text": text, "sid": s["snapshot_id"]}

    with session() as conn:
        for sid, url, old_id, new_id, oh, nh, summary in out:
            exists = conn.execute(
                """SELECT 1 FROM content_changes
                   WHERE school_id=? AND url=? AND old_sha=? AND new_sha=?""",
                (sid, url, oh, nh)).fetchone()
            if exists:      # 幂等：同一对快照不重复写
                continue
            conn.execute(
                """INSERT INTO content_changes
                   (school_id,url,old_sha,new_sha,diff_summary,detected_at)
                   VALUES (?,?,?,?,?,?)""",
                (sid, url, oh, nh, summary, now_iso()))
    return stats


if __name__ == "__main__":
    print(json.dumps(detect_changes(), ensure_ascii=False, indent=2))
