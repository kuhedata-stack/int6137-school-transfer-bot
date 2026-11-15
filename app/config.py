"""INT6137 MVP — 配置与常量。

原则：所有"无法确定"的内容都必须是显式状态，不是空值、不是猜测。
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw_snapshots"
LOG_DIR = DATA_DIR / "logs"
DB_PATH = Path(os.environ.get("INT6137_DB", DATA_DIR / "int6137.db"))

PHASE1_DIR = BASE_DIR / "evidence"

# --- 抓取身份（可被站方识别与联系）---
USER_AGENT = os.environ.get(
    "INT6137_UA",
    "INT6137Bot/0.1 (+https://int6137.example.hk/bot; contact: data@int6137.example.hk)",
)

# --- 频率守则 ---
TIER_RULES = {
    "A": {"max_per_day": 1, "min_interval_s": 2.0, "label": "绿色-无限制"},
    "B": {"max_per_day": 2, "min_interval_s": 2.0, "label": "黄色-常规限制"},
    "C": {"max_per_day": 1, "min_interval_s": 3.0, "label": "橙色-需谨慎"},
    "D": {"max_per_day": 0, "min_interval_s": 0.0, "label": "红色-禁止抓取"},
}

DEFAULT_TIMEOUT_S = 20
MAX_RETRIES = 2
RETRY_BACKOFF_S = 1.5

# --- 公告生命周期 ---
LIFECYCLE = ("UPCOMING", "OPEN", "CLOSED", "EVERGREEN", "UNKNOWN")

# --- 申请状态语义（严禁混淆：接受申请 != 有空缺）---
APP_STATUS = (
    "ACCEPTING_APPLICATION",     # 学校明示正在接受申请
    "VACANCY_CONFIRMED",         # 学校明示有空缺/余额
    "NO_OFFICIAL_CONFIRMATION",  # 有招生但不确认是否有位
    "CLOSED",                    # 已截止
    "UNKNOWN",                   # 无法判定
)

# --- 字段抽取结果三态（禁止编造的核心）---
FIELD_STATUS = (
    "VALID",            # 抽取值通过规则校验，且有原文依据
    "SOURCE_MISSING",   # 源页面本身没有这个信息
    "EXTRACT_FAILED",   # 源页面有，但抽取器没取到
    "CONFLICT",         # 多来源/多抽取值互相矛盾，未解决
    "UNEXTRACTED",      # 抽取器不可用（如 LLM 未配置降级）
)

FIELD_NAMES = (
    "school_year",
    "grade",
    "application_method",
    "deadline",
    "phone",
    "announcement_status",
    "official_source",
)

# --- 身份校验 ---
IDENTITY_VERDICTS = ("active", "quarantine")
NAME_MATCH_THRESHOLD = 0.55  # 低于此分不得自动归属
