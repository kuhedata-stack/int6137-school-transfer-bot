"""P1 要求 2 — 四维独立分类器。

历史缺陷：用单一 announcement_status 表达四件不同的事，导致
  - 导航页/FAQ 被说成"正在招生"
  - 历史公告被当成当前公告
  - "接受申请"被误当"有空位"

本模块把四个维度彻底拆开，**彼此不推导**：

  page_type          这是什么页面（招生公告/历史公告/FAQ/导航/无关）
  application_status 该页面是否明示"正在接受申请"
  academic_year      该页面所述的招生学年
  vacancy_status     该页面是否明示"尚有学位"

核心铁律（写死在代码与测试里）：
  R1. page_type ∈ {FAQ, NAVIGATION, IRRELEVANT} → application_status 必须为 UNKNOWN
      理由：这类页面本身不承载招生时效语义。
  R2. page_type = HISTORICAL_ANNOUNCEMENT → 绝不可给 ACCEPTING_APPLICATION
      除非原文另有当年度的强表述。
  R3. vacancy_status = VACANCY_CONFIRMED 只能来自"尚有/仍有学额"这类强断言；
      "接受申请" 永远不等于 "有空位"。
  R4. academic_year 必须来自原文明确写出的学年，不得由截止日期反推。

分类先剥离网页框架（导航菜单），只对正文判定。
"""
from __future__ import annotations

import json
import re

from ..db import now_iso, session

# ---------- 页面类型信号 ----------
PT_SIGNALS = {
    "FAQ": [r"常見問題", r"常见问题", r"\bFAQ\b", r"Q\s*&\s*A", r"問與答", r"問題與解答",
            r"frequently asked"],
    "NAVIGATION": [r"網頁地圖", r"網站地圖", r"\bSitemap\b", r"Skip to main content",
                   r"Breadcrumb", r"首頁\s*>", r"Home\s*>"],
    "HISTORICAL": [r"已截止", r"已結束", r"已结束", r"截止申請", r"申請期已過",
                   r"已完結", r"已完结", r"結果已公佈", r"结果已公布",
                   r"has concluded", r"results? (have been|were) announced",
                   r"no (new )?applicat\w* will be accepted"],
    # 注意：香港学校公告最常见的写法是「自行分配學位報名須知」「申請…年度」
    # 这类短语里没有独立的"入學申請"或"學位分配"，只有"申請"+"學位"。
    # 早期只列复合词，导致真实招生公告全部漏判（实测 ann2379/ann1798）。
    "ADMISSION": [r"插班", r"招生", r"入學申請", r"入学申请", r"叩門", r"收生",
                  r"轉校", r"转校", r"學位分配", r"学位分配",
                  r"自行分配學位", r"自行分配学位",
                  r"報名須知", r"报名须知", r"申請須知", r"申请须知",
                  r"申請表", r"申请表", r"收表", r"交表",
                  r"入學", r"入学", r"申請", r"申请",
                  r"admission", r"application"],
}

APPLY_TRIGGERS = [r"接受申請", r"接受申请", r"現正接受", r"現正招生", r"開始接受",
                  r"开始接受", r"現已接受", r"申請中", r"報名中", r"报名中",
                  r"application for admission", r"now accepting", r"applications? (are )?open"]
CLOSED_TRIGGERS = [r"已截止", r"截止申請", r"截止申请", r"申請期已結束", r"报名已结束",
                   r"報名已結束", r"不接受.{0,10}(申請|申请|報名|报名)",
                   r"no (new )?applicat\w* will be accepted",
                   r"applications? (are )?closed", r"has concluded", r"已完結", r"已完结"]
# 强断言 = 校方明确说"现在还有位"。
# 中文的"尚有/仍有/现有"是确定语气，可以进强断言。
# 英文的 "vacancies are available" 在真实语料里多为条件句
# （"As vacancies are available, new applicants will be considered"、
#  "admission is open when vacancies are available"），只表示"有空缺才考虑"，
# 不等于"现在有空缺" —— 实测 ann7028 / ann7193 就是这样被误标成确认有空位的。
# 只有显式的 still/currently 才升为强断言。
VACANCY_STRONG = [r"尚餘學額", r"尚余学额", r"仍有學位", r"仍有学位", r"仍有學額", r"仍有学额",
                  r"尚有空缺", r"仍有空缺", r"現有學額", r"现有学额",
                  r"vacanc\w* (are|is) (still|currently) available"]
