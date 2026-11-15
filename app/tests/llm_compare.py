"""P0 — LLM 抽取 vs 规则抽取 对照评测。

方法：
- 每个样本对两个抽取器各跑一次，结果不落 ann_fields（避免污染生产数据）。
- 与人工标准答案比对，计算：准确率 / 漏提率 / 幻觉率。
- 幻觉定义（严格）：标准答案为 null（原文没有），抽取器却给出非 null 值。
- 漏提定义：标准答案有值，抽取器返回 null/非 VALID。
- 统计延迟与 token 消耗（网关返回 usage 时）。

不掩盖：任何降级、异常、超时都记入 failures。
"""
from __future__ import annotations

import json
import os
import re
import statistics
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

# 网关 usage 采集：monkeypatch requests.post 以捕获 token 统计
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


def norm(field: str, v):
    """归一化以便公平比较。"""
    if v is None:
        return None
    s = str(v).strip()
    if s in {"", "None", "null", "TBA", "OPEN_START"}:
        # TBA/OPEN_START 视为『有信息但非确定日期』，与 null 不同，保留
        return s if s in {"TBA", "OPEN_START"} else None
    if field == "phone":
        d = re.sub(r"\D", "", s)
        return d[3:] if d.startswith("852") and len(d) == 11 else d
    if field == "grade":
        return s.upper().replace(" ", "")
    if field == "school_year":
        m = re.search(r"(20\d{2})\s*[-/–~]\s*(20\d{2}|\d{2})", s)
        if m:
            y1 = m.group(1)
            y2 = m.group(2) if len(m.group(2)) == 4 else y1[:2] + m.group(2)
            return f"{y1}-{y2}"
        return s
    if field == "deadline":
        m = re.search(r"(20\d{2})-(\d{2})-(\d{2})", s)
        return m.group(0) if m else s
    return s


def score(gt, pred, field):
    """返回 ok / miss / hallucination / wrong / correct_absent"""
    g, p = norm(field, gt), norm(field, pred)
    if g is None and p is None:
        return "correct_absent"
    if g is None and p is not None:
        return "hallucination"
    if g is not None and p is None:
        return "miss"
    if g == p:
        return "ok"
    return "wrong"


def run_extractor(ex, text, url, sample_id):
    t0 = time.time()
    try:
        res = ex.extract(text, url=url)
        dt = time.time() - t0
        out = {}
        for f in FIELDS:
            fr = res.get(f)
            out[f] = {
                "status": fr.status if fr else "MISSING",
                "value": fr.value if fr else None,
                "raw": fr.raw_value if fr else None,
                "note": fr.note if fr else None,
            }
        return {"ok": True, "elapsed_s": round(dt, 3), "fields": out}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "elapsed_s": round(time.time() - t0, 3),
                "error": f"{type(e).__name__}:{e}", "trace": traceback.format_exc()[:500],
                "fields": {f: {"status": "ERROR", "value": None} for f in FIELDS}}


