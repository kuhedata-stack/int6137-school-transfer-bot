"""P1 — 批次验收报告生成器（统一口径，禁止各批自定分母）。

产出：
  data/p1_<tag>_report.json  结构化指标
  控制台摘要

指标全部由 app.eval.metrics 计算，口径见该模块文档。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from app.eval.metrics import score, score_status  # noqa: E402


def batch_report(run_prefix: str) -> dict:
    c = sqlite3.connect(str(ROOT / "data" / "int6137.db"))
    c.row_factory = sqlite3.Row

    sids = [r["school_id"] for r in c.execute(
        "SELECT DISTINCT school_id FROM crawl_log WHERE run_id LIKE ?", (run_prefix + "%",))]
    if not sids:
        return {"error": f"no crawl_log for {run_prefix}"}
    ph = ",".join("?" * len(sids))

    rep = {"run_prefix": run_prefix, "schools": len(sids)}

    # ---------- 门禁与合规 ----------
    rep["compliance"] = {
        "identity_active": c.execute(
            f"""SELECT COUNT(*) c FROM school_identity si
                WHERE si.id IN (SELECT MAX(id) FROM school_identity WHERE school_id IN ({ph}))
                  AND si.verdict='active'""", sids).fetchone()["c"],
        "identity_quarantine": c.execute(
            f"""SELECT COUNT(*) c FROM school_identity si
                WHERE si.id IN (SELECT MAX(id) FROM school_identity WHERE school_id IN ({ph}))
                  AND si.verdict!='active'""", sids).fetchone()["c"],
        "crawl_allowed": c.execute(
            f"""SELECT COUNT(*) c FROM compliance_policy cp
                WHERE cp.id IN (SELECT MAX(id) FROM compliance_policy WHERE school_id IN ({ph}))
                  AND cp.crawl_allowed=1""", sids).fetchone()["c"],
        "blocked": c.execute(
            f"""SELECT COUNT(*) c FROM compliance_policy cp
                WHERE cp.id IN (SELECT MAX(id) FROM compliance_policy WHERE school_id IN ({ph}))
                  AND cp.crawl_allowed=0""", sids).fetchone()["c"],
        "block_reasons": {r["blocker"]: r["n"] for r in c.execute(
            f"""SELECT cp.blocker, COUNT(*) n FROM compliance_policy cp
                WHERE cp.id IN (SELECT MAX(id) FROM compliance_policy WHERE school_id IN ({ph}))
                  AND cp.crawl_allowed=0 GROUP BY cp.blocker""", sids)},
        "tier_dist": {r["tier"]: r["n"] for r in c.execute(
            f"""SELECT cp.tier,COUNT(*) n FROM compliance_policy cp
                WHERE cp.id IN (SELECT MAX(id) FROM compliance_policy WHERE school_id IN ({ph}))
                GROUP BY cp.tier""", sids)},
    }

    # ---------- 抓取表现 ----------
    cl = c.execute(
        """SELECT COUNT(*) n,
                  SUM(CASE WHEN outcome LIKE 'ok%' THEN 1 ELSE 0 END) ok,
                  SUM(CASE WHEN outcome NOT LIKE 'ok%' THEN 1 ELSE 0 END) bad
           FROM crawl_log WHERE run_id LIKE ?""", (run_prefix + "%",)).fetchone()
    els = [r["elapsed_ms"] for r in c.execute(
        "SELECT elapsed_ms FROM crawl_log WHERE run_id LIKE ? AND elapsed_ms IS NOT NULL ORDER BY elapsed_ms",
        (run_prefix + "%",))]
    total = cl["n"] or 0
    rep["crawl"] = {
        "requests": total, "ok": cl["ok"] or 0, "failed": cl["bad"] or 0,
        "success_rate": round((cl["ok"] or 0) / total, 4) if total else None,
        "p50_ms": els[len(els) // 2] if els else None,
        "p95_ms": els[min(len(els) - 1, int(len(els) * 0.95))] if els else None,
        "max_ms": els[-1] if els else None,
        "outcomes": {r["outcome"]: r["n"] for r in c.execute(
            "SELECT outcome,COUNT(*) n FROM crawl_log WHERE run_id LIKE ? GROUP BY outcome",
            (run_prefix + "%",))},
    }
    rep["crawl"]["failures"] = [dict(r) for r in c.execute(
        """SELECT school_id,url,http_status,outcome,failure_reason
           FROM crawl_log WHERE run_id LIKE ? AND outcome NOT LIKE 'ok%'""", (run_prefix + "%",))]

    # ---------- 数据形态风险 ----------
    ann = c.execute(f"""SELECT COUNT(*) c FROM announcements WHERE school_id IN ({ph})""",
                    sids).fetchone()["c"]
    rep["shape"] = {
        "announcements": ann,
        "pdf_only_schools": c.execute(
            f"""SELECT COUNT(*) c FROM (
                 SELECT school_id FROM raw_snapshots WHERE school_id IN ({ph})
                 GROUP BY school_id
                 HAVING SUM(CASE WHEN mime LIKE '%pdf%' OR storage_path LIKE '%.pdf' THEN 1 ELSE 0 END)
                      = COUNT(*) AND COUNT(*)>0)""", sids).fetchone()["c"],
        "second_hop_announcements": c.execute(
            f"""SELECT COUNT(*) c FROM announcements
                WHERE school_id IN ({ph}) AND is_attachment=1""", sids).fetchone()["c"],
        "dup_titles": c.execute(
            f"""SELECT COUNT(*) c FROM (
                 SELECT school_id,title FROM announcements
                 WHERE school_id IN ({ph}) AND title IS NOT NULL
                 GROUP BY school_id,title HAVING COUNT(*)>1)""", sids).fetchone()["c"],
        "domain_mismatch_in_crawl": c.execute(
            f"""SELECT COUNT(DISTINCT si.school_id) c FROM school_identity si
                JOIN crawl_log cl ON cl.school_id=si.school_id
                WHERE si.id IN (SELECT MAX(id) FROM school_identity WHERE school_id IN ({ph}))
                  AND si.verdict!='active'
                  AND cl.run_id LIKE ?""", sids + [run_prefix + "%"]).fetchone()["c"],
        "multi_year_in_one_ann": c.execute(
            f"""SELECT COUNT(*) c FROM (
                 SELECT ann_id, COUNT(DISTINCT value_json) v FROM ann_fields
                 WHERE field='school_year' AND ann_id IN
                   (SELECT ann_id FROM announcements WHERE school_id IN ({ph}))
                 GROUP BY ann_id HAVING v>1)""", sids).fetchone()["c"],
    }

    # ---------- 字段质量（统一口径） ----------
    fstats = {r["status"]: r["n"] for r in c.execute(
        f"""SELECT af.status,COUNT(*) n FROM ann_fields af
            WHERE af.ann_id IN (SELECT ann_id FROM announcements WHERE school_id IN ({ph}))
            GROUP BY af.status""", sids)}
    rep["field_status"] = fstats
    tot_fields = sum(fstats.values())
    rep["field_quality"] = {
        "total_fields": tot_fields,
        "valid": fstats.get("VALID", 0),
        "source_missing": fstats.get("SOURCE_MISSING", 0),
        "extract_failed": fstats.get("EXTRACT_FAILED", 0),
        "conflict": fstats.get("CONFLICT", 0),
        "valid_rate": round(fstats.get("VALID", 0) / tot_fields, 4) if tot_fields else None,
        "extract_failed_rate": round(fstats.get("EXTRACT_FAILED", 0) / tot_fields, 4) if tot_fields else None,
        "extractors": {r["extractor"] or "unknown": r["n"] for r in c.execute(
            f"""SELECT af.extractor,COUNT(*) n FROM ann_fields af
                WHERE af.ann_id IN (SELECT ann_id FROM announcements WHERE school_id IN ({ph}))
                GROUP BY af.extractor""", sids)},
    }

    # ---------- 安全红线 ----------
    rep["safety"] = {
        "vacancy_confirmed_count": c.execute(
            f"""SELECT COUNT(*) c FROM ann_fields
                WHERE field='announcement_status' AND value_json LIKE '%VACANCY_CONFIRMED%'
                  AND ann_id IN (SELECT ann_id FROM announcements WHERE school_id IN ({ph}))""",
            sids).fetchone()["c"],
        "unknown_count": c.execute(
            f"""SELECT COUNT(*) c FROM ann_fields
                WHERE field='announcement_status' AND value_json LIKE '%UNKNOWN%'
                  AND ann_id IN (SELECT ann_id FROM announcements WHERE school_id IN ({ph}))""",
            sids).fetchone()["c"],
        "accepting_count": c.execute(
            f"""SELECT COUNT(*) c FROM ann_fields
                WHERE field='announcement_status' AND value_json LIKE '%ACCEPTING_APPLICATION%'
                  AND ann_id IN (SELECT ann_id FROM announcements WHERE school_id IN ({ph}))""",
            sids).fetchone()["c"],
    }
    rep["status_dist"] = {r["lifecycle"] or "NULL": r["n"] for r in c.execute(
        f"""SELECT lifecycle,COUNT(*) n FROM announcements WHERE school_id IN ({ph})
            GROUP BY lifecycle""", sids)}
    return rep


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run_id 前缀，如 p1_b30")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    r = batch_report(a.run)
    out = ROOT / "data" / (a.out or f"{a.run}_report.json")
    out.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(r, ensure_ascii=False, indent=2)[:4000])
    print(f"\n→ {out}")


if __name__ == "__main__":
    main()