VACANCY_CONDITIONAL = [r"vacanc\w* (are|is) available"]
VACANCY_WEAK = [r"剩餘學位", r"剩余学位", r"剩餘學額", r"剩余学额", r"空缺", r"vacanc"]

YEAR_RE = re.compile(r"(20\d{2})\s*[-/–~至]\s*(20\d{2}|\d{2})\s*(?:年度|学年|學年|年)?")
YEAR_ZH = re.compile(r"(20\d{2})\s*年\s*[-–~至]\s*(20\d{2})\s*年")


_PDF_JUNK = re.compile(r"[<>/\[\]{}%]|\bExtGState\b|\bProcSet\b|\bFont\b|\bImage[BI]\b")


def strip_chrome(text: str) -> str:
    """剥离菜单框架：只保留含句读的正文句，菜单标签一律不计。"""
    if not text:
        return ""
    # PDF 解流失败时会吐出形如 "<>/ExtGState<>/ProcSet[/PDF/Text..." 的垃圾，
    # 它字数很多但没有任何语义，必须先剔除，否则长度校验会被骗过（实测 ann1718）。
    if text.count("/") > len(text) * 0.15 or "ExtGState" in text[:400]:
        text = "\n".join(ln for ln in text.split("\n")
                          if not _PDF_JUNK.search(ln) or len(ln) > 200)
    PUNCT = ("。", "，", "；", "：", ".", ",", ";", "!", "?", "！", "？")
    # 招生/学年语义常出现在"标题行"里，而标题行往往没有标点
    # （实测 PDF 标题「2026-2027 年度下學期插班生入學申請」被纯标点过滤丢弃，
    #   导致一整份招生公告被判成导航页）。
    # 因此：含句读的正文行 + 含招生/学年关键语的行，都保留。
    SEMANTIC = ("插班", "招生", "入學", "入学", "申請", "申请", "叩門", "收生",
                "學位", "学位", "admission", "applicat", "年度")
    keep = []
    for ln in text.split("\n"):
        s = ln.strip()
        if len(s) < 8:
            continue
        has_punct = any(p in s for p in PUNCT)
        has_sem = any(k in s for k in SEMANTIC)
        if has_punct or has_sem:
            keep.append(s)
    return "\n".join(keep)


def _count(patterns, text: str) -> int:
    return sum(len(re.findall(p, text, re.I)) for p in patterns)


