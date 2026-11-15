"""M3 — 合规门禁层。

任务要求：对禁止机器人访问、要求授权或存在反爬挑战的页面，不执行自动抓取。

这是门禁而非建议：crawl_allowed=0 的学校在采集层不可见（SQL 层过滤）。
Phase 1 实测的三类阻塞必须落到 D 级：
  - robots 明确 Disallow: / （MPS）
  - Cloudflare Managed Challenge 403（CKY）
  - 站点不可达 / NXDOMAIN
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import requests

from ..config import TIER_RULES, USER_AGENT
from ..db import now_iso, session

ROBOTS_CACHE_TTL_S = 86400  # 24h，每次抓取前仍会检查


def parse_robots(txt: str, path: str = "/") -> dict:
    """极简 robots 解析：判断 '*' 组是否允许该路径。"""
    if not txt.strip():
        return {"present": False, "allows_root": True, "crawl_delay": None, "raw": ""}

    groups: list[dict] = []
    cur: dict | None = None
    for line in txt.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            # 空行终止当前组（RFC 9309 §2.1）
            if cur is not None:
                cur["closed"] = True
            continue
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key, val = key.strip().lower(), val.strip()
        if key == "user-agent":
            if cur is None or cur.get("closed"):
                cur = {"agents": [], "disallow": [], "allow": [], "crawl_delay": None, "closed": False}
                groups.append(cur)
            cur["agents"].append(val.lower())
        elif key in {"disallow", "allow"} and cur is not None:
            cur[key].append(val)
        elif key == "crawl-delay" and cur is not None:
            try:
                cur["crawl_delay"] = float(val)
            except ValueError:
                pass
        elif key not in {"user-agent", "disallow", "allow", "crawl-delay", "sitemap", "host"}:
            if cur is not None:
                cur["closed"] = True

    star = next((g for g in groups if "*" in g["agents"]), None)
    if star is None:
        # 无 '*' 段：按通行惯例视为不限制（但记录，供人工判断）
        return {
            "present": True,
            "allows_root": True,
            "no_star_group": True,
            "crawl_delay": None,
            "raw": txt[:4000],
        }

    # RFC 9309：最长匹配优先；'/' 作为前缀匹配任何路径。
    # Disallow: /  => 全站禁止（除非有更长的 Allow 覆盖该路径）。
    best_len = -1
    allow_path = True
    for d in star["disallow"]:
        if d and path.startswith(d) and len(d) > best_len:
            best_len, allow_path = len(d), False
    for a in star["allow"]:
        if a and path.startswith(a) and len(a) >= best_len:
            best_len, allow_path = len(a), True
    return {
        "present": True,
        "allows_root": allow_path,
        "disallow": star["disallow"][:20],
        "allow": star["allow"][:20],
        "crawl_delay": star["crawl_delay"],
        "raw": txt[:4000],
    }


def check_robots(domain: str) -> dict:
    try:
        r = _get_with_fallback([
            f"https://www.{domain}/robots.txt",
            f"https://{domain}/robots.txt",
            f"http://www.{domain}/robots.txt",
            f"http://{domain}/robots.txt",
        ], timeout=15)
        if r.status_code == 404:
            return {"present": False, "allows_root": True, "status": 404, "raw": ""}
        if r.status_code >= 400:
            return {"present": False, "allows_root": True, "status": r.status_code, "raw": ""}
        return {**parse_robots(r.text), "status": r.status_code}
    except Exception as e:  # noqa: BLE001
        return {
            "present": False,
            "allows_root": True,
            "status": None,
            "error": f"{type(e).__name__}",
            "raw": "",
        }


def _get_with_fallback(urls: list[str], timeout: int = 20):
    """依次尝试多个 URL 变体（裸域 -> www -> http），返回首个成功响应或最后异常。"""
    last = None
    for u in urls:
        for attempt in range(2):
            try:
                return requests.get(u, headers={"User-Agent": USER_AGENT}, timeout=timeout)
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(1.0)
    raise last if last else RuntimeError("no url tried")


def detect_anti_bot(domain: str) -> dict:
    """探测反爬挑战。裸域不可达时回退 www / http（Phase1 实测 kings/spcc 均需此法）。"""
    try:
        r = _get_with_fallback([
            f"https://www.{domain}/",
            f"https://{domain}/",
            f"http://www.{domain}/",
            f"http://{domain}/",
        ])
        mitigated = r.headers.get("cf-mitigated", "")
        server = r.headers.get("server", "")
        body = r.text[:5000].lower()
        if r.status_code in (403, 503) and (
            "challenge" in mitigated.lower()
            or "just a moment" in body
            or "cf-challenge" in body
            or "cloudflare" in server.lower()
        ):
            return {"anti_bot": "cloudflare_challenge", "status": r.status_code}
        if r.status_code == 403:
            return {"anti_bot": "forbidden_403", "status": r.status_code}
        if r.status_code >= 500:
            return {"anti_bot": "server_error", "status": r.status_code}
        return {"anti_bot": "none", "status": r.status_code}
    except Exception as e:  # noqa: BLE001
        return {"anti_bot": "unreachable", "status": None, "error": f"{type(e).__name__}"}


def decide_tier(robots: dict, anti_bot: dict, tos_grade: str) -> tuple[str, str]:
    """返回 (tier, blocker)。D 级 = 禁止抓取。"""
    blockers = []
    if anti_bot.get("anti_bot") in {"cloudflare_challenge", "unreachable"}:
        blockers.append(f"ANTIBOT:{anti_bot.get('anti_bot')}")
    if robots.get("present") and robots.get("allows_root") is False:
        blockers.append("ROBOTS_DISALLOW_ALL")
    if robots.get("anti_bot") == "forbidden_403":
        blockers.append("HTTP_403")

    if blockers:
        return "D", ";".join(blockers)
    if tos_grade == "restrictive":
        return "C", "TOS_RESTRICTIVE"
    if anti_bot.get("anti_bot") == "forbidden_403":
        return "C", "HTTP_403_ON_ROOT"
    if robots.get("present") and robots.get("crawl_delay"):
        return "B", None
    return "A", None


def evaluate_school(school: dict, tos_lookup: dict | None = None) -> dict:
    """对单校做合规评估（不写库）。"""
    domain = school.get("domain")
    out = {
        "school_id": school["school_id"],
        "robots_status": None,
        "robots_allows_root": None,
        "robots_raw": None,
        "tos_grade": "silent",
        "tos_quote": None,
        "anti_bot": None,
        "tier": "D",
        "max_per_day": 0,
        "crawl_allowed": 0,
        "blocker": None,
        "checked_at": now_iso(),
        "evidence_path": None,
    }
    if not domain:
        out["blocker"] = "NO_DOMAIN"
        return out

    robots = check_robots(domain)
    time.sleep(1.0)
    anti = detect_anti_bot(domain)

    tos_grade = "silent"
    tos_quote = None
    if tos_lookup and domain in tos_lookup:
        tos_grade = tos_lookup[domain].get("grade", "silent")
        tos_quote = tos_lookup[domain].get("quote")

    tier, blocker = decide_tier(robots, anti, tos_grade)
    rules = TIER_RULES[tier]
    out.update(
        {
            "robots_status": "present" if robots.get("present") else "absent",
            "robots_allows_root": robots.get("allows_root"),
            "robots_raw": (robots.get("raw") or "")[:2000],
            "tos_grade": tos_grade,
            "tos_quote": tos_quote,
            "anti_bot": anti.get("anti_bot"),
            "tier": tier,
            "max_per_day": rules["max_per_day"],
            "crawl_allowed": int(tier != "D"),
            "blocker": blocker,
        }
    )
    return out


def evaluate_batch(schools: list[dict], store: bool = True, tos_lookup: dict | None = None) -> list[dict]:
    results = []
    for s in schools:
        try:
            r = evaluate_school(s, tos_lookup=tos_lookup)
        except Exception as e:  # noqa: BLE001
            r = {
                "school_id": s.get("school_id"),
                "tier": "D",
                "max_per_day": 0,
                "crawl_allowed": 0,
                "blocker": f"EVAL_ERROR:{type(e).__name__}",
                "checked_at": now_iso(),
            }
        results.append(r)
        if store:
            with session() as conn:
                conn.execute(
                    """INSERT INTO compliance_policy
                       (school_id,robots_status,robots_allows_root,robots_raw,tos_grade,tos_quote,
                        anti_bot,tier,max_per_day,crawl_allowed,blocker,checked_at,evidence_path)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        r["school_id"],
                        r.get("robots_status"),
                        r.get("robots_allows_root"),
                        r.get("robots_raw"),
                        r.get("tos_grade"),
                        r.get("tos_quote"),
                        r.get("anti_bot"),
                        r["tier"],
                        r["max_per_day"],
                        r["crawl_allowed"],
                        r.get("blocker"),
                        r["checked_at"],
                        r.get("evidence_path"),
                    ),
                )
        time.sleep(1.0)
    return results


