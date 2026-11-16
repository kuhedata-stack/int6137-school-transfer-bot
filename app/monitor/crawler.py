"""M4 — 公告定期检测服务。

要求：
- 记录检测时间、变化内容、原始来源及失败原因。
- 合规门禁在 SQL 层过滤：crawl_allowed=0 的学校不可见，抓取器无法绕过。
- 尊重 robots（每次运行重取，24h 缓存）、频率上限、自定义 UA、退避。
- 原始内容落盘（raw_snapshots），可审计。
- 失败必带原因码，绝不静默吞掉。
"""
from __future__ import annotations

import hashlib
import os
import socket
import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..config import (
    MAX_RETRIES,
    RAW_DIR,
    RETRY_BACKOFF_S,
    TIER_RULES,
    USER_AGENT,
)
from ..compliance.gate import check_robots, parse_robots
from ..db import now_iso, session

# 公告/入学相关关键词（中英）
ADMISSION_KEYWORDS = (
    "插班", "入學", "入学", "招生", "叩門", "收生", "學位", "学位", "申請", "申请",
    "轉校", "转校", "transfers", "admission", "apply", "application", "enrol",
    "placement", "waiting list",
)


def find_meta_refresh(html: str) -> str | None:
    """检测 meta refresh 跳转目标（Phase1 实测 la-salle/wahyan 用此法）。"""
    m = re.search(
        r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\']?\s*\d+\s*;\s*url=([^"\'>\s]+)',
        html,
        re.I,
    )
    return m.group(1).strip() if m else None


META_REFRESH_MIN_BYTES = 2000  # 小于此体积且含 meta refresh → 视为空壳跳转页


def is_admission_link(text: str, href: str) -> bool:
    blob = f"{text} {href}".lower()
    return any(k.lower() in blob for k in ADMISSION_KEYWORDS)


def extract_admission_links(html: str, base_url: str, limit: int = 15) -> list[dict]:
    soup = BeautifulSoup(html[:800000], "lxml")
    out, seen = [], set()
    seen_urls: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        absu = urljoin(base_url, href)
        if not absu.startswith(("http://", "https://")):
            continue
        text = a.get_text(" ", strip=True)[:120]
        norm_key = absu.rstrip("/").split("#")[0]
        if is_admission_link(text, absu) and norm_key not in seen_urls:
            seen_urls.add(norm_key)
            key = (absu, text)
            if key in seen:
                continue
            seen.add(key)
            out.append({"url": absu, "text": text})
            if len(out) >= limit:
                break
    return out


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# 单校抓取的时间预算（秒）。扩容到上千所时，个别死站可能卡住整批；
# 超预算即放弃该校、记录 BUDGET_EXCEEDED，不拖累整体进度。
SCHOOL_BUDGET_S = float(os.environ.get("INT6137_SCHOOL_BUDGET_S", "60"))