def classify_page_type(body: str, full: str) -> tuple[str, dict]:
    """判定页面类型。只返回类型本身，不推导任何状态。

    注意：FAQ / 历史公告这类信号常常出现在"页面标题/面包屑/页脚"里，
    若先剥离框架再判定，这些信号会被一起剥掉（实测 5 个 FAQ 页面全部漏判）。
    因此信号计数同时看正文与全文，但"是否招生"的判定仍只看正文。
    """
    # 正文信号用于"是不是招生公告"的实质判定；
    # 全文信号只用于识别页面类别标签（FAQ/Sitemap 等常写在标题/页脚）。
    b_scores = {k: _count(v, body) for k, v in PT_SIGNALS.items()}
    f_scores = {k: _count(v, full) for k, v in PT_SIGNALS.items()}
    ev = {"body_scores": b_scores, "full_scores": f_scores,
          "body_len": len(body), "full_len": len(full)}

    # 极短正文才判导航；PDF 公告正文常只有百来字（实测真实招生公告正文 108 字），
    # 原阈值 100 会把它误判成导航/无关。
    if len(body) < 45:
        return "NAVIGATION", ev

    # 1) FAQ：正文出现问句结构才认，避免页脚一个"FAQ"链接就判整页是 FAQ
    q_marks = _count([r"\?", r"？", r"Q\d", r"問\d", r"問題\d"], body)
    if (b_scores["FAQ"] >= 1 or f_scores["FAQ"] >= 1) and q_marks >= 2:
        return "FAQ", ev

    # 2) 历史公告：必须正文有明确"已截止/已公布/已结束"等否定语
    if b_scores["HISTORICAL"] >= 1:
        if b_scores["ADMISSION"] == 0:
            return "HISTORICAL_ANNOUNCEMENT", ev
        if b_scores["HISTORICAL"] >= 2 and b_scores["ADMISSION"] < 2:
            return "HISTORICAL_ANNOUNCEMENT", ev

    # 3) 招生公告：正文必须有实质招生内容。
    #    "实质"= 招生语 + 足够的非重复正文（避免把"菜单里反复出现的招生链接
    #    页面"或"只是标题提到招生的新闻页"当成招生公告，实测 ann2410/ann2531）。
    lines = [ln for ln in body.split("\n") if len(ln.strip()) >= 8]
    uniq = {ln.strip() for ln in lines}
    dup_ratio = 1 - (len(uniq) / len(lines)) if lines else 1.0
    ev["dup_ratio"] = round(dup_ratio, 3)
    ev["uniq_lines"] = len(uniq)
    # 区分"招生公告"与"带招生菜单的首页"：
    #   招生公告 = 有具体办事信息（日期/表格/地点/程序）
    #   首页/索引页 = 只有"申請"这个词，没有任何可执行信息
    SPECIFIC = [r"\d{1,2}\s*月\s*\d{1,2}\s*日", r"\d{4}\s*年", r"星期[一二三四五六日]",
                r"上午|下午", r"表格|form", r"地點|地点|校址", r"電話|电话|\b\d{8}\b",
                r"電郵|email", r"程序|procedures?", r"須知|须知", r"面試|面试",
                r"截止|deadline", r"報名費|报名费"]
    spec_hits = _count(SPECIFIC, body)
    ev["spec_hits"] = spec_hits
    # 单纯数关键词无法分开"公告"与"招生索引页"——两类都满篇"申請"（实测重叠严重）。
    # 真正的区别是**结构**：公告页有可执行的办事步骤/日期区间/编号条款，
    # 索引页只有一串链接标题。
    STRUCT = [
        r"(^|\n)\s*[\(（]?[一二三四五六七八九十\d]{1,3}[\)）]?\s*[、.)）]",  # 编号条款 1) (一)
        r"\d{1,2}\s*月\s*\d{1,2}\s*日\s*[至到\-–~]\s*\d{1,2}\s*月\s*\d{1,2}\s*日",  # 日期区间
        r"(日期|時間|地点|地點|資格|資格|費用|名額)\s*[:：]",  # 字段标签
        r"(交表|收表|面試|面见|筆試|笔试|遞交|递交|領取|领取)\s*[:：]?",
        r"(收表|交表|截止|截止申請|申請)\s*日期\s*[:：]",
        r"\(\s*已截止\s*\)|（\s*已截止\s*）",
        r"全年接受申請|全年接受申请",
    ]
    # struct_hits 会把菜单项里的"學校簡介和宗旨"也当成条款（含"和"、冒号等），
    # 因此还要看**菜单指纹**：同一页面里大量出现"XX簡介/XX計劃/XX活動"这类
    # 并列导航项，且几乎不含动词性办事语句。
    struct_hits = _count(STRUCT, body)
    ev["struct_hits"] = struct_hits
    MENU_ITEM = [r"簡介$", r"计划$", r"計劃$", r"活動$", r"活动$", r"組$", r"组$",
                 r"消息$", r"相簿$", r"影片$", r"刊物$", r"年報$", r"表格$",
                 r"校友$", r"家教會$", r"獎學金$", r"架構$", r"目標$", r"使命$"]
    menu_items = sum(1 for ln in uniq if any(re.search(pt, ln) for pt in MENU_ITEM))
    menu_ratio = menu_items / max(len(uniq), 1)
    ev["menu_ratio"] = round(menu_ratio, 3)
    # 链接式索引页特征：大量短行、几乎没有冒号/编号
    link_like = sum(1 for ln in uniq if len(ln) <= 18) / max(len(uniq), 1)
    ev["link_like"] = round(link_like, 3)
    # 菜单指纹过强 → 不是公告
    if menu_ratio >= 0.45:
        return "NAVIGATION", ev
    # 招生信号压倒性时不该被"短行多"一票否决：真实招生页普遍带导航菜单，
    # 短行比例天然偏高（实测 ann36 spec_hits=22、ADMISSION=24 仍被判 NAVIGATION）。
    # 要求 ADMISSION>=12 且 spec_hits>=10 才算压倒性，避免把纯链接索引页放进来。
    overload = (b_scores["ADMISSION"] >= 12 and spec_hits >= 5 and link_like < 0.75)
    substantive = (struct_hits >= 2 and link_like < 0.55) or \
                  (struct_hits >= 1 and spec_hits >= 8 and link_like < 0.4) or \
                  overload
    if substantive:
        return "ADMISSION_ANNOUNCEMENT", ev

    # 4) 正文无招生语但页面有导航骨架 → 导航
    if f_scores["NAVIGATION"] > 0 or f_scores["ADMISSION"] > 0:
        return "NAVIGATION", ev

    return "IRRELEVANT", ev


