"""INT6137 MVP — 数据库 schema 与访问层。

设计要点：
1. ann_fields.status 无 NULL 歧义：取不到就是 SOURCE_MISSING/EXTRACT_FAILED，永不写猜测值。
2. crawl_log 必须记录失败原因，失败不得静默。
3. compliance_policy 是门禁：crawl_allowed=0 的学校在采集层不可见。
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .config import DB_PATH

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

-- L1 学校主数据（EDB 导入，标准化）
CREATE TABLE IF NOT EXISTS school_master (
    school_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    edb_school_no  TEXT UNIQUE NOT NULL,
    name_cn        TEXT,
    name_en        TEXT,
    level          TEXT,
    category_en    TEXT,
    district_en    TEXT,
    district_cn    TEXT,
    finance_type   TEXT,
    address_cn     TEXT,
    phone          TEXT,
    website_raw    TEXT,
    website_norm   TEXT,
    domain         TEXT,
    quality_flags  TEXT,          -- JSON 数组：NA / ZERO_STRING / SHARED_DOMAIN / BAD_URL / NO_WEBSITE
    in_crawl_pool  INTEGER DEFAULT 0,
    imported_at    TEXT NOT NULL,
    source_ref     TEXT NOT NULL  -- EDB 数据出处
);

-- L2 身份校验结果（隔离即 quarantine，禁止自动归属）
CREATE TABLE IF NOT EXISTS school_identity (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    school_id     INTEGER NOT NULL REFERENCES school_master(school_id),
    domain        TEXT,
    resolved_ip   TEXT,
    page_title    TEXT,
    og_site_name  TEXT,
    match_score   REAL,
    verdict       TEXT NOT NULL,   -- active | quarantine
    reason        TEXT NOT NULL,
    checked_at    TEXT NOT NULL,
    evidence_path TEXT
);
CREATE INDEX IF NOT EXISTS idx_identity_school ON school_identity(school_id, verdict);

-- L3 合规策略（门禁）
CREATE TABLE IF NOT EXISTS compliance_policy (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    school_id      INTEGER NOT NULL REFERENCES school_master(school_id),
    robots_status  TEXT,           -- present|absent|unreachable
    robots_allows_root INTEGER,
    robots_raw     TEXT,
    tos_grade      TEXT,           -- permissive|silent|restrictive|none_found
    tos_quote      TEXT,
    anti_bot       TEXT,           -- none|cloudflare_challenge|other
    tier           TEXT NOT NULL,  -- A|B|C|D
    max_per_day    INTEGER NOT NULL,
    crawl_allowed  INTEGER NOT NULL,
    blocker        TEXT,
    checked_at     TEXT NOT NULL,
    evidence_path  TEXT
);
CREATE INDEX IF NOT EXISTS idx_compliance_school ON compliance_policy(school_id);

-- L4 采集日志（失败必须带原因）
CREATE TABLE IF NOT EXISTS crawl_log (
    crawl_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        TEXT NOT NULL,
    school_id     INTEGER REFERENCES school_master(school_id),
    url           TEXT,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    http_status   INTEGER,
    elapsed_ms    INTEGER,
    bytes         INTEGER,
    outcome       TEXT,            -- ok_new|unchanged|changed|failed|skipped
    failure_reason TEXT,           -- 原因码，失败时必填
    user_agent    TEXT
);
CREATE INDEX IF NOT EXISTS idx_crawl_run ON crawl_log(run_id);

-- L4 原始快照（原文留档，可审计）
CREATE TABLE IF NOT EXISTS raw_snapshots (
    snapshot_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    crawl_id      INTEGER REFERENCES crawl_log(crawl_id),
    school_id     INTEGER,
    url           TEXT,
    content_sha256 TEXT,
    storage_path  TEXT,
    mime          TEXT,
    http_last_modified TEXT,
    etag          TEXT,
    captured_at   TEXT NOT NULL
);

-- L4 变化记录
CREATE TABLE IF NOT EXISTS content_changes (
    change_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    school_id     INTEGER,
    url           TEXT,
    old_sha       TEXT,
    new_sha       TEXT,
    diff_summary  TEXT,
    detected_at   TEXT NOT NULL
);

-- L5 公告实体
CREATE TABLE IF NOT EXISTS announcements (
    ann_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    school_id     INTEGER NOT NULL REFERENCES school_master(school_id),
    source_url    TEXT NOT NULL,
    snapshot_id   INTEGER REFERENCES raw_snapshots(snapshot_id),
    title         TEXT,
    publish_date_raw TEXT,
    first_seen    TEXT NOT NULL,
    last_changed  TEXT,
    lifecycle     TEXT DEFAULT 'UNKNOWN',
    is_attachment INTEGER DEFAULT 0,
    UNIQUE(school_id, source_url, snapshot_id)
);

-- L5 逐字段抽取（三态分离，禁止编造）
CREATE TABLE IF NOT EXISTS ann_fields (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ann_id      INTEGER NOT NULL REFERENCES announcements(ann_id),
    field       TEXT NOT NULL,
    value_json  TEXT,             -- 仅当 status=VALID 时非空
    raw_value   TEXT,             -- 原文片段
    source_span TEXT,             -- 原文 substring，可程序化回验
    extractor   TEXT,             -- llm_gateway|local_rules|none
    confidence  REAL,
    certainty   TEXT,             -- exact|ambiguous_ddmm|open_start|tba|none
    status      TEXT NOT NULL,
    note        TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fields_ann ON ann_fields(ann_id);

-- L5 冲突记录
CREATE TABLE IF NOT EXISTS field_conflicts (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ann_id    INTEGER NOT NULL REFERENCES announcements(ann_id),
    field     TEXT NOT NULL,
    candidate_a TEXT,
    candidate_b TEXT,
    resolver  TEXT,
    resolved_value TEXT,
    created_at TEXT NOT NULL
);

-- 年级范围（供查询）
CREATE TABLE IF NOT EXISTS grade_scope (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ann_id    INTEGER NOT NULL REFERENCES announcements(ann_id),
    grade_from TEXT,
    grade_to   TEXT,
    grade_label TEXT
);

-- L6 问答审计
CREATE TABLE IF NOT EXISTS chat_sessions (
    session_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_turns (
    turn_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES chat_sessions(session_id),
    question   TEXT NOT NULL,
    intent     TEXT,
    answer     TEXT,
    cited_ann_ids TEXT,
    status_used TEXT,
    created_at TEXT NOT NULL
);

-- L7 运行日志 / 测试结果
CREATE TABLE IF NOT EXISTS run_logs (
    run_id     TEXT PRIMARY KEY,
    stage      TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status     TEXT,
    stats_json TEXT,
    error      TEXT
);
CREATE TABLE IF NOT EXISTS test_results (
    case_id    TEXT PRIMARY KEY,
    category   TEXT NOT NULL,
    name       TEXT,
    input      TEXT,
    expected   TEXT,
    actual     TEXT,
    verdict    TEXT NOT NULL,   -- PASS|FAIL|NOT_VERIFIED|SKIP
    notes      TEXT,
    evidence_path TEXT,
    executed_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    # busy_timeout 给足并发写入的等待窗口：批量扩容用线程池并发写库，
    # 默认 5 秒会频繁 database is locked。30 秒足够排队，且不会无限等待。
    conn = sqlite3.connect(path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_db(db_path: Path | str | None = None) -> Path:
    path = Path(db_path) if db_path else DB_PATH
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()
    return path


@contextmanager
def session(db_path: Path | str | None = None):
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    p = init_db()
    print(f"DB initialized: {p}")
