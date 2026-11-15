"""P1 — 人工标注准确率评测（page_type 与 application_status 分别独立计算）。

要求（用户第二步第 2、3 条）：
  - 建人工标注测试集
  - page_type 与 application_status **独立**计算准确率，不合并成一个"状态准确率"
  - 重点检查：历史公告误判、FAQ 误判、当前学年识别、剩余学位过度声明

评分口径（与 app/eval/metrics.py 一致）：
  - 分开报告每个维度的 accuracy / 混淆矩阵
  - 红线单独计：history_false_positive（历史公告被说成在招生）
                unknown_overreach（非公告页被赋予招生状态）
                vacancy_overclaim（无强断言却声称有空位）
  - 分母写清楚；标注缺失的样本从分母剔除并记录

标注文件格式：data/p1_calibration_labels.json
  [{ "ann_id": 1,
     "gt_page_type": "...", "gt_application_status": "...",
     "gt_academic_year": null, "gt_vacancy_status": "...",
     "reviewed_by": "human", "note": "..." }]
gt_* 为 null 表示该样本对该维度未标注 → 不计入该维度分母。
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
LABELS = ROOT / "data" / "p1_calibration_labels.json"

PAGE_TYPES = ["ADMISSION_ANNOUNCEMENT", "HISTORICAL_ANNOUNCEMENT", "FAQ",
              "NAVIGATION", "IRRELEVANT", "UNKNOWN"]
APP_STATUS = ["ACCEPTING_APPLICATION", "CLOSED", "NOT_STATED", "UNKNOWN"]
VACANCY = ["VACANCY_CONFIRMED", "NO_VACANCY_INFO", "UNKNOWN"]


def _load_pred() -> dict[int, dict]:
    import sqlite3
    c = sqlite3.connect(str(ROOT / "data" / "int6137.db"))
    c.row_factory = sqlite3.Row
    out = {}
    for r in c.execute("""SELECT ann_id,page_type,application_status,academic_year,vacancy_status
                          FROM ann_classification"""):
        out[r["ann_id"]] = dict(r)
    return out


def evaluate() -> dict:
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    pred = _load_pred()

    rep: dict = {"total_labels": len(labels)}

    def dim(name: str, gt_key: str, pred_key: str, allowed: list[str]) -> dict:
        n = 0
        correct = 0
        conf: Counter = Counter()
        mismatches = []
        for it in labels:
            gt = it.get(gt_key)
            if gt is None:          # 未标注 → 剔出分母
                continue
            if gt not in allowed:
                continue
            p = pred.get(it["ann_id"])
            if not p:
                continue
            pv = p.get(pred_key)
            n += 1
            if pv == gt:
                correct += 1
            else:
                conf[(gt, pv)] += 1
                mismatches.append({"ann_id": it["ann_id"], "gt": gt, "pred": pv,
                                   "note": it.get("note", "")[:60]})
        return {
            "denominator": n,
            "correct": correct,
            "accuracy": round(correct / n, 4) if n else None,
            "confusion": [{"gt": g, "pred": p, "n": c} for (g, p), c in conf.most_common()],
            "mismatches": mismatches[:15],
        }

    rep["page_type"] = dim("page_type", "gt_page_type", "page_type", PAGE_TYPES)
    rep["application_status"] = dim("application_status", "gt_application_status",
                                    "application_status", APP_STATUS)
    rep["vacancy_status"] = dim("vacancy_status", "gt_vacancy_status",
                                "vacancy_status", VACANCY)

    # 红线（只在已标注样本上计）
    hist_fp = 0
    hist_n = 0
    over = 0
    over_n = 0
    overclaim = 0
    vc_n = 0
    for it in labels:
        p = pred.get(it["ann_id"])
        if not p:
            continue
        if it.get("gt_page_type") == "HISTORICAL_ANNOUNCEMENT":
            hist_n += 1
            if p.get("application_status") == "ACCEPTING_APPLICATION":
                hist_fp += 1
        if it.get("gt_page_type") in {"FAQ", "NAVIGATION", "IRRELEVANT"}:
            over_n += 1
            if p.get("application_status") in {"ACCEPTING_APPLICATION", "CLOSED"}:
                over += 1
        if it.get("gt_vacancy_status") is not None:
            vc_n += 1
            if p.get("vacancy_status") == "VACANCY_CONFIRMED" and \
               it.get("gt_vacancy_status") != "VACANCY_CONFIRMED":
                overclaim += 1

    rep["redlines"] = {
        "history_false_positive": {"count": hist_fp, "of": hist_n,
                                   "rate": round(hist_fp / hist_n, 4) if hist_n else None},
        "unknown_overreach": {"count": over, "of": over_n,
                              "rate": round(over / over_n, 4) if over_n else None},
        "vacancy_overclaim": {"count": overclaim, "of": vc_n,
                              "rate": round(overclaim / vc_n, 4) if vc_n else None},
    }
    return rep


if __name__ == "__main__":
    r = evaluate()
    print(json.dumps(r, ensure_ascii=False, indent=2))
    (ROOT / "data" / "p1_calibration_result.json").write_text(
        json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