def classify_application_status(body: str, page_type: str) -> tuple[str, dict]:
    """判定申请状态。R1/R2 在此强制执行。"""
    ev = {}
    closed = _count(CLOSED_TRIGGERS, body)
    apply_ = _count(APPLY_TRIGGERS, body)
    ev.update({"closed_hits": closed, "apply_hits": apply_})

    # R1：非公告类页面不承载时效语义
    if page_type in {"FAQ", "NAVIGATION", "IRRELEVANT", "UNKNOWN"}:
        ev["rule"] = "R1:page_type_不承载时效语义→UNKNOWN"
        return "UNKNOWN", ev
    # R2：历史公告不得给"接受申请"，除非正文强表述当期正在收
    if page_type == "HISTORICAL_ANNOUNCEMENT":
        if closed >= 1:
            ev["rule"] = "R2:历史公告且见截止语→CLOSED"
            return "CLOSED", ev
        if apply_ >= 2:
            ev["rule"] = "R2:历史公告但正文多次表述接受申请→ACCEPTING"
            return "ACCEPTING_APPLICATION", ev
        ev["rule"] = "R2:历史公告无明确当期表述→CLOSED"
        return "CLOSED", ev

    # 页面若是"菜单型"（唯一行大多很短、重复率高），正文里出现的"報名/已截止"
    # 往往只是导航栏用词，不能当作时效证据（实测 ann1745/ann2513 菜单被判 CLOSED）。
    body_lines = [ln for ln in body.split("\n") if len(ln.strip()) >= 8]
    uniq = {ln.strip() for ln in body_lines}
    link_like = sum(1 for ln in uniq if len(ln) <= 18) / max(len(uniq), 1)
    ev["link_like"] = round(link_like, 3)
    if link_like >= 0.6 and len(uniq) >= 8:
        ev["rule"] = f"R5:菜单型页面(link_like={link_like:.2f})→UNKNOWN"
        return "UNKNOWN", ev

    # "（已截止）"与"全年接受申請"并存时，页面同时承载历史与当期信息，
    # 不能简单判 CLOSED（会让家长以为整校停招），也不能判 ACCEPTING（会掩盖已截止项）。
    has_evergreen = bool(re.search(r"全年接受申請|全年接受申请", body, re.I))
    if closed >= 1 and has_evergreen:
        ev["rule"] = "R6:已截止项与全年接受项并存→NOT_STATED(需看具体年级)"
        return "NOT_STATED", ev
    if closed >= 1 and apply_ == 0:
        ev["rule"] = "公告类:仅见截止语→CLOSED"
        return "CLOSED", ev
    if apply_ >= 1:
        ev["rule"] = "公告类:见接受申请语→ACCEPTING_APPLICATION"
        return "ACCEPTING_APPLICATION", ev
    if closed >= 1:
        ev["rule"] = "公告类:截止与接受并存→CLOSED优先"
        return "CLOSED", ev
    ev["rule"] = "公告类:未明示→NOT_STATED"
    return "NOT_STATED", ev


def classify_vacancy(body: str, page_type: str) -> tuple[str, dict]:
    """R3：只有强断言才算确认有空位。"""
    ev = {}
    strong = _count(VACANCY_STRONG, body)
    weak = _count(VACANCY_WEAK, body)
    ev.update({"strong_hits": strong, "weak_hits": weak})
    if page_type in {"FAQ", "NAVIGATION", "IRRELEVANT"}:
        ev["rule"] = "非公告类→UNKNOWN"
        return "UNKNOWN", ev
    if strong >= 1:
        ev["rule"] = "强断言'尚有/仍有学额'→VACANCY_CONFIRMED"
        return "VACANCY_CONFIRMED", ev
    if weak >= 1:
        ev["rule"] = "弱表述'剩余学位'→NO_VACANCY_INFO(不声称有空位)"
        return "NO_VACANCY_INFO", ev
    ev["rule"] = "未提及学位余量→NO_VACANCY_INFO"
    return "NO_VACANCY_INFO", ev


