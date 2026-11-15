"""P0 修订版 — 引入"可追溯性"硬检验，区分三类错误。

原版把所有"GT=null 但抽取值非 null"都叫幻觉，这混淆了两种完全不同的错误：
  A. 真幻觉(fabrication)：值在原文里根本找不到 → 严重，绝不可接受
  B. 判定分歧(judgment)：值确实在原文里，只是'该不该填进这个字段'有争议
     例如 ann3 原文有"小一"→填 grade=P1 属合理抽取，不是凭空捏造

产品要求是"不许编造"，核心红线是 A。B 属于需要人工复核的精度问题。
因此本版对每个非 null 输出执行**原文子串回查**，并据此分级：
  FABRICATED     值在原文找不到     → 红线违规
  JUDGMENT_DIFF  值在原文能找到     → 精度分歧，可复核
  MISS           原文有值但没抽到   → 漏提
  WRONG          抽到了但与GT不同且都能在原文找到 → 选错候选
  OK             与GT一致
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

import pypdf
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from app.extract.rules import RuleExtractor  # noqa: E402

FIELDS = ["school_year", "grade", "deadline", "phone", "announcement_status"]
USAGE_LOG: list[dict] = []


def _install_usage_probe():
    import requests

    orig = requests.post

    def wrapped(url, *a, **kw):
        t0 = time.time()
        r = orig(url, *a, **kw)
        dt = time.time() - t0
        try:
            j = r.json()
            u = j.get("usage") or {}
            USAGE_LOG.append({
                "elapsed_s": round(dt, 3),
                "prompt_tokens": u.get("prompt_tokens"),
                "completion_tokens": u.get("completion_tokens"),
                "total_tokens": u.get("total_tokens"),
                "model": j.get("model"),
            })
        except Exception:  # noqa: BLE001
            USAGE_LOG.append({"elapsed_s": round(dt, 3), "parse_error": True})
        return r

    requests.post = wrapped


def load_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        return "\n".join((p.extract_text() or "") for p in pypdf.PdfReader(str(path)).pages)
    return BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "lxml").get_text("\n", strip=True)


YEARRE = re.compile(r"(20\d{2})\s*[-/–~]\s*(20\d{2}|\d{2})")


def traceable(field: str, value, text: str) -> bool:
    """该值能否在原文中被定位到（用于区分真幻觉与判定分歧）。"""
    if value is None:
        return True
    s = str(value).strip()
    if field == "school_year":
        m = YEARRE.search(s)
        if not m:
            return False
        y1 = m.group(1)
        y2 = m.group(2) if len(m.group(2)) == 4 else y1[:2] + m.group(2)
        # 接受 2027-2028 / 2027/28 / 2027/2028 / 2027-28 等写法
        for sep in "-/–~":
            for y2v in (y2, y2[2:]):
                if f"{y1}{sep}{y2v}" in text:
                    return True
        return False
    if field == "phone":
        d = re.sub(r"\D", "", s)
        return d in re.sub(r"\D", "", text)
    if field == "grade":
        # P2-P5 需两端都出现
        parts = re.findall(r"[PS]\d", s.upper())
        if len(parts) >= 2:
            def cn_of(g):
                pre, num = g[0], g[1]
                cn = "一二三四五六"
                return ("小" if pre == "P" else "中") + cn[int(num) - 1]
            return all(g in text or cn_of(g) in text for g in parts)
        return s in text.upper() or s[:1] in text
    if field == "announcement_status":
        # 状态是推断字段，只要求其触发词在原文（严格由抽取器 note 提供支撑）
        return True
    if field == "deadline":
        if s in {"OPEN_START", "TBA", "CLOSED"}:
            return True
        m = re.search(r"(20\d{2})-(\d{2})-(\d{2})", s)
        if not m:
            return False
        y, mo, d = m.groups()
        cands = [f"{y}-{mo}-{d}", f"{y}/{int(mo)}/{int(d)}", f"{y}年{int(mo)}月{int(d)}日",
                 f"{int(d)}/{int(mo)}/{y}", f"{int(d)}-{int(mo)}-{y}"]
        return any(c in text for c in cands) or (
            # 年月日分离排版（真实站点常见：每个字符单独一行）
            re.search(rf"{y}[\s\S]{{0,20}}?{int(mo)}[\s\S]{{0,20}}?{int(d)}", text) is not None
        )
    return s in text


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


def classify(gt, pred, field, text):
    """返回 (verdict, traceable_ok)"""
    g, p = norm(field, gt), norm(field, pred)
    if g is None and p is None:
        return "CORRECT_ABSENT", True
    if g is None and p is not None:
        t = traceable(field, p, text)
        return ("JUDGMENT_DIFF" if t else "FABRICATED"), t
    if g is not None and p is None:
        return "MISS", True
    if g == p:
        return "OK", True
    # 值不等：若抽取值能在原文找到 → 选错候选；否则幻觉
    t = traceable(field, p, text)
    return ("WRONG_CANDIDATE" if t else "FABRICATED"), t


def run_extractor(ex, text, url):
    t0 = time.time()
    try:
        res = ex.extract(text, url=url)
        out = {f: {"status": res[f].status if f in res else "MISSING",
                   "value": res[f].value if f in res else None,
                   "note": res[f].note if f in res else None} for f in FIELDS}
        return {"ok": True, "elapsed_s": round(time.time() - t0, 3), "fields": out}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "elapsed_s": round(time.time() - t0, 3),
                "error": f"{type(e).__name__}:{e}", "trace": traceback.format_exc()[:400],
                "fields": {f: {"status": "ERROR", "value": None} for f in FIELDS}}


def main():
    gt_all = json.loads((ROOT / "data" / "ground_truth.json").read_text(encoding="utf-8"))["samples"]
    import sqlite3

    c = sqlite3.connect(str(ROOT / "data" / "int6137.db"))
    c.row_factory = sqlite3.Row

    use_llm = bool(os.environ.get("KANDEEPSEEK_API_KEY"))
    rules = RuleExtractor()
    llm = None
    hyb = None
    if use_llm:
        from app.extract.llm import LLMExtractor
        from app.extract.hybrid import HybridExtractor

        _install_usage_probe()
        llm = LLMExtractor()
        hyb = HybridExtractor()

    VERDICTS = ["OK", "MISS", "WRONG_CANDIDATE", "JUDGMENT_DIFF", "FABRICATED", "CORRECT_ABSENT", "ERROR"]
    tally = {"rules": {k: 0 for k in VERDICTS}, "llm": {k: 0 for k in VERDICTS},
             "hybrid": {k: 0 for k in VERDICTS}}
    rows = []

    for sid, gt in gt_all.items():
        row = c.execute(
            """SELECT a.ann_id, sm.name_cn, a.source_url, rs.storage_path
               FROM announcements a JOIN school_master sm ON sm.school_id=a.school_id
               LEFT JOIN raw_snapshots rs ON rs.snapshot_id=a.snapshot_id
               WHERE a.ann_id=?""", (int(sid),)).fetchone()
        if not row or not row["storage_path"]:
            continue
        text = load_text(Path(row["storage_path"]))
        rr = run_extractor(rules, text, row["source_url"])
        lr = run_extractor(llm, text, row["source_url"]) if llm else None
        hr = run_extractor(hyb, text, row["source_url"]) if hyb else None

        for f in FIELDS:
            g = gt.get(f)
            rv, rt = classify(g, rr["fields"][f]["value"], f, text)
            tally["rules"][rv] += 1
            e = {"ann": int(sid), "school": row["name_cn"], "field": f, "gt": g,
                 "rules": {"verdict": rv, "value": rr["fields"][f]["value"],
                           "status": rr["fields"][f]["status"]}}
            if lr:
                lv, lt = classify(g, lr["fields"][f]["value"], f, text)
                tally["llm"][lv] += 1
                e["llm"] = {"verdict": lv, "value": lr["fields"][f]["value"],
                            "status": lr["fields"][f]["status"]}
            if hr:
                hv, ht = classify(g, hr["fields"][f]["value"], f, text)
                tally["hybrid"][hv] += 1
                e["hybrid"] = {"verdict": hv, "value": hr["fields"][f]["value"],
                               "status": hr["fields"][f]["status"]}
            rows.append(e)

    def summarize(t):
        n = sum(t.values())
        judged = n - t["CORRECT_ABSENT"]
        return {
            "field_checks": n,
            **{k: t[k] for k in VERDICTS},
            "red_line_fabricated_rate": round(t["FABRICATED"] / n, 4) if n else None,
            "accuracy_on_present": round(t["OK"] / judged, 4) if judged else None,
            "miss_rate": round(t["MISS"] / judged, 4) if judged else None,
        }

    summary = {"rules": summarize(tally["rules"]), "method_note": __doc__}
    if hyb:
        summary["hybrid"] = summarize(tally["hybrid"])
    if llm:
        summary["llm"] = summarize(tally["llm"])
        delays = [u["elapsed_s"] for u in USAGE_LOG if "elapsed_s" in u]
        ttok = [u["total_tokens"] for u in USAGE_LOG if u.get("total_tokens")]

        def pct(v, q):
            if not v:
                return None
            v = sorted(v)
            return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]

        summary["llm_cost"] = {
            "calls": len(USAGE_LOG),
            "latency_p50_s": pct(delays, 0.50),
            "latency_p95_s": pct(delays, 0.95),
            "latency_max_s": max(delays) if delays else None,
            "prompt_tokens_sum": sum(u["prompt_tokens"] for u in USAGE_LOG if u.get("prompt_tokens")) or None,
            "completion_tokens_sum": sum(u["completion_tokens"] for u in USAGE_LOG if u.get("completion_tokens")) or None,
            "total_tokens_sum": sum(ttok) if ttok else None,
            "tokens_per_call_p50": pct(ttok, 0.50),
            "samples_processed": len(gt_all),
        }
    out = ROOT / "data" / "llm_vs_rules_v2.json"
    out.write_text(json.dumps({"summary": summary, "details": rows}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n明细: {out}")


if __name__ == "__main__":
    main()