def load_tos_from_phase1() -> dict:
    """读取 Phase1 审计结论（不覆盖原始证据，只读）。"""
    p = Path(__file__).resolve().parent.parent.parent / "evidence" / "sites" / "audit.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    out = {}
    for rec in data:
        final = rec.get("final_url") or rec.get("url") or ""
        m = re.match(r"https?://([^/]+)", final)
        if not m:
            continue
        host = m.group(1).lower().replace("www.", "")
        out[host] = {
            "grade": rec.get("tos_verdict") or "silent",
            "quote": (rec.get("tos_key_sentence") or "")[:300],
        }
    return out


if __name__ == "__main__":
    import sys

    names = sys.argv[1:]
    with session() as conn:
        if names:
            sql = "SELECT * FROM school_master WHERE " + " OR ".join("name_cn LIKE ?" for _ in names)
            rows = [dict(r) for r in conn.execute(sql, [f"%{n}%" for n in names])]
        else:
            rows = [dict(r) for r in conn.execute("SELECT * FROM school_master WHERE in_crawl_pool=1 LIMIT 10")]
    tos = load_tos_from_phase1()
    for r in evaluate_batch(rows, store=False, tos_lookup=tos):
        print(
            f"tier={r['tier']} allowed={r['crawl_allowed']} robots={r.get('robots_status')} "
            f"root={r.get('robots_allows_root')} antibot={r.get('anti_bot')} "
            f"{r.get('school_id')} blocker={r.get('blocker')}"
        )