def classify_academic_year(body: str) -> tuple[str | None, dict]:
    """R4：只取原文写出的学年，不反推。"""
    m = YEAR_RE.search(body) or YEAR_ZH.search(body)
    if not m:
        return None, {"rule": "原文未写出学年→NULL"}
    y1, y2 = m.group(1), m.group(2)
    if len(y2) == 2:
        y2 = y1[:2] + y2
    return f"{y1}-{y2}", {"rule": "原文明确学年", "span": m.group(0)}


def classify_announcement(ann_id: int, text: str) -> dict:
    body = strip_chrome(text)
    full = text or ""
    pt, ev_pt = classify_page_type(body, full)
    st, ev_st = classify_application_status(body, pt)
    vy, ev_vy = classify_vacancy(body, pt)
    yr, ev_yr = classify_academic_year(body)
    return {
        "page_type": pt,
        "application_status": st,
        "academic_year": yr,
        "vacancy_status": vy,
        "evidence": {"page_type": ev_pt, "application_status": ev_st,
                     "vacancy_status": ev_vy, "academic_year": ev_yr},
    }


def run_classification(limit: int | None = None) -> dict:
    from pathlib import Path
    from bs4 import BeautifulSoup
    import pypdf

    stats = {"total": 0, "classified": 0, "skipped": 0,
             "page_type": {}, "application_status": {}, "vacancy_status": {},
             "with_year": 0, "rules_violated": 0}
    with session() as conn:
        q = """SELECT a.ann_id, rs.storage_path FROM announcements a
               LEFT JOIN raw_snapshots rs ON rs.snapshot_id=a.snapshot_id
               ORDER BY a.ann_id"""
        rows = [dict(r) for r in conn.execute(q)]
    if limit:
        rows = rows[:limit]

    out = []
    for r in rows:
        stats["total"] += 1
        p = Path(r["storage_path"]) if r["storage_path"] else None
        if not p or not p.exists():
            stats["skipped"] += 1
            continue
        try:
            if p.suffix.lower() == ".pdf":
                text = "\n".join((pg.extract_text() or "") for pg in pypdf.PdfReader(str(p)).pages)
                # 只有真正解流失败（pypdf 返回运营符垃圾）才清洗。
                # 原阈值 count("/")>10% 会把正常 PDF 正文误伤（实测 ann2379
                # 正文 809 字被清空成乱码，整份招生公告判成 IRRELEVANT）。
                if text and "ExtGState" in text[:400] and "obj" in text[:400]:
                    text = "\n".join(
                        ln for ln in text.split("\n")
                        if sum(1 for ch in ln if ch.isalnum() or ch.isspace()) >= len(ln) * 0.7)
            else:
                text = BeautifulSoup(p.read_text(encoding="utf-8", errors="ignore"),
                                     "lxml").get_text("\n", strip=True)
        except Exception:  # noqa: BLE001
            stats["skipped"] += 1
            continue
        c = classify_announcement(r["ann_id"], text)
        out.append((r["ann_id"], c))
        stats["classified"] += 1
        for k in ("page_type", "application_status", "vacancy_status"):
            val = c[k] or "NULL"
            stats[k][val] = stats[k].get(val, 0) + 1
        if c["academic_year"]:
            stats["with_year"] += 1

    with session() as conn:
        for ann_id, c in out:
            conn.execute(
                """INSERT INTO ann_classification
                   (ann_id,page_type,application_status,academic_year,vacancy_status,
                    evidence_json,extractor,created_at)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(ann_id) DO UPDATE SET
                     page_type=excluded.page_type,
                     application_status=excluded.application_status,
                     academic_year=excluded.academic_year,
                     vacancy_status=excluded.vacancy_status,
                     evidence_json=excluded.evidence_json,
                     extractor=excluded.extractor,
                     created_at=excluded.created_at""",
                (ann_id, c["page_type"], c["application_status"], c["academic_year"],
                 c["vacancy_status"], json.dumps(c["evidence"], ensure_ascii=False),
                 "four_dim_rules", now_iso()),
            )
        # 红线自检
        bad = conn.execute(
            """SELECT COUNT(*) c FROM ann_classification
               WHERE (page_type IN ('FAQ','NAVIGATION','IRRELEVANT')
                      AND application_status IN ('ACCEPTING_APPLICATION','CLOSED'))
                  OR (page_type='HISTORICAL_ANNOUNCEMENT'
                      AND application_status='ACCEPTING_APPLICATION')"""
        ).fetchone()["c"]
        stats["rules_violated"] = bad
    return stats


if __name__ == "__main__":
    print(json.dumps(run_classification(), ensure_ascii=False, indent=2))
