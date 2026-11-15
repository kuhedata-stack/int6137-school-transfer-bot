"""P1 — 规模化验证流水线（分批，带硬门禁）。

执行纪律（对应 P1 要求）：
1. 每所学校必须先过 identity + compliance，才允许抓取（顺序硬编码，不是约定）。
2. Cloudflare / captcha / 登录限制一律不绕过：判定为 blocked 即跳过，记原因。
3. 速率限制 + 超时 + 退避 + 失败熔断：同一学校连续失败 2 次即本轮熔断。
4. 全量写 crawl_log（学校/来源/状态/耗时/失败原因），不静默跳过。
5. 统计 PDF-only、二跳附件、公告重复、历史学年混杂、域名错配。
6. 抽取只用 hybrid；状态字段不得因 LLM 输出就确认"有空位"。

用法：
  python3 -m app.pipeline.batch --target 30 --tag b30
  python3 -m app.pipeline.batch --target 50 --tag b50
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path

from ..db import now_iso, session
from ..identity.verify import verify_batch
from ..compliance.gate import evaluate_batch
from ..monitor.crawler import monitor_school, get_targets

ROOT = Path(__file__).resolve().parent.parent.parent


def pick_candidates(need: int, level_mix: bool = True) -> list[dict]:
    """从未评估候选中挑 need 所，中小学尽量各半。"""
    with session() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT sm.* FROM school_master sm
               WHERE sm.in_crawl_pool=1
                 AND sm.school_id NOT IN (SELECT school_id FROM school_identity)
               ORDER BY sm.school_id""")]
        # 已可抓取的学校不再重复取（避免"还缺 N 所"时反复取回同一批）
        ready = {r["school_id"] for r in conn.execute(
            """SELECT sm.school_id FROM school_master sm
               JOIN school_identity si ON si.id=(SELECT MAX(id) FROM school_identity WHERE school_id=sm.school_id)
               JOIN compliance_policy cp ON cp.id=(SELECT MAX(id) FROM compliance_policy WHERE school_id=sm.school_id)
               WHERE si.verdict='active' AND cp.crawl_allowed=1""")}
        rows = [r for r in rows if r["school_id"] not in ready]
    if not level_mix:
        return rows[:need]
    pri = [r for r in rows if r["level"] == "PRIMARY"]
    sec = [r for r in rows if r["level"] == "SECONDARY"]
    out = []
    i = j = 0
    while len(out) < need and (i < len(pri) or j < len(sec)):
        if i < len(pri):
            out.append(pri[i]); i += 1
        if len(out) < need and j < len(sec):
            out.append(sec[j]); j += 1
    return out


def stage_evaluate(cands: list[dict], run_id: str) -> dict:
    """阶段一：身份校验 + 合规审查。不抓取任何内容。"""
    stats = {"evaluated": 0, "identity_active": 0, "identity_quarantine": 0,
             "crawl_allowed": 0, "blocked": 0, "block_reasons": {},
             "identity_reasons": {}, "errors": [], "blocked_schools": []}

    # 必须走 verify_batch(store=True) 才会落库！单校版 verify_school 明确不写库，
    # 早先用它导致 18 所评估完就丢失、池子永远是 12 所。这是本轮真实 bug。
    idents = verify_batch(cands, store=True)
    id_map = {d["school_id"]: d for d in idents}
    for d in idents:
        stats["evaluated"] += 1
        if d["verdict"] == "active":
            stats["identity_active"] += 1
        else:
            stats["identity_quarantine"] += 1
            stats["blocked_schools"].append({
                "school_id": d["school_id"], "stage": "identity",
                "verdict": d["verdict"], "reason": d.get("reason")})
        reason = (d.get("reason") or "unknown").split(":")[0]
        stats["identity_reasons"][reason] = stats["identity_reasons"].get(reason, 0) + 1

    # 合规只对身份 active 的学校做（顺序不可颠倒）
    active = [c for c in cands if id_map.get(c["school_id"], {}).get("verdict") == "active"]
    comps = evaluate_batch(active, store=True) if active else []
    for c in comps:
        if c.get("crawl_allowed"):
            stats["crawl_allowed"] += 1
        else:
            stats["blocked"] += 1
            b = (c.get("blocker") or "unknown").split(":")[0]
            stats["block_reasons"][b] = stats["block_reasons"].get(b, 0) + 1
            stats["blocked_schools"].append({
                "school_id": c["school_id"], "stage": "compliance",
                "tier": c.get("tier"), "blocker": c.get("blocker")})
    return stats


