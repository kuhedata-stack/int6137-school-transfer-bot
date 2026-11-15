"""P1 要求 8 — 统一评分口径（所有批次必须用此模块计算，禁止各批自定分母）。

本模块是唯一口径来源。任何报告中的"准确率/漏提率/误提率/编造率"
都必须由这里产出，以确保跨批次可比。

=== 定义与分母 ===

对字段级评估（ground truth = 人工逐条核对原文后确定的标准答案）：
  样本单位：一个 (公告, 字段) 对。
  分母 N = 参与评估的全部 (公告, 字段) 对数量，包含 GT 为 null 的对。
  分母 N_present = GT 非 null 的对数量（"原文确有该值"）。
  分母 N_absent  = GT 为 null 的对数量（"原文未载"）。

  OK                 N 中预测==GT 的数量（含 GT=null 且预测=null）
  MISS               GT 非 null，预测为 null（漏提）→ 分母 N_present
  FALSE_POSITIVE     GT 为 null，预测非 null 且值不在原文（误提/编造）→ 分母 N_absent
  JUDGMENT_DIFF      GT 为 null，预测非 null 但值可在原文定位（口径分歧，非编造）→ 分母 N_absent
  WRONG_CANDIDATE    GT 非 null，预测非 null，值可在原文定位但选错 → 分母 N_present
  FABRICATED         GT 任意，预测非 null 且值在原文完全找不到（红线）→ 分母 N

  recall_on_present     = OK_present / N_present        （有值字段的召回）
  miss_rate             = MISS / N_present              （漏提率）
  wrong_candidate_rate  = WRONG_CANDIDATE / N_present   （选错率）
  fabrication_rate      = FABRICATED / N                （编造率，红线指标）
  accuracy_overall      = OK / N                        （含 null 判定的整体准确率）

=== null 的处理（关键约定） ===
  1. GT=null 且预测=null 记为 OK，不记入漏提。
     "原文没写、系统也没写"是正确的行为，不是缺陷。
  2. GT=null 且预测非 null 分两种情况，绝不合并：
       - 值在原文可定位 → JUDGMENT_DIFF（口径问题，可复核）
       - 值在原文找不到 → FABRICATED（编造，红线）
     历史上把这两种合并成"幻觉率"，导致误判（见 P0 报告）。
  3. 预测为 "UNKNOWN"、GT 也是 "UNKNOWN" → OK。
     UNKNOWN 不是 null，它是"已判定为无法确定"的有效结论。
  4. 任何字段的预测为 null 时，其 status 必须为 SOURCE_MISSING 或
     EXTRACT_FAILED；不允许 status=VALID 而 value=null。

=== 状态字段专项口径 ===
  分母 = 人工标注的页面数（按页面类型分层）。
  额外两个红线指标（必须为 0）：
    unknown_overreach  GT=UNKNOWN 但预测为 ACCEPTING_APPLICATION 或 VACANCY_CONFIRMED
                       → 对不承载招生语义的页面声称在招生
    vacancy_overclaim  预测=VACANCY_CONFIRMED 但 GT≠VACANCY_CONFIRMED
                       → 把"接受申请"说成"确认有空位"
"""
from __future__ import annotations

import json
import re
from pathlib import Path

YEARRE = re.compile(r"(20\d{2})\s*[-/–~]\s*(20\d{2}|\d{2})")


def norm(field: str, v):
    if v is None:
        return None
    s = str(v).strip()
    if s in {"", "None", "null"}:
        return None
    if field == "phone":
        d = re.sub(r"\D", "", s)
        return d[3:] if d.startswith("852") and len(d) == 11 else d
    if field == "grade":
        return s.upper().replace(" ", "")
    if field == "school_year":
        m = YEARRE.search(s)
        if m:
            y1 = m.group(1)
            y2 = m.group(2) if len(m.group(2)) == 4 else y1[:2] + m.group(2)
            return f"{y1}-{y2}"
    if field == "deadline":
        m = re.search(r"(20\d{2})-(\d{2})-(\d{2})", s)
        if m:
            return m.group(0)
    return s