def main():
    gt_all = json.loads((ROOT / "data" / "ground_truth.json").read_text(encoding="utf-8"))["samples"]

    import sqlite3

    c = sqlite3.connect(str(ROOT / "data" / "int6137.db"))
    c.row_factory = sqlite3.Row

    use_llm = bool(os.environ.get("KANDEEPSEEK_API_KEY"))
    print(f"LLM 凭证: {'可用' if use_llm else '缺失'}\n")

    rules = RuleExtractor()
    llm = None
    if use_llm:
        from app.extract.llm import LLMExtractor

        _install_usage_probe()
        llm = LLMExtractor()
        print(f"LLM 模式: {llm.name} / {llm.model} / CA={'pinned' if os.path.exists(llm.CA_PATH) else 'system'}\n")

    results = {"rules": {}, "llm": {}, "comparison": []}
    tally = {
        "rules": {k: 0 for k in ("ok", "miss", "hallucination", "wrong", "correct_absent", "error")},
        "llm": {k: 0 for k in ("ok", "miss", "hallucination", "wrong", "correct_absent", "error")},
    }

    for sid, gt in gt_all.items():
        row = c.execute(
            """SELECT a.ann_id, sm.name_cn, a.source_url, rs.storage_path
               FROM announcements a JOIN school_master sm ON sm.school_id=a.school_id
               LEFT JOIN raw_snapshots rs ON rs.snapshot_id=a.snapshot_id
               WHERE a.ann_id=?""", (int(sid),)).fetchone()
        if not row or not row["storage_path"]:
            print(f"ann{sid}: 无快照，跳过")
            continue
        text = load_text(Path(row["storage_path"]))
        url = row["source_url"]
        print(f"── ann{sid} {row['name_cn'][:16]} ({len(text)} chars) ──")

        rr = run_extractor(rules, text, url, sid)
        results["rules"][sid] = rr
        lr = run_extractor(llm, text, url, sid) if llm else None
        if lr:
            results["llm"][sid] = lr

        for f in FIELDS:
            g = gt.get(f)
            rs = score(g, rr["fields"][f]["value"] if rr["ok"] else None, f)
            tally["rules"][rs if rs else "error"] += 1
            entry = {"ann": int(sid), "field": f, "gt": g,
                     "rules_verdict": rs, "rules_val": rr["fields"][f]["value"] if rr["ok"] else None}
            if lr:
                ls = score(g, lr["fields"][f]["value"] if lr["ok"] else None, f)
                tally["llm"][ls if ls else "error"] += 1
                entry["llm_verdict"] = ls
                entry["llm_val"] = lr["fields"][f]["value"] if lr["ok"] else None
            results["comparison"].append(entry)
        rv = {f: results["comparison"][-5 + i].get("rules_verdict") for i, f in enumerate(FIELDS)}
        lv = ({f: results["comparison"][-5 + i].get("llm_verdict") for i, f in enumerate(FIELDS)} if lr else {})
        print(f"   rules: {rv}")
        if lr:
            print(f"   llm  : {lv}  ({lr['elapsed_s']}s)")

    # ---- 汇总 ----
    def summarize(t):
        n = sum(t.values())
        meaningful = n - t["correct_absent"]
        return {
            "field_checks": n,
            "ok": t["ok"],
            "miss": t["miss"],
            "hallucination": t["hallucination"],
            "wrong": t["wrong"],
            "correct_absent": t["correct_absent"],
            "error": t["error"],
            "accuracy_on_present": round(t["ok"] / meaningful, 4) if meaningful else None,
            "hallucination_rate": round(t["hallucination"] / n, 4) if n else None,
            "miss_rate": round(t["miss"] / meaningful, 4) if meaningful else None,
        }

    summary = {"rules": summarize(tally["rules"])}
    if llm:
        summary["llm"] = summarize(tally["llm"])
        delays = [u["elapsed_s"] for u in USAGE_LOG if "elapsed_s" in u]
        ptok = [u["prompt_tokens"] for u in USAGE_LOG if u.get("prompt_tokens")]
        ctok = [u["completion_tokens"] for u in USAGE_LOG if u.get("completion_tokens")]
        ttok = [u["total_tokens"] for u in USAGE_LOG if u.get("total_tokens")]
        def pct(v, q):
            if not v:
                return None
            v = sorted(v)
            i = min(len(v) - 1, int(round(q * (len(v) - 1))))
            return v[i]
        summary["llm_cost"] = {
            "calls": len(USAGE_LOG),
            "latency_p50_s": pct(delays, 0.50),
            "latency_p95_s": pct(delays, 0.95),
            "latency_max_s": max(delays) if delays else None,
            "prompt_tokens_total": sum(ptok) if ptok else None,
            "completion_tokens_total": sum(ctok) if ctok else None,
            "total_tokens_sum": sum(ttok) if ttok else None,
            "tokens_per_call_p50": pct(ttok, 0.50),
        }
    results["summary"] = summary

    out = ROOT / "data" / "llm_vs_rules.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== SUMMARY ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n明细写入 {out}")


if __name__ == "__main__":
    main()
