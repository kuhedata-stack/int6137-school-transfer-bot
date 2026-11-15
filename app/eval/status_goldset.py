"""P1 要求 7 — announcement_status 专项评估集。

问题：announcement_status 准确率约 50%，根因是页面类型混杂——
导航页/FAQ 页本身不承载"当前是否招生"的语义，却被迫给出状态。

本模块建立五类页面的人工标注标准答案，把"状态判定"从"抽取"中分离出来：
  ADMISSION_ANNOUNCEMENT  真正的招生/插班公告
  HISTORICAL_ANNOUNCEMENT 往年公告（已过期）
  FAQ                     常见问题页
  NAVIGATION              纯导航/菜单页
  IRRELEVANT              与招生无关内容

核心判定原则（报告与代码一致）：
  - NAVIGATION / FAQ / IRRELEVANT → 状态应为 UNKNOWN（无语义）
  - HISTORICAL_ANNOUNCEMENT → 应为 CLOSED（除非原文另有说明）
  - ADMISSION_ANNOUNCEMENT → 只有原文明确"尚余学额/仍有学位"才能 VACANCY_CONFIRMED
    "接受申请" 只能给 ACCEPTING_APPLICATION，绝不等同有空位

标注方式：先按强信号规则预分类，再由人工复核确认（人工结论记录在
data/status_goldset.json，本模块只负责生成候选与统计）。

用法：
  python3 -m app.eval.status_goldset --build      # 生成候选分类供人工复核
  python3 -m app.eval.status_goldset --eval       # 用人工标注评估抽取器
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import pypdf
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

GOLDSET = ROOT / "data" / "status_goldset.json"

# 页面类型强信号
SIGNALS = {
    "FAQ": ["常見問題", "常见问题", "FAQ", "Q&A", "問與答", "問題與解答"],
    "NAVIGATION": ["網頁地圖", "網站地圖", "Sitemap", "Skip to main content",
                   "主頁\n", "Home\n", "聯絡我們\n", "內聯網"],
    "HISTORICAL": ["已截止", "已結束", "已结束", "截止申請", "申請期已過", "本年度已完結"],
    "ADMISSION": ["插班", "招生", "入學申請", "叩門", "接受申請", "現正接受", "收生", "轉校"],
}

# 状态判定触发词（与抽取器保持一致）
STATUS_TRIGGERS = {
    "VACANCY_CONFIRMED": ["尚餘學額", "尚余学额", "仍有學位", "仍有学位", "剩餘學額",
                          "剩余学额", "有空缺", "餘額", "余额"],
    "CLOSED": ["已截止", "截止申請", "截止申请", "申請期已結束", "申请期已结束",
               "報名已結束", "报名已结束", "已結束", "已结束"],
    "ACCEPTING_APPLICATION": ["接受申請", "接受申请", "現正接受", "现正接受",
                              "開始接受", "开始接受", "現已接受", "现已接受"],
}


def load_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        return "\n".join((p.extract_text() or "") for p in pypdf.PdfReader(str(path)).pages)
    return BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "lxml").get_text("\n", strip=True)


def strip_chrome(text: str) -> str:
    """剥离网页导航/页脚等"框架内容"（chrome），只留正文。

    真实学校网站普遍有 60-90% 的文本是菜单项。若不剥离，
    任何页面都会被判成 NAVIGATION——这是本评估集第一版的真实错误。
    做法：连续多个 <=12 字的短行视为菜单块，整块删除。
    """
    lines = text.split("\n")
    keep, block = [], []
    for ln in lines:
        s = ln.strip()
        if s and len(s) <= 12:
            block.append(s)
            continue
        if block:
            if len(block) >= 4:      # 够长才当菜单块丢弃
                pass
            else:
                keep.extend(block)
            block = []
        if s:
            keep.append(s)
    if block and len(block) < 4:
        keep.extend(block)
    return "\n".join(keep)


def classify_page(text: str) -> tuple[str, dict]:
    """强信号分类（仅生成候选，需人工复核）。先剥离导航框架。"""
    body = strip_chrome(text)
    text_body = body if len(body) >= 120 else text
    scores = {}
    for k, ws in SIGNALS.items():
        scores[k] = sum(text_body.count(w) for w in ws)
    # 导航特征：正文剥离后剩余长度短且原页很长 → 疑似纯导航
    lines = [x.strip() for x in text.split("\n") if x.strip()]
    short = sum(1 for x in lines if len(x) <= 12)
    nav_density = short / len(lines) if lines else 0
    # 正文剥离后所剩无几 → 纯导航页
    if len(text_body) < 150 and len(lines) > 25:
        scores["NAVIGATION"] = scores.get("NAVIGATION", 0) + 10
    if len(text) < 250:
        scores["ADMISSION"] = scores.get("ADMISSION", 0) // 2
    page_type = max(scores, key=scores.get) if any(scores.values()) else "IRRELEVANT"
    return page_type, {"scores": scores, "nav_density": round(nav_density, 3),
                       "len": len(text), "body_len": len(text_body)}


def expected_status(page_type: str, text: str) -> str:
    """按页面类型推导应有的状态标注（人工复核基线）。"""
    if page_type in {"NAVIGATION", "FAQ", "IRRELEVANT"}:
        return "UNKNOWN"
    if page_type == "HISTORICAL":
        # 历史公告：若原文没有再开，视为 CLOSED
        if any(w in text for w in STATUS_TRIGGERS["ACCEPTING_APPLICATION"]):
            return "ACCEPTING_APPLICATION"
        return "CLOSED"
    # ADMISSION：严格按触发词，绝不因为"提到招生"就给 VACANCY_CONFIRMED
    if any(w in text for w in STATUS_TRIGGERS["VACANCY_CONFIRMED"]):
        return "VACANCY_CONFIRMED"
    if any(w in text for w in STATUS_TRIGGERS["CLOSED"]):
        return "CLOSED"
    if any(w in text for w in STATUS_TRIGGERS["ACCEPTING_APPLICATION"]):
        return "ACCEPTING_APPLICATION"
    return "NO_OFFICIAL_CONFIRMATION"


def build(limit: int = 80):
    c = sqlite3.connect(str(ROOT / "data" / "int6137.db"))
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute(
        """SELECT a.ann_id, a.school_id, a.title, a.source_url, rs.storage_path,
                  sm.name_cn
           FROM announcements a JOIN school_master sm ON sm.school_id=a.school_id
           LEFT JOIN raw_snapshots rs ON rs.snapshot_id=a.snapshot_id
           WHERE rs.storage_path IS NOT NULL
           ORDER BY a.ann_id LIMIT ?""", (limit,))]
    items = []
    for r in rows:
        p = Path(r["storage_path"])
        if not p.exists():
            continue
        text = load_text(p)
        ptype, sig = classify_page(text)
        items.append({
            "ann_id": r["ann_id"],
            "school": r["name_cn"],
            "url": r["source_url"],
            "file": p.name,
            "auto_page_type": ptype,
            "auto_expected_status": expected_status(ptype, text),
            "signals": sig,
            "excerpt": text[:300],
            # 人工复核字段（初始继承自动结果，人工可改）
            "human_page_type": ptype,
            "human_expected_status": expected_status(ptype, text),
            "human_note": "",
        })
    GOLDSET.write_text(json.dumps({
        "_note": "announcement_status 专项评估集。auto_* 为强信号自动分类；human_* 为人工复核结论（以此为准）。",
        "_rules": {
            "NAVIGATION/FAQ/IRRELEVANT": "状态必须为 UNKNOWN（页面不承载招生语义）",
            "HISTORICAL": "应为 CLOSED，除非原文明确再开",
            "ADMISSION": "仅'尚余学额/仍有学位'才可 VACANCY_CONFIRMED；'接受申请'只是 ACCEPTING_APPLICATION",
        },
        "items": items,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    from collections import Counter
    print(f"生成 {len(items)} 条候选 → {GOLDSET}")
    print("自动分类分布:", dict(Counter(i["auto_page_type"] for i in items)))
    print("自动状态分布:", dict(Counter(i["auto_expected_status"] for i in items)))


def evaluate():
    if not GOLDSET.exists():
        print("请先 --build")
        return
    gold = json.loads(GOLDSET.read_text(encoding="utf-8"))
    c = sqlite3.connect(str(ROOT / "data" / "int6137.db"))
    c.row_factory = sqlite3.Row
    from app.extract.llm import get_extractor

    ex = get_extractor()
    rows_for_metrics = []
    res_extra = {"extractor": ex.name}
    for it in gold["items"]:
        row = c.execute(
            """SELECT af.value_json, af.status FROM ann_fields af
               WHERE af.ann_id=? AND af.field='announcement_status'""", (it["ann_id"],)).fetchone()
        pred = json.loads(row["value_json"]) if row and row["value_json"] else None
        truth = it["human_expected_status"]
        pt = it["human_page_type"]
        rows_for_metrics.append({"page_type": pt, "gt_status": truth, "pred_status": pred})

    from .metrics import score_status
    res = score_status(rows_for_metrics)
    res.update(res_extra)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    (ROOT / "data" / "status_eval_result.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    if "--build" in sys.argv:
        build(int(sys.argv[sys.argv.index("--build") + 1]) if len(sys.argv) > sys.argv.index("--build") + 1 else 80)
    elif "--eval" in sys.argv:
        evaluate()
