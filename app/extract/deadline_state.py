"""截止日期客观状态推导。

设计原则（与 application_status 严格分离）：
  application_status 回答"学校有没有说自己在收申请"——必须有原文用语支撑。
  deadline_state     回答"公告写的截止日期相对今天是过去还是未来"——纯日期运算。

为什么必须分开：
  "截止日还没到" ≠ "正在接受申请"。学校可能尚未开放、可能只接受特定年级、
  可能名额已满只是没写。把前者说成后者就是过度声称，触碰本项目红线。
  所以这里只给日期事实，不给申请结论。

四态：
  EXPIRED       截止日 < 今天，且差距超过宽限期（默认 0 天）
  OPEN_UNTIL    截止日 >= 今天
  NO_DATE       公告没写可解析的截止日
  NOT_APPLICABLE 非公告类页面（导航/FAQ/无关），日期不承载时效语义
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from ..db import session, now_iso

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _today() -> date:
    return date.today()


def classify_deadline(raw_json: str | None, page_type: str | None,
                      grace_days: int = 0) -> tuple[str, dict]:
    """返回 (state, evidence)。不做任何"是否在收申请"的判断。"""
    ev: dict = {}
    if page_type in {"NAVIGATION", "FAQ", "IRRELEVANT"}:
        return "NOT_APPLICABLE", {"reason": "非公告类页面，日期不承载申请时效"}

    if not raw_json:
        return "NO_DATE", {"reason": "公告未载明可解析的截止日期"}

    try:
        val = json.loads(raw_json)
    except Exception:
        return "NO_DATE", {"reason": "deadline 值非 JSON"}

    # 非日期标记值（OPEN_START / CLOSED 等）不参与推算
    if not isinstance(val, str) or not ISO_DATE.match(val):
        ev["marker"] = str(val)
        return "NO_DATE", {**ev, "reason": "deadline 为非日期标记值"}

    try:
        dl = datetime.strptime(val, "%Y-%m-%d").date()
    except ValueError:
        return "NO_DATE", {"reason": "日期无法解析"}

    delta = (dl - _today()).days
    ev.update({"deadline": val, "days_from_today": delta, "grace_days": grace_days})
    if delta < -grace_days:
        return "EXPIRED", {**ev, "reason": f"截止日已过 {abs(delta)} 天"}
    return "OPEN_UNTIL", {**ev, "reason": f"截止日尚余 {delta} 天（不代表已开放申请）"}


def run(grace_days: int = 0, apply: bool = True) -> dict:
    """为全部公告计算 deadline_state，写入 ann_classification.deadline_state。"""
    stats = {"scanned": 0, "EXPIRED": 0, "OPEN_UNTIL": 0,
             "NO_DATE": 0, "NOT_APPLICABLE": 0, "updated": 0}

    with session() as conn:
        # 列不存在则补（幂等）
        cols = {r[1] for r in conn.execute("PRAGMA table_info(ann_classification)")}
        if "deadline_state" not in cols:
            conn.execute("ALTER TABLE ann_classification ADD COLUMN deadline_state TEXT")
        if "deadline_evidence" not in cols:
            conn.execute("ALTER TABLE ann_classification ADD COLUMN deadline_evidence TEXT")

        rows = [dict(r) for r in conn.execute("""
            SELECT ac.ann_id, ac.page_type, ac.application_status,
                   (SELECT f.value_json FROM ann_fields f
                    WHERE f.ann_id=ac.ann_id AND f.field='deadline' AND f.status='VALID'
                    LIMIT 1) AS dl
            FROM ann_classification ac
        """)]
        stats["scanned"] = len(rows)

        for r in rows:
            st, ev = classify_deadline(r["dl"], r["page_type"], grace_days)
            stats[st] = stats.get(st, 0) + 1
            if apply:
                conn.execute(
                    "UPDATE ann_classification SET deadline_state=?, deadline_evidence=? "
                    "WHERE ann_id=?", (st, json.dumps(ev, ensure_ascii=False), r["ann_id"]))
                stats["updated"] += 1
        conn.execute("INSERT OR REPLACE INTO run_logs (run_id,stage,started_at,status) VALUES (?,?,?,?)",
                     ("deadline_state_" + now_iso(), "deadline_state", now_iso(), "completed"))
    return stats


if __name__ == "__main__":
    import json as _j, sys
    dry = "--dry-run" in sys.argv
    print(_j.dumps(run(apply=not dry), ensure_ascii=False, indent=2))