def stage_monitor(limit: int | None, run_id: str) -> dict:
    """阶段二：仅抓取已通过门禁的学校。"""
    return monitor_school_batch(limit=limit, run_id=run_id)


def monitor_school_batch(limit: int | None, run_id: str, tag: str | None = None) -> dict:
    from ..monitor.crawler import run_monitor

    # 续跑：同 tag 的历次 run 已抓成功的学校不再重复抓（幂等性）。
    # 实测一次 100 所批次被外层 timeout 打断在 84 所，若无续跑能力只能从头再来。
    done: list[int] = []
    if tag:
        with session() as conn:
            done = [r["school_id"] for r in conn.execute(
                """SELECT DISTINCT school_id FROM crawl_log
                   WHERE run_id LIKE ? AND outcome LIKE 'ok%'""",
                (f"p1_{tag}_%",))]
            # 同时排除别的批次已抓过的（避免跨批重复）
            done += [r["school_id"] for r in conn.execute(
                "SELECT DISTINCT school_id FROM crawl_log WHERE outcome LIKE 'ok%'")]
    return run_monitor(limit=limit, run_id=run_id, force=True, skip_schools=set(done))


def analyze_quality(run_id: str) -> dict:
    """按统一口径统计本批次数据质量。"""
    with session() as conn:
        # 本批次涉及学校
        sids = [r["school_id"] for r in conn.execute(
            "SELECT DISTINCT school_id FROM crawl_log WHERE run_id=?", (run_id,))]

        q = {
            "run_id": run_id,
            "schools_in_batch": len(sids),
            "announcements": 0, "pdf_only": 0, "second_hop": 0,
            "dup_announcements": 0, "historical_year_mixed": 0,
            "domain_mismatch": 0,
            "field_stats": {}, "extractor_stats": {},
            "status_distribution": {},
        }
        if not sids:
            return q
        ph = ",".join("?" * len(sids))
        q["announcements"] = conn.execute(
            f"SELECT COUNT(*) c FROM announcements WHERE school_id IN ({ph})", sids).fetchone()["c"]

        # PDF-only：该学校只有 pdf 快照
        for sid in sids:
            total = conn.execute(
                "SELECT COUNT(*) c FROM raw_snapshots WHERE school_id=?", (sid,)).fetchone()["c"]
            pdfs = conn.execute(
                "SELECT COUNT(*) c FROM raw_snapshots WHERE school_id=? AND (mime LIKE '%pdf%' OR storage_path LIKE '%.pdf')",
                (sid,)).fetchone()["c"]
            if total and total == pdfs:
                q["pdf_only"] += 1

        # 二跳附件：announcement.is_attachment=1
        q["second_hop"] = conn.execute(
            f"SELECT COUNT(*) c FROM announcements WHERE school_id IN ({ph}) AND is_attachment=1",
            sids).fetchone()["c"]

        # 公告重复：同校同 title 多条
        dup = conn.execute(
            f"""SELECT COUNT(*) c FROM (
                 SELECT school_id, title, COUNT(*) n FROM announcements
                 WHERE school_id IN ({ph}) AND title IS NOT NULL
                 GROUP BY school_id, title HAVING n > 1)""", sids).fetchone()["c"]
        q["dup_announcements"] = dup

        # 历史学年混杂：同一条公告里出现多个不同学年
        hist = conn.execute(
            f"""SELECT COUNT(*) c FROM ann_fields
                WHERE field='school_year' AND ann_id IN
                  (SELECT ann_id FROM announcements WHERE school_id IN ({ph}))
                  AND (note LIKE '%多个学年%' OR status='CONFLICT')""", sids).fetchone()["c"]
        q["historical_year_mixed"] = hist

        # 域名错配：identity 非 active 但仍在抓取池（应为 0）
        q["domain_mismatch"] = conn.execute(
            f"""SELECT COUNT(DISTINCT sm.school_id) c FROM school_master sm
                JOIN school_identity si ON si.id=(SELECT MAX(id) FROM school_identity WHERE school_id=sm.school_id)
                JOIN crawl_log cl ON cl.school_id=sm.school_id AND cl.run_id=?
                WHERE si.verdict != 'active'""", (run_id,)).fetchone()["c"]

        # 字段质量
        for r in conn.execute(
            f"""SELECT af.status, COUNT(*) n FROM ann_fields af
                WHERE af.ann_id IN (SELECT ann_id FROM announcements WHERE school_id IN ({ph}))
                GROUP BY af.status""", sids):
            q["field_stats"][r["status"]] = r["n"]

        for r in conn.execute(
            f"""SELECT af.extractor, COUNT(*) n FROM ann_fields af
                WHERE af.ann_id IN (SELECT ann_id FROM announcements WHERE school_id IN ({ph}))
                GROUP BY af.extractor""", sids):
            q["extractor_stats"][r["extractor"] or "unknown"] = r["n"]

        for r in conn.execute(
            f"""SELECT lifecycle, COUNT(*) n FROM announcements
                WHERE school_id IN ({ph}) GROUP BY lifecycle""", sids):
            q["status_distribution"][r["lifecycle"] or "NULL"] = r["n"]

        # 抓取表现
        # outcome 实际取值是 ok_new / ok_unchanged / failed，早先只认 'ok'
        # 导致 73 次成功被抓取被统计成 73 次失败。口径必须按真实枚举统计。
        crow = conn.execute(
            """SELECT COUNT(*) n,
                      SUM(CASE WHEN outcome LIKE 'ok%' THEN 1 ELSE 0 END) ok,
                      SUM(CASE WHEN outcome NOT LIKE 'ok%' THEN 1 ELSE 0 END) bad,
                      AVG(elapsed_ms) avg_ms
               FROM crawl_log WHERE run_id=?""", (run_id,)).fetchone()
        q["crawl"] = {"total": crow["n"] or 0, "ok": crow["ok"] or 0,
                      "failed": crow["bad"] or 0,
                      "avg_ms": round(crow["avg_ms"], 1) if crow["avg_ms"] else None}
        els = [r["elapsed_ms"] for r in conn.execute(
            "SELECT elapsed_ms FROM crawl_log WHERE run_id=? AND elapsed_ms IS NOT NULL ORDER BY elapsed_ms",
            (run_id,))]
        if els:
            q["crawl"]["p50_ms"] = els[len(els) // 2]
            q["crawl"]["p95_ms"] = els[min(len(els) - 1, int(len(els) * 0.95))]

        q["failures"] = [dict(r) for r in conn.execute(
            """SELECT school_id,url,http_status,outcome,failure_reason,elapsed_ms
               FROM crawl_log WHERE run_id=? AND outcome NOT LIKE 'ok%'""", (run_id,))]
        q["outcome_dist"] = {r["outcome"]: r["n"] for r in conn.execute(
            "SELECT outcome,COUNT(*) n FROM crawl_log WHERE run_id=? GROUP BY outcome", (run_id,))}
    return q


def run_batch(target: int, tag: str) -> dict:
    run_id = f"p1_{tag}_{now_iso().replace(':', '').replace('-', '')}"
    print(f"=== {run_id} 目标 {target} 所 ===")

    with session() as conn:
        conn.execute("INSERT OR REPLACE INTO run_logs (run_id,stage,started_at,status) VALUES (?,?,?,?)",
                     (run_id, f"batch_{tag}", now_iso(), "running"))

    already = len(get_targets_raw())
    need = max(0, target - already)
    print(f"已有可抓取学校 {already} 所，还需新增 {need} 所")

    # 分批补足：被身份/合规拒绝的学校不占名额，必须继续往前取，
    # 直到可抓取总数达到 target 或候选耗尽。单次评估量上限 25，避免一次打太多站。
    ev_total = {"evaluated": 0, "identity_active": 0, "identity_quarantine": 0,
                "crawl_allowed": 0, "blocked": 0, "block_reasons": {},
                "identity_reasons": {}, "errors": [], "blocked_schools": []}
    rounds = 0
    while len(get_targets_raw()) < target and rounds < 12:
        rounds += 1
        deficit = target - len(get_targets_raw())
        cands = pick_candidates(min(25, max(deficit * 2, deficit)))
        if not cands:
            print("  候选耗尽，停止补充")
            break
        print(f"  第 {rounds} 轮：取候选 {len(cands)} 所（还缺 {deficit} 所）")
        ev = stage_evaluate(cands, run_id)
        for k in ("evaluated", "identity_active", "identity_quarantine", "crawl_allowed", "blocked"):
            ev_total[k] += ev[k]
        for k in ("block_reasons", "identity_reasons"):
            for kk, vv in ev[k].items():
                ev_total[k].setdefault(kk, 0)
                ev_total[k][kk] += vv
        ev_total["errors"] += ev["errors"]
        ev_total["blocked_schools"] += ev["blocked_schools"]
        print(f"    active {ev['identity_active']}，允许抓取 {ev['crawl_allowed']}，"
              f"被拒 {ev['blocked']} {ev['block_reasons']}")
    ev = ev_total
    print(f"  评估合计 {ev['evaluated']}，active {ev['identity_active']}，隔离 {ev['identity_quarantine']}")
    print(f"  允许抓取 {ev['crawl_allowed']}，被拒 {ev['blocked']}，原因 {ev['block_reasons']}")
    print(f"  当前可抓取池 {len(get_targets_raw())} 所")

    print("开始抓取已通过门禁的学校…")
    mon = monitor_school_batch(limit=target, run_id=run_id, tag=tag)
    print(f"  目标 {mon.get('targets')}，成功 {mon.get('schools_ok')}，失败 {mon.get('schools_failed')}，"
          f"页面 {mon.get('pages_fetched')}")

    q = analyze_quality(run_id)
    out = {"run_id": run_id, "target": target, "tag": tag,
           "evaluation": ev, "monitor": mon, "quality": q}
    p = ROOT / "data" / f"p1_{tag}.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    with session() as conn:
        conn.execute("UPDATE run_logs SET finished_at=?,status=?,stats_json=? WHERE run_id=?",
                     (now_iso(), "completed", json.dumps({"monitor": mon, "eval": ev}, ensure_ascii=False), run_id))
    print(f"\n批次结果写入 {p}")
    return out


def get_targets_raw() -> list[dict]:
    with session() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT sm.school_id FROM school_master sm
               JOIN school_identity si ON si.id=(SELECT MAX(id) FROM school_identity WHERE school_id=sm.school_id)
               JOIN compliance_policy cp ON cp.id=(SELECT MAX(id) FROM compliance_policy WHERE school_id=sm.school_id)
               WHERE si.verdict='active' AND cp.crawl_allowed=1
               GROUP BY sm.school_id""")]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, required=True)
    ap.add_argument("--tag", type=str, required=True)
    a = ap.parse_args()
    run_batch(a.target, a.tag)