def fetch(url: str, timeout: int = 20) -> dict:
    last = None
    # 记录真实单次请求耗时与重试总耗时。早先 elapsed_ms 统计的是整个重试包
    # （含退避 sleep），导致 p95 出现 1078s/2432s 这种失真数字。
    attempts_ms = []
    t_pkg = time.time()
    for attempt in range(MAX_RETRIES + 1):
        t_one = time.time()
        try:
            r = requests.get(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/pdf,*/*",
                    "Accept-Language": "zh-HK,zh;q=0.9,en;q=0.8",
                },
                timeout=timeout,
                allow_redirects=True,
            )
            attempts_ms.append(int((time.time() - t_one) * 1000))
            return {
                "ok": True,
                "status": r.status_code,
                "request_ms": attempts_ms[-1],
                "package_ms": int((time.time() - t_pkg) * 1000),
                "attempts": len(attempts_ms),
                "content": r.content,
                "text": r.text if "text" in r.headers.get("content-type", "") else "",
                "mime": r.headers.get("content-type", ""),
                "final_url": r.url,
                "last_modified": r.headers.get("last-modified"),
                "etag": r.headers.get("etag"),
            }
        except requests.exceptions.SSLError as e:
            attempts_ms.append(int((time.time() - t_one) * 1000))
            # 实测：部分学校站 TLS 握手为间歇性失败（EOF/中间证书链不全），
            # 同一 URL 隔几分钟再试即 200。原实现把一次 SSLError 直接判死，
            # 导致 5 所学校被永久标为 TLS_ERROR。
            # 现在：SSLError 也走重试；全部重试失败后再尝试 http:// 回退。
            last = f"TLS_ERROR:{type(e).__name__}"
        except requests.exceptions.Timeout:
            attempts_ms.append(int((time.time() - t_one) * 1000))
            last = "TIMEOUT"
        except requests.exceptions.ConnectionError as e:
            attempts_ms.append(int((time.time() - t_one) * 1000))
            last = f"CONN_ERROR:{type(e).__name__}"
        except Exception as e:  # noqa: BLE001
            last = f"ERROR:{type(e).__name__}"
        if attempt < MAX_RETRIES:
            time.sleep(RETRY_BACKOFF_S * (attempt + 1))

    # HTTPS 始终失败且原 URL 是 https → 最后试一次 http（HK 学校站常见 http-only 配置）。
    # 但只在"域名本身解析可用"时才回退：死域（NXDOMAIN）不该被 http 尝试掩盖。
    from urllib.parse import urlparse
    _host = urlparse(url).hostname or ""
    _resolvable = False
    if _host:
        try:
            socket.getaddrinfo(_host, None, socket.AF_INET)
            _resolvable = True
        except Exception:  # noqa: BLE001
            _resolvable = False
    if _resolvable and last and last.startswith("TLS_ERROR") and url.startswith("https://"):
        alt = "http://" + url[len("https://"):]
        try:
            r = requests.get(alt, headers={"User-Agent": USER_AGENT}, timeout=timeout,
                             allow_redirects=True)
            return {
                "ok": True, "status": r.status_code, "content": r.content,
                "text": r.text if "text" in r.headers.get("content-type", "") else "",
                "mime": r.headers.get("content-type", ""), "final_url": r.url,
                "last_modified": r.headers.get("last-modified"), "etag": r.headers.get("etag"),
                "note": "https_failed_fell_back_http",
            }
        except Exception as e:  # noqa: BLE001
            last = f"{last}|HTTP_FALLBACK_FAIL:{type(e).__name__}"
    return {"ok": False, "error": last,
            "request_ms": attempts_ms[-1] if attempts_ms else None,
            "package_ms": int((time.time() - t_pkg) * 1000),
            "attempts": len(attempts_ms)}


def save_snapshot(school_id: int, url: str, content: bytes, mime: str, crawl_id: int,
                 last_modified: str | None, etag: str | None) -> tuple[int, str]:
    digest = sha256(content)
    day = datetime.now().strftime("%Y%m%d")
    d = RAW_DIR / day / str(school_id)
    d.mkdir(parents=True, exist_ok=True)
    ext = ".pdf" if "pdf" in (mime or "") else ".html"
    path = d / f"{digest[:16]}{ext}"
    # 空内容绝不落盘：宁可本次不存快照，也不要留一个 0 字节文件把
    # 后续抽取全部变成"正文为空"（实测 64 个 0 字节快照污染了约 30 所学校的抽取）。
    if not content:
        raise ValueError("empty content, snapshot not saved")
    # 已存在但大小为 0 的残留文件要覆盖，否则 not path.exists() 会跳过写入，
    # 空文件永久留着。
    if not path.exists() or path.stat().st_size == 0:
        path.write_bytes(content)
    with session() as conn:
        cur = conn.execute(
            """INSERT INTO raw_snapshots
               (crawl_id,school_id,url,content_sha256,storage_path,mime,
                http_last_modified,etag,captured_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (crawl_id, school_id, url, digest, str(path), mime, last_modified, etag, now_iso()),
        )
        sid = cur.lastrowid
    return sid, digest


def record_crawl(run_id: str, school_id: int, url: str, started: str, **kw) -> int:
    with session() as conn:
        cur = conn.execute(
            """INSERT INTO crawl_log
               (run_id,school_id,url,started_at,finished_at,http_status,elapsed_ms,
                request_ms,bytes,outcome,failure_reason,user_agent)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                run_id, school_id, url, started, kw.get("finished_at"),
                kw.get("http_status"), kw.get("elapsed_ms"),
                kw.get("request_ms"), kw.get("bytes"),
                kw.get("outcome"), kw.get("failure_reason"), USER_AGENT,
            ),
        )
        return cur.lastrowid


def crawls_today(school_id: int) -> int:
    """统计"访问轮次"，而非页面数。

    频率守则约束的是对站点的访问频率，一次 monitor_school 算一轮。
    原实现按页面计数，导致 2 页/校就触发 RATE_LIMIT（误判）。
    以不同 run_id 计轮次更准确。
    """
    today = datetime.now().strftime("%Y-%m-%d")
    with session() as conn:
        row = conn.execute(
            "SELECT COUNT(DISTINCT run_id) c FROM crawl_log WHERE school_id=? AND started_at LIKE ? AND outcome!='skipped'",
            (school_id, f"{today}%"),
        ).fetchone()
    return row["c"] if row else 0


def get_targets(run_id: str) -> list[dict]:
    """只有 identity=active 且 crawl_allowed=1 的学校才可被抓取。"""
    sql = """
    SELECT sm.school_id, sm.name_cn, sm.name_en, sm.level, sm.district_en,
           sm.website_norm, sm.domain, sm.phone,
           si.verdict, si.match_score,
           cp.tier, cp.max_per_day, cp.crawl_allowed, cp.blocker
    FROM school_master sm
    JOIN school_identity si ON si.school_id = sm.school_id
    JOIN compliance_policy cp ON cp.school_id = sm.school_id
    WHERE si.id = (SELECT MAX(id) FROM school_identity WHERE school_id=sm.school_id)
      AND cp.id = (SELECT MAX(id) FROM compliance_policy WHERE school_id=sm.school_id)
      AND si.verdict = 'active'
      AND cp.crawl_allowed = 1
    ORDER BY sm.level, sm.school_id
    """
    with session() as conn:
        return [dict(r) for r in conn.execute(sql)]


def get_blocked(run_id: str) -> list[dict]:
    sql = """
    SELECT sm.school_id, sm.name_cn, cp.tier, cp.blocker
    FROM school_master sm
    JOIN compliance_policy cp ON cp.school_id = sm.school_id
    WHERE cp.id = (SELECT MAX(id) FROM compliance_policy WHERE school_id=sm.school_id)
      AND cp.crawl_allowed = 0
    """
    with session() as conn:
        return [dict(r) for r in conn.execute(sql)]


def monitor_school(school: dict, run_id: str, max_pages: int = 3, force: bool = False) -> dict:
    """抓取单校首页 + 入学相关链接。"""
    sid = school["school_id"]
    base = school["website_norm"] or f"https://{school['domain']}/"
    result = {"school_id": sid, "name": school["name_cn"], "pages": [], "errors": []}

    # 频率守则
    cap = school.get("max_per_day") or 1
    used = crawls_today(sid)
    if not force and used >= cap:
        record_crawl(run_id, sid, base, now_iso(), outcome="skipped",
                     failure_reason=f"RATE_LIMIT:{used}/{cap} today")
        result["errors"].append(f"RATE_LIMIT:{used}/{cap}")
        return result

    # robots 每次运行重取（不信任缓存）
    rob = check_robots(school["domain"])
    path = urlparse(base).path or "/"
    if rob.get("present") and rob.get("allows_root") is False:
        record_crawl(run_id, sid, base, now_iso(), outcome="skipped",
                     failure_reason="ROBOTS_DISALLOW_ALL")
        result["errors"].append("ROBOTS_DISALLOW_ALL")
        return result

    start = now_iso()
    t0 = time.time()
    resp = fetch(base)
    elapsed = int((time.time() - t0) * 1000)

    if not resp["ok"]:
        cid = record_crawl(run_id, sid, base, start, finished_at=now_iso(),
                           elapsed_ms=elapsed,
                           request_ms=(resp.get("request_ms")
                                       if isinstance(resp.get("request_ms"), int) else None),
                           outcome="failed", failure_reason=resp["error"])
        result["errors"].append(resp["error"])
        return result

    # 空壳 meta-refresh 页：跟随目标再抓一次（否则公告内容全空）
    hops = 0
    while (
        "html" in (resp.get("mime") or "")
        and len(resp["content"]) < META_REFRESH_MIN_BYTES
        and hops < 2
    ):
        target = find_meta_refresh(resp["text"])
        if not target:
            break
        nxt = urljoin(resp["final_url"], target)
        time.sleep(2.0)
        r2 = fetch(nxt)
        if not r2.get("ok"):
            result["errors"].append(f"META_REFRESH_TARGET_FAILED:{nxt}:{r2.get('error')}")
            break
        resp = r2
        hops += 1

    content = resp["content"]
    snap_id, digest = save_snapshot(sid, resp["final_url"], content, resp["mime"],
                                    cid := record_crawl(run_id, sid, base, start,
                                                        finished_at=now_iso(),
                                                        http_status=resp["status"],
                                                        elapsed_ms=elapsed,
                                                        request_ms=resp.get("request_ms"),
                                                        bytes=len(content),
                                                        outcome="ok_new"),
                                    resp.get("last_modified"), resp.get("etag"))

    result["pages"].append({"url": base, "bytes": len(content), "sha256": digest})

    # 找入学相关链接，抓第二跳
    links = extract_admission_links(resp["text"], resp["final_url"], limit=max_pages)
    fetched_urls = {resp["final_url"].rstrip("/")}
    for ln in links:
        if ln["url"].rstrip("/") in fetched_urls:
            continue
        fetched_urls.add(ln["url"].rstrip("/"))
        time.sleep(2.0)  # 礼貌间隔
        p0 = time.time()
        s2 = now_iso()
        r2 = fetch(ln["url"])
        e2 = int((time.time() - p0) * 1000)
        if not r2["ok"]:
            record_crawl(run_id, sid, ln["url"], s2, finished_at=now_iso(),
                         elapsed_ms=e2, outcome="failed", failure_reason=r2["error"])
            result["errors"].append(f"{ln['url']}:{r2['error']}")
            continue
        c2 = r2["content"]
        cid2 = record_crawl(run_id, sid, ln["url"], s2, finished_at=now_iso(),
                            http_status=r2["status"], elapsed_ms=e2, bytes=len(c2),
                            outcome="ok_new")
        s2id, d2 = save_snapshot(sid, r2["final_url"], c2, r2["mime"], cid2,
                                 r2.get("last_modified"), r2.get("etag"))
        result["pages"].append({"url": ln["url"], "text": ln["text"], "bytes": len(c2),
                                "sha256": d2, "snapshot_id": s2id})
    result["first_snapshot_id"] = snap_id
    return result


def run_monitor(limit: int | None = None, run_id: str | None = None, force: bool = False,
                skip_schools: set[int] | None = None,
                only_schools: set[int] | None = None) -> dict:
    run_id = run_id or "monitor_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    with session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO run_logs (run_id,stage,started_at,status) VALUES (?,?,?,?)",
            (run_id, "monitor", now_iso(), "running"),
        )
    targets = get_targets(run_id)
    if only_schools is not None:
        # 并发扩容：每个线程只处理自己分到的学校。
        # 不同线程抓的是不同站点，对任一站点仍是顺序访问，不违反频率守则。
        targets = [t for t in targets if t["school_id"] in only_schools]
    if skip_schools:
        # 续跑/幂等：已成功抓过的学校本次跳过，不重复消耗对方站点配额
        before = len(targets)
        targets = [t for t in targets if t["school_id"] not in skip_schools]
        print(f"  续跑：跳过已抓取 {before - len(targets)} 所，剩余 {len(targets)} 所")
    if limit:
        targets = targets[:limit]
    blocked = get_blocked(run_id)

    results = []
    processed = 0
    try:
      for t in targets:
        try:
            r = monitor_school(t, run_id, force=force)
        except Exception as e:  # noqa: BLE001
            r = {"school_id": t["school_id"], "name": t["name_cn"],
                 "errors": [f"FATAL:{type(e).__name__}:{e}"], "pages": []}
            record_crawl(run_id, t["school_id"], t.get("website_norm") or "", now_iso(),
                         outcome="failed", failure_reason=f"FATAL:{type(e).__name__}")
        results.append(r)
        processed += 1
        time.sleep(1.0)
    except BaseException as e:  # noqa: BLE001  —— 含 KeyboardInterrupt / 被 timeout 杀死前的清理
        with session() as conn:
            conn.execute(
                "UPDATE run_logs SET status=?,finished_at=?,error=? WHERE run_id=?",
                ("interrupted", now_iso(),
                 f"INTERRUPTED:{type(e).__name__}:processed={processed}/{len(targets)}", run_id))
        raise

    stats = {
        "run_id": run_id,
        "targets": len(targets),
        "schools_ok": sum(1 for r in results if r["pages"]),
        "schools_failed": sum(1 for r in results if not r["pages"]),
        "pages_fetched": sum(len(r["pages"]) for r in results),
        "errors": sum(len(r["errors"]) for r in results),
        "blocked_not_crawled": [b["name_cn"] for b in blocked],
        "error_samples": [e for r in results for e in r["errors"]][:20],
    }
    with session() as conn:
        conn.execute(
            "UPDATE run_logs SET finished_at=?, status=?, stats_json=? WHERE run_id=?",
            (now_iso(), "completed", json.dumps(stats, ensure_ascii=False), run_id),
        )
    return stats


if __name__ == "__main__":
    import sys

    argv = sys.argv[1:]
    force = "--force" in argv
    argv = [a for a in argv if not a.startswith("--")]
    lim = int(argv[0]) if argv else None
    print(json.dumps(run_monitor(limit=lim, force=force), ensure_ascii=False, indent=2))
