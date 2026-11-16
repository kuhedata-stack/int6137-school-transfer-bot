"""M5e — 从抓取快照到公告记录的抽取流水线。

链路：raw_snapshots -> announcements -> 文本化 -> extractor -> validator -> ann_fields
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from bs4 import BeautifulSoup

from ..db import now_iso, session
from .llm import get_extractor
from .validator import extract_and_store


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html[:900000], "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    txt = soup.get_text("\n", strip=True)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt


def pdf_to_text(path: Path) -> tuple[str, str]:
    """返回 (text, status)。无文字层则返回空文本 + 原因。"""
    try:
        import pypdf

        r = pypdf.PdfReader(str(path))
        txt = "\n".join((p.extract_text() or "") for p in r.pages)
        if len(txt.strip()) < 20:
            return txt, "NO_TEXT_LAYER"
        return txt, "OK"
    except Exception as e:  # noqa: BLE001
        return "", f"PDF_ERROR:{type(e).__name__}"


def is_admission_text(txt: str) -> bool:
    kws = ("插班", "入學", "入学", "招生", "叩門", "申請", "申请", "學位", "学位",
           "admission", "transfer", "application")
    return any(k in txt.lower() if k.isascii() else k in txt for k in kws)


def build_announcements(run_id_prefix: str = "extract", limit: int | None = None) -> dict:
    ex = get_extractor()
    stats = {
        "run_id": run_id_prefix + "_" + now_iso().replace(":", ""),
        "extractor": ex.name,
        "snapshots_scanned": 0,
        "announcements_created": 0,
        "pdf_snapshots": 0,
        "pdf_no_text": 0,
        "skipped_not_admission": 0,
        "extract_ok": 0,
        "extract_failed": 0,
        "field_stats": {},
        "archived_kept": True,
    }

    with session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO run_logs (run_id,stage,started_at,status) VALUES (?,?,?,?)",
            (stats["run_id"], "extract", now_iso(), "running"),
        )
        snaps = [
            dict(r)
            for r in conn.execute(
                # 只处理尚未建立公告的快照。
                # 原实现不排除已处理项，配 limit 使用时每次都从头取同一批，
                # 导致分批跑永远在原地打转（实测批批 scanned=150、剩余数不变）。
                """SELECT rs.*, sm.name_cn, sm.phone, sm.school_id
                   FROM raw_snapshots rs
                   JOIN school_master sm ON sm.school_id = rs.school_id
                   WHERE rs.snapshot_id NOT IN (
                       SELECT snapshot_id FROM announcements WHERE snapshot_id IS NOT NULL
                   )
                   AND rs.snapshot_id NOT IN (
                       SELECT snapshot_id FROM snapshot_skipped
                   )
                   ORDER BY rs.snapshot_id"""
            )
        ]
    if limit:
        snaps = snaps[:limit]

    for sn in snaps:
        stats["snapshots_scanned"] += 1
        path = Path(sn["storage_path"])
        if not path.exists():
            stats["extract_failed"] += 1
            continue

        mime = sn.get("mime") or ""
        if "pdf" in mime or path.suffix == ".pdf":
            stats["pdf_snapshots"] += 1
            txt, st = pdf_to_text(path)
            if st != "OK":
                stats["pdf_no_text"] += 1
                download_ok = True  # 抓到但无文字层：源有内容，抽取器受限
            else:
                download_ok = True
        else:
            html = path.read_text(encoding="utf-8", errors="ignore")
            txt = html_to_text(html)
            download_ok = True

        # 公告相关性门槛：必须命中插班/入学关键词，且不是纯导航页
        # 判定为非招生页后落标记，避免下一轮重复扫描同一批（否则分批跑会空转）
        def _mark_skip(reason: str):
            with session() as c2:
                c2.execute(
                    "INSERT OR IGNORE INTO snapshot_skipped (snapshot_id,reason,skipped_at) "
                    "VALUES (?,?,?)",
                    (sn["snapshot_id"], reason, now_iso()),
                )

        if not is_admission_text(txt):
            stats["skipped_not_admission"] += 1
            _mark_skip("NON_ADMISSION")
            continue
        # 过短页面（导航壳）不建公告
        if len(txt.strip()) < 200:
            stats.setdefault("skipped_too_short", 0)
            stats["skipped_too_short"] += 1
            _mark_skip("TOO_SHORT")
            continue

        # 建公告记录（同一 url+snapshot 幂等）
        with session() as conn:
            cur = conn.execute(
                """INSERT OR IGNORE INTO announcements
                   (school_id,source_url,snapshot_id,title,publish_date_raw,first_seen,
                    last_changed,lifecycle,is_attachment)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    sn["school_id"], sn["url"], sn["snapshot_id"],
                    (txt.split("\n")[0][:120] if txt else None),
                    sn.get("http_last_modified"),
                    now_iso(), now_iso(), "UNKNOWN",
                    1 if path.suffix == ".pdf" else 0,
                ),
            )
            ann_id = cur.lastrowid
            if not ann_id:
                row = conn.execute(
                    "SELECT ann_id FROM announcements WHERE school_id=? AND source_url=? AND snapshot_id=?",
                    (sn["school_id"], sn["url"], sn["snapshot_id"]),
                ).fetchone()
                ann_id = row["ann_id"] if row else None
        if not ann_id:
            continue
        stats["announcements_created"] += 1

        try:
            out = extract_and_store(
                ann_id, txt, url=sn["url"], edb_phone=sn.get("phone"),
                download_ok=download_ok, extractor=ex,
            )
            stats["extract_ok"] += 1
            for k, v in out["stats"].items():
                stats["field_stats"][k] = stats["field_stats"].get(k, 0) + v
            # 写 grade_scope 供查询
            with session() as conn:
                row = conn.execute(
                    "SELECT value_json FROM ann_fields WHERE ann_id=? AND field='grade' AND status='VALID'",
                    (ann_id,),
                ).fetchone()
                if row and row["value_json"]:
                    g = json.loads(row["value_json"])
                    gf, gt = (g.split("-", 1) + [None])[:2] if "-" in str(g) else (g, g)
                    conn.execute(
                        "INSERT INTO grade_scope (ann_id,grade_from,grade_to,grade_label) VALUES (?,?,?,?)",
                        (ann_id, gf, gt, str(g)),
                    )
                # 生命周期
                st = conn.execute(
                    "SELECT value_json FROM ann_fields WHERE ann_id=? AND field='announcement_status' AND status='VALID'",
                    (ann_id,),
                ).fetchone()
                if st and st["value_json"]:
                    conn.execute(
                        "UPDATE announcements SET lifecycle=? WHERE ann_id=?",
                        (json.loads(st["value_json"]), ann_id),
                    )
        except Exception as e:  # noqa: BLE001
            stats["extract_failed"] += 1
            with session() as conn:
                conn.execute(
                    "UPDATE run_logs SET error=? WHERE run_id=?",
                    (f"{type(e).__name__}:{e}", stats["run_id"]),
                )

    # 如实记录 LLM 健康度：若本批大量降级到规则，字段质量不可与纯 LLM 批次直接比较
    try:
        from .llm import LLMExtractor
        stats["llm_health"] = LLMExtractor.health()
    except Exception:  # noqa: BLE001
        stats["llm_health"] = None

    with session() as conn:
        conn.execute(
            "UPDATE run_logs SET finished_at=?, status=?, stats_json=? WHERE run_id=?",
            (now_iso(), "completed", json.dumps(stats, ensure_ascii=False), stats["run_id"]),
        )
    return stats


if __name__ == "__main__":
    import sys

    lim = int(sys.argv[1]) if len(sys.argv) > 1 else None
    print(json.dumps(build_announcements(limit=lim), ensure_ascii=False, indent=2))