def traceable(field: str, value, text: str) -> bool:
    """值能否在原文定位（区分编造与口径分歧）。"""
    if value is None:
        return True
    s = str(value).strip()
    import unicodedata
    fold = lambda x: unicodedata.normalize("NFKC", re.sub(r"[ \t\u00a0\u3000]+", " ", str(x))).lower()
    ftext = fold(text)
    if field == "school_year":
        m = YEARRE.search(s)
        if not m:
            return False
        y1 = m.group(1)
        y2 = m.group(2) if len(m.group(2)) == 4 else y1[:2] + m.group(2)
        return any(f"{y1}{sep}{y2v}" in ftext or f"{y1}{sep}{y2v[2:]}" in ftext
                   for sep in "-/–~" for _ in [0]) or \
               any(f"{y1}{sep}{y2[2:]}" in ftext for sep in "-/–~")
    if field == "phone":
        d = re.sub(r"\D", "", s)
        return d in re.sub(r"\D", "", text)
    if field == "grade":
        parts = re.findall(r"[PS]\d", s.upper())
        cn = "一二三四五六"
        def forms(g):
            pre, num = g[0], int(g[1])
            return [g, ("小" if pre == "P" else "中") + cn[num - 1],
                    ("primary " if pre == "P" else "form ") + str(num),
                    ("primary " if pre == "P" else "secondary ") + str(num)]
        if len(parts) >= 2:
            return all(any(f in ftext for f in forms(g)) for g in parts)
        return any(f in ftext for f in forms(parts[0])) if parts else s.lower() in ftext
    if field in {"announcement_status", "application_method"}:
        return True
    if field == "deadline":
        if s in {"OPEN_START", "TBA", "CLOSED"}:
            return True
        m = re.search(r"(20\d{2})-(\d{2})-(\d{2})", s)
        if not m:
            return False
        y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
        MON = ["january","february","march","april","may","june","july",
               "august","september","october","november","december"]
        pats = [f"{y}年{mo}月{d}日", f"{y}-{mo:02d}-{d:02d}", f"{y}/{mo}/{d}",
                f"{d}/{mo}/{y}", f"{d}-{mo}-{y}", f"{y}年{mo}月", f"{mo}月{d}日",
                f"{d} {MON[mo-1]} {y}", f"{d} {MON[mo-1]}", f"{d}/{mo}/{y}"]
        return any(p in ftext for p in pats)
    return s.lower() in ftext


def classify(gt, pred, field, text):
    g, p = norm(field, gt), norm(field, pred)
    if g is None and p is None:
        return "OK"
    if g is None and p is not None:
        return "JUDGMENT_DIFF" if traceable(field, p, text) else "FABRICATED"
    if g is not None and p is None:
        return "MISS"
    if g == p:
        return "OK"
    return "WRONG_CANDIDATE" if traceable(field, p, text) else "FABRICATED"


def score(records: list[dict]) -> dict:
    """records: [{field, gt, pred, text}]  → 统一口径指标"""
    T = {k: 0 for k in ("OK", "MISS", "WRONG_CANDIDATE", "JUDGMENT_DIFF", "FABRICATED")}
    n_present = n_absent = 0
    ok_present = 0
    for r in records:
        g = norm(r["field"], r["gt"])
        v = classify(r["gt"], r["pred"], r["field"], r.get("text", ""))
        T[v] += 1
        if g is None:
            n_absent += 1
        else:
            n_present += 1
            if v == "OK":
                ok_present += 1
    N = len(records)
    return {
        "N": N, "N_present": n_present, "N_absent": n_absent,
        **T,
        "accuracy_overall": round(T["OK"] / N, 4) if N else None,
        "recall_on_present": round(ok_present / n_present, 4) if n_present else None,
        "miss_rate": round(T["MISS"] / n_present, 4) if n_present else None,
        "wrong_candidate_rate": round(T["WRONG_CANDIDATE"] / n_present, 4) if n_present else None,
        "fabrication_rate": round(T["FABRICATED"] / N, 4) if N else None,
        "false_positive_rate_on_absent": round(
            (T["FABRICATED"] + T["JUDGMENT_DIFF"]) / n_absent, 4) if n_absent else None,
    }


def score_status(rows: list[dict]) -> dict:
    """rows: [{page_type, gt_status, pred_status}]"""
    RED_LINE = {"UNKNOWN"}
    T = {}
    by_type = {}
    over = overclaim = 0
    for r in rows:
        key = f"{r['gt_status']}->{r['pred_status']}"
        T[key] = T.get(key, 0) + 1
        b = by_type.setdefault(r["page_type"], {"n": 0, "correct": 0})
        b["n"] += 1
        if r["gt_status"] == r["pred_status"]:
            b["correct"] += 1
        if r["gt_status"] in RED_LINE and r["pred_status"] in {"ACCEPTING_APPLICATION", "VACANCY_CONFIRMED"}:
            over += 1
        if r["pred_status"] == "VACANCY_CONFIRMED" and r["gt_status"] != "VACANCY_CONFIRMED":
            overclaim += 1
    n = len(rows)
    correct = sum(b["correct"] for b in by_type.values())
    for b in by_type.values():
        b["accuracy"] = round(b["correct"] / b["n"], 4) if b["n"] else None
    return {
        "N": n, "correct": correct,
        "accuracy": round(correct / n, 4) if n else None,
        "unknown_overreach": over,
        "vacancy_overclaim": overclaim,
        "by_page_type": by_type,
        "confusion": T,
    }
