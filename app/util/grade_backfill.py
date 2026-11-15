"""年级字段规范化回填。

把 ann_fields 中 field='grade' 的 raw_value 规范化为标准值（P1/P1-P5/S2-S4），
写入独立列 `value_norm`。**不改写 raw_value** —— 原文必须保留以便溯源。

幂等：重复执行结果不变。
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone, timedelta

from app.util.grade_norm import normalize_grade

TZ = timezone(timedelta(hours=8))
DB = "data/int6137.db"


def _now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def ensure_column(conn: sqlite3.Connection) -> bool:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(ann_fields)")]
    if "value_norm" in cols:
        return False
    conn.execute("ALTER TABLE ann_fields ADD COLUMN value_norm TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ann_fields_norm ON ann_fields(field, value_norm)"
    )
    return True


def backfill(apply: bool = True) -> dict:
    conn = sqlite3.connect(DB)
    added = ensure_column(conn)

    rows = list(conn.execute(
        "SELECT id, ann_id, raw_value FROM ann_fields "
        "WHERE field='grade' AND status='VALID'"
    ))

    results = {"added_column": added, "scanned": len(rows),
               "normalized": 0, "unparsed": 0, "updated": 0,
               "unparsed_samples": []}

    updates = []
    for fid, ann_id, raw in rows:
        norm = normalize_grade(raw or "")
        if norm:
            results["normalized"] += 1
            updates.append((norm, _now(), fid))
        else:
            results["unparsed"] += 1
            if len(results["unparsed_samples"]) < 12:
                results["unparsed_samples"].append({"ann_id": ann_id, "raw": (raw or "")[:60]})

    if apply and updates:
        # 只写 value_norm，不动 raw_value / created_at（历史数据不改写）
        conn.executemany(
            "UPDATE ann_fields SET value_norm=? WHERE id=?",
            [(n, fid) for n, _, fid in updates],
        )
        conn.commit()
        results["updated"] = len(updates)

    # 统计覆盖
    if apply:
        total = conn.execute(
            "SELECT COUNT(*) FROM ann_fields WHERE field='grade' AND status='VALID'"
        ).fetchone()[0]
        with_norm = conn.execute(
            "SELECT COUNT(*) FROM ann_fields WHERE field='grade' AND status='VALID' "
            "AND value_norm IS NOT NULL"
        ).fetchone()[0]
        results["coverage"] = round(with_norm / total, 4) if total else 0.0
        results["total_valid_grade"] = total
    conn.close()
    return results


if __name__ == "__main__":
    apply = "--dry-run" not in sys.argv
    out = backfill(apply=apply)
    print(json.dumps(out, ensure_ascii=False, indent=2))
