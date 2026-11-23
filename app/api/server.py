"""M6 — 结构化查询层 + API。

铁律在输出层的体现：
- 字段 status != VALID 时，返回明确状态码与说明，绝不返回 None 冒充"没有"，
  也绝不返回猜测值。
- 状态语义严格区分：ACCEPTING_APPLICATION != VACANCY_CONFIRMED。
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from ..db import session
from ..extract.llm import extractor_status

app = FastAPI(title="INT6137 香港中小学插班信息查询 API", version="0.1")

from pathlib import Path as _P
DEMO = _P(__file__).resolve().parent.parent.parent / "web" / "demo.html"


@app.get("/")
def index():
    return FileResponse(DEMO)

STATUS_LABELS = {
    "ACCEPTING_APPLICATION": "正在接受申请（未确认是否有空缺学位）",
    "VACANCY_CONFIRMED": "官方确认有空缺学位",
    "NO_OFFICIAL_CONFIRMATION": "提及招生，但官方未确认是否有空缺",
    "CLOSED": "已截止",
    "UNKNOWN": "无法判定",
}
FIELD_STATUS_LABELS = {
    "VALID": "已取到（有原文依据）",
    "SOURCE_MISSING": "官方页面未载明",
    "EXTRACT_FAILED": "页面有但抽取失败",
    "CONFLICT": "多来源冲突，待人工复核",
    "UNEXTRACTED": "抽取器未可用",
}


def _school_row(r) -> dict:
    return {
        "school_id": r["school_id"],
        "edb_school_no": r["edb_school_no"],
        "name_cn": r["name_cn"],
        "name_en": r["name_en"],
        "level": r["level"],
        "district": r["district_en"],
        "district_cn": r["district_cn"],
        "finance_type": r["finance_type"],
        "address": r["address_cn"],
        "phone": r["phone"],
        "website": r["website_norm"],
        "identity_verdict": r["verdict"] if "verdict" in r.keys() else None,
        "tier": r["tier"] if "tier" in r.keys() else None,
        "crawl_allowed": r["crawl_allowed"] if "crawl_allowed" in r.keys() else None,
        "blocker": r["blocker"] if "blocker" in r.keys() else None,
    }


@app.get("/health")
def health():
    with session() as conn:
        n_school = conn.execute("SELECT COUNT(*) c FROM school_master").fetchone()["c"]
        n_ann = conn.execute("SELECT COUNT(*) c FROM announcements").fetchone()["c"]
        n_fields = conn.execute("SELECT COUNT(*) c FROM ann_fields").fetchone()["c"]
        n_crawl = conn.execute("SELECT COUNT(*) c FROM crawl_log").fetchone()["c"]
    return {
        "status": "ok",
        "schools": n_school,
        "announcements": n_ann,
        "fields": n_fields,
        "crawl_records": n_crawl,
        "extractor": extractor_status(),
    }


@app.get("/schools")
def list_schools(
    district: str | None = None,
    level: str | None = None,
    q: str | None = None,
    crawl_allowed: bool | None = None,
    limit: int = Query(50, le=500),
    offset: int = 0,
):
    sql = """
    SELECT sm.*, si.verdict, cp.tier, cp.crawl_allowed, cp.blocker
    FROM school_master sm
    LEFT JOIN school_identity si ON si.id=(SELECT MAX(id) FROM school_identity WHERE school_id=sm.school_id)
    LEFT JOIN compliance_policy cp ON cp.id=(SELECT MAX(id) FROM compliance_policy WHERE school_id=sm.school_id)
    WHERE 1=1
    """
    params: list[Any] = []
    if district:
        sql += " AND (sm.district_en LIKE ? OR sm.district_cn LIKE ?)"
        params += [f"%{district}%", f"%{district}%"]
    if level:
        sql += " AND sm.level = ?"
        params.append(level.upper())
    if q:
        sql += " AND (sm.name_cn LIKE ? OR sm.name_en LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    if crawl_allowed is not None:
        sql += " AND cp.crawl_allowed = ?"
        params.append(1 if crawl_allowed else 0)
    sql += " ORDER BY sm.school_id LIMIT ? OFFSET ?"
    params += [limit, offset]
    with session() as conn:
        rows = [_school_row(r) for r in conn.execute(sql, params)]
        total = conn.execute("SELECT COUNT(*) c FROM school_master").fetchone()["c"]
    return {"total_in_master": total, "returned": len(rows), "schools": rows}


@app.get("/schools/{school_id}")
def get_school(school_id: int):
    with session() as conn:
        r = conn.execute(
            """SELECT sm.*, si.verdict, si.match_score, si.reason,
                      cp.tier, cp.crawl_allowed, cp.blocker, cp.robots_status,
                      cp.tos_grade, cp.anti_bot
               FROM school_master sm
               LEFT JOIN school_identity si ON si.id=(SELECT MAX(id) FROM school_identity WHERE school_id=sm.school_id)
               LEFT JOIN compliance_policy cp ON cp.id=(SELECT MAX(id) FROM compliance_policy WHERE school_id=sm.school_id)
               WHERE sm.school_id=?""",
            (school_id,),
        ).fetchone()
        if not r:
            raise HTTPException(404, "school not found")
        out = _school_row(r)
        out["identity_reason"] = r["reason"]
        out["match_score"] = r["match_score"]
        out["robots_status"] = r["robots_status"]
        out["tos_grade"] = r["tos_grade"]
        out["anti_bot"] = r["anti_bot"]
        anns = [
            dict(a)
            for a in conn.execute(
                "SELECT ann_id,source_url,title,lifecycle,first_seen FROM announcements WHERE school_id=?",
                (school_id,),
            )
        ]
    out["announcements"] = anns
    return out


def _render_fields(conn, ann_id: int) -> dict:
    """把 ann_fields 渲染为"带状态"的结构，缺失字段显式说明。"""
    rows = {r["field"]: dict(r) for r in conn.execute(
        "SELECT * FROM ann_fields WHERE ann_id=?", (ann_id,))}
    out = {}
    for f, r in rows.items():
        slot = {
            "status": r["status"],
            "status_label": FIELD_STATUS_LABELS.get(r["status"], r["status"]),
            "extractor": r["extractor"],
            "certainty": r["certainty"],
        }
        if r["status"] == "VALID":
            slot["value"] = json.loads(r["value_json"]) if r["value_json"] else None
            slot["source_span"] = r["source_span"]
            slot["raw_value"] = r["raw_value"]
        else:
            # 关键：不返回猜测值，只返回状态说明
            slot["value"] = None
            slot["note"] = r["note"]
        out[f] = slot
    return out


@app.get("/announcements")
def list_announcements(
    school_id: int | None = None,
    district: str | None = None,
    level: str | None = None,
    grade: str | None = None,
    status: str | None = None,
    limit: int = Query(50, le=500),
):
    sql = """
    SELECT a.*, sm.name_cn, sm.name_en, sm.district_en, sm.level AS school_level,
           sm.phone AS edb_phone
    FROM announcements a JOIN school_master sm ON sm.school_id=a.school_id
    WHERE 1=1
    """
    params: list[Any] = []
    if school_id:
        sql += " AND a.school_id=?"
        params.append(school_id)
    if district:
        sql += " AND (sm.district_en LIKE ? OR sm.district_cn LIKE ?)"
        params += [f"%{district}%", f"%{district}%"]
    if level:
        sql += " AND sm.level=?"
        params.append(level.upper())
    if grade:
        sql += " AND a.ann_id IN (SELECT ann_id FROM grade_scope WHERE grade_label LIKE ? OR grade_from=? OR grade_to=?)"
        params += [f"%{grade}%", grade.upper(), grade.upper()]
    if status:
        sql += " AND a.lifecycle=?"
        params.append(status)
    sql += " ORDER BY a.ann_id DESC LIMIT ?"
    params.append(limit)

    with session() as conn:
        rows = [dict(r) for r in conn.execute(sql, params)]
        for r in rows:
            r["fields"] = _render_fields(conn, r["ann_id"])
    return {"count": len(rows), "announcements": rows}


@app.get("/announcements/{ann_id}")
def get_announcement(ann_id: int):
    with session() as conn:
        r = conn.execute(
            """SELECT a.*, sm.name_cn, sm.name_en, sm.district_en, sm.level AS school_level,
                      sm.phone AS edb_phone, sm.website_norm
               FROM announcements a JOIN school_master sm ON sm.school_id=a.school_id
               WHERE a.ann_id=?""",
            (ann_id,),
        ).fetchone()
        if not r:
            raise HTTPException(404, "announcement not found")
        out = dict(r)
        out["fields"] = _render_fields(conn, ann_id)
        out["status_label"] = STATUS_LABELS.get(out.get("lifecycle"), out.get("lifecycle"))
        conf = [dict(c) for c in conn.execute(
            "SELECT field,candidate_a,candidate_b,resolver,resolved_value FROM field_conflicts WHERE ann_id=?",
            (ann_id,))]
        out["conflicts"] = conf
    return out


@app.get("/query")
def structured_query(
    district: str | None = None,
    level: str | None = None,
    grade: str | None = None,
    school: str | None = None,
):
    """家长按地区/学校/学段/年级查询（结构化，不含自然语言）。"""
    sql = """
    SELECT DISTINCT a.ann_id, sm.name_cn, sm.district_cn, sm.level, a.lifecycle, a.source_url
    FROM announcements a JOIN school_master sm ON sm.school_id=a.school_id
    WHERE 1=1
    """
    params: list[Any] = []
    if district:
        sql += " AND (sm.district_en LIKE ? OR sm.district_cn LIKE ?)"
        params += [f"%{district}%", f"%{district}%"]
    if level:
        sql += " AND sm.level=?"
        params.append(level.upper())
    if school:
        sql += " AND (sm.name_cn LIKE ? OR sm.name_en LIKE ?)"
        params += [f"%{school}%", f"%{school}%"]
    if grade:
        sql += """ AND a.ann_id IN (
                    SELECT ann_id FROM grade_scope
                    WHERE grade_label LIKE ? OR grade_from=? OR grade_to=?
                       OR (grade_from <= ? AND grade_to >= ?)
                 )"""
        params += [f"%{grade}%", grade.upper(), grade.upper(), grade.upper(), grade.upper()]
    sql += " LIMIT 100"
    with session() as conn:
        rows = [dict(r) for r in conn.execute(sql, params)]
        for r in rows:
            r["status_label"] = STATUS_LABELS.get(r["lifecycle"], r["lifecycle"])
    return {"query": {"district": district, "level": level, "grade": grade, "school": school},
            "count": len(rows), "results": rows}


@app.get("/crawl-log")
def crawl_log(school_id: int | None = None, run_id: str | None = None, limit: int = 100):
    # 带出校名：家长和评审看日志时需要知道是哪所学校，而不是内部 school_id
    sql = ("SELECT cl.*, sm.name_cn FROM crawl_log cl "
           "LEFT JOIN school_master sm ON sm.school_id=cl.school_id WHERE 1=1")
    params: list[Any] = []
    if school_id:
        sql += " AND cl.school_id=?"
        params.append(school_id)
    if run_id:
        sql += " AND cl.run_id=?"
        params.append(run_id)
    sql += " ORDER BY cl.crawl_id DESC LIMIT ?"
    params.append(limit)
    with session() as conn:
        return {"records": [dict(r) for r in conn.execute(sql, params)]}


@app.get("/run-logs")
def run_logs(limit: int = 50):
    with session() as conn:
        rows = []
        for r in conn.execute("SELECT * FROM run_logs ORDER BY rowid DESC LIMIT ?", (limit,)):
            d = dict(r)
            if d.get("stats_json"):
                try:
                    d["stats"] = json.loads(d["stats_json"])
                except Exception:  # noqa: BLE001
                    pass
            rows.append(d)
    return {"runs": rows}


@app.get("/freshness")
def freshness():
    """数据新鲜度：告诉用户这批数据是什么时候抓的。

    系统抓的是历史快照，不是实时数据。不标注时间会让家长误以为
    看到的是学校此刻的状态 —— 这是诚实性问题，不是可选装饰。
    """
    with session() as conn:
        last_crawl = conn.execute("SELECT MAX(started_at) FROM crawl_log").fetchone()[0]
        last_snap = conn.execute("SELECT MAX(captured_at) FROM raw_snapshots").fetchone()[0]
        last_ann = conn.execute("SELECT MAX(first_seen) FROM announcements").fetchone()[0]
        n_school = conn.execute(
            "SELECT COUNT(DISTINCT school_id) FROM crawl_log WHERE outcome LIKE 'ok%'"
        ).fetchone()[0]
        # 快照年龄（天）：用于提示数据可能已过时
        age_hours = None
        if last_snap:
            from datetime import datetime
            try:
                t = datetime.fromisoformat(last_snap)
                now = datetime.now(t.tzinfo) if t.tzinfo else datetime.now()
                age_hours = round((now - t).total_seconds() / 3600, 1)
            except ValueError:
                age_hours = None
    return {
        "last_crawl_at": last_crawl,
        "last_snapshot_at": last_snap,
        "last_announcement_at": last_ann,
        "snapshot_age_hours": age_hours,
        "schools_crawled": n_school,
        "is_real_time": False,
        "disclaimer": "本站展示的是最近一次抓取的历史快照，非实时数据。"
                      "学校状态可能已变化，请以官网为准。",
    }


@app.get("/compliance")
def compliance_report():
    with session() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT sm.school_id, sm.name_cn, sm.level, cp.tier, cp.crawl_allowed, cp.blocker,
                      cp.robots_status, cp.tos_grade, cp.anti_bot
               FROM compliance_policy cp JOIN school_master sm ON sm.school_id=cp.school_id
               WHERE cp.id=(SELECT MAX(id) FROM compliance_policy WHERE school_id=cp.school_id)
               ORDER BY cp.tier, sm.school_id""")]
    # 教育局原始数据里同一所学校可能拆成多条 EDB 编号（不同校舍/登记单位），
    # 实测 1169 条主数据只有 1051 个不同校名，最多一所拆成 7 条。
    # 展示时按校名合并，并如实标注"另有 N 条同校登记"，避免家长看到重复行困惑。
    merged: dict[str, dict] = {}
    for r in rows:
        if r["crawl_allowed"]:
            continue
        key = r["name_cn"] or str(r["school_id"])
        if key not in merged:
            merged[key] = {**r, "dup_registrations": 0}
        else:
            # 保留更具体的原因（有 blocker 的优先于无 blocker 的）
            if not merged[key].get("blocker") and r.get("blocker"):
                merged[key]["blocker"] = r["blocker"]
                merged[key]["anti_bot"] = r.get("anti_bot")
            merged[key]["dup_registrations"] += 1
    blocked = list(merged.values())
    return {"count": len(rows),
            "not_crawled": blocked,
            "not_crawled_merged": len(blocked),
            "not_crawled_raw": len(rows) - sum(1 for r in rows if r["crawl_allowed"]),
            "policies": rows}


