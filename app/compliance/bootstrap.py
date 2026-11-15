"""M3b — 批量落地身份校验 + 合规门禁到数据库，并选出 MVP 学校池。

任何步骤失败都不静默：失败写 crawl_log/run_logs 并带原因码。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

from ..db import now_iso, session
from ..identity.verify import verify_batch, verify_school, load_candidates
from ..compliance.gate import evaluate_batch, load_tos_from_phase1

MVP_NAMES = [
    "拔萃男書院",
    "喇沙小學",
    "瑪利曼小學",
    "聖保羅男女中學",
    "香港華仁書院",
    "英皇書院",
    "嘉諾撒聖瑪利書院",
    "保良局蔡繼有學校",
    "滙基書院(東九龍)",
    "中華基金中學",
]


def run(names: list[str] | None = None, run_id: str | None = None) -> dict:
    run_id = run_id or "mvp_scaffold_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    names = names or MVP_NAMES

    with session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO run_logs (run_id,stage,started_at,status) VALUES (?,?,?,?)",
            (run_id, "identity+compliance", now_iso(), "running"),
        )

    schools = load_candidates(names=names)
    # 去重（同名多级记录只做一次）
    seen, uniq = set(), []
    for s in schools:
        if s["school_id"] in seen:
            continue
        seen.add(s["school_id"])
        uniq.append(s)

    id_results = verify_batch(uniq, store=True)
    tos = load_tos_from_phase1()
    comp_results = evaluate_batch(uniq, store=True, tos_lookup=tos)

    summary = {
        "run_id": run_id,
        "schools_evaluated": len(uniq),
        "identity_active": sum(1 for r in id_results if r["verdict"] == "active"),
        "identity_quarantine": sum(1 for r in id_results if r["verdict"] != "active"),
        "crawl_allowed": sum(1 for r in comp_results if r["crawl_allowed"] == 1),
        "crawl_blocked": sum(1 for r in comp_results if r["crawl_allowed"] == 0),
        "tiers": {},
        "blockers": {},
    }
    for r in comp_results:
        summary["tiers"][r["tier"]] = summary["tiers"].get(r["tier"], 0) + 1
        if r.get("blocker"):
            summary["blockers"][r["blocker"]] = summary["blockers"].get(r["blocker"], 0) + 1

    with session() as conn:
        conn.execute(
            "UPDATE run_logs SET finished_at=?, status=?, stats_json=? WHERE run_id=?",
            (now_iso(), "completed", json.dumps(summary, ensure_ascii=False), run_id),
        )
    return summary


if __name__ == "__main__":
    names = sys.argv[1:] or None
    print(json.dumps(run(names), ensure_ascii=False, indent=2))