class ChatRequest(BaseModel):
    question: str
    school_hint: str | None = None
    session_id: str | None = None


@app.post("/chat")
def chat(req: ChatRequest):
    from .chatbot import answer

    if not req.question or not req.question.strip():
        raise HTTPException(400, "question is required")
    return answer(req.question, school_hint=req.school_hint, session_id=req.session_id)


@app.get("/chat/history")
def chat_history(session_id: str | None = None, limit: int = 50):
    sql = "SELECT * FROM chat_turns"
    params: list[Any] = []
    if session_id:
        sql += " WHERE session_id=?"
        params.append(session_id)
    sql += " ORDER BY turn_id DESC LIMIT ?"
    params.append(limit)
    with session() as conn:
        return {"turns": [dict(r) for r in conn.execute(sql, params)]}


# ─────────────────────────────────────────────────────────────
# OpenAI 兼容层：供校内项目网站（/v1/chat/completions）调用。
# 校内静态页不带 key，服务器侧代带小组 key；本路由只做协议转换。
# ─────────────────────────────────────────────────────────────
class OAIMessage(BaseModel):
    role: str
    content: str


class OAIRequest(BaseModel):
    messages: list[OAIMessage]
    model: str | None = None
    stream: bool = False
    session_id: str | None = None


@app.post("/v1/chat/completions")
def openai_chat(req: OAIRequest):
    from .chatbot import answer

    user_msgs = [m for m in req.messages if m.role == "user"]
    if not user_msgs:
        raise HTTPException(400, "messages must contain a user message")
    q = user_msgs[-1].content.strip()
    if not q:
        raise HTTPException(400, "user message is empty")

    res = answer(q, session_id=req.session_id)
    text = res.get("answer") or ""
    return {
        "id": "chatcmpl-int6137",
        "object": "chat.completion",
        "created": int(__import__("time").time()),
        "model": req.model or "int6137-school-transfer",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        # 保留原始结构化字段，便于调试（不影响 OpenAI 兼容性）
        "int6137": {
            "session_id": res.get("session_id"),
            "intent": res.get("intent"),
            "result_count": res.get("result_count"),
            "cited": res.get("cited"),
        },
    }
