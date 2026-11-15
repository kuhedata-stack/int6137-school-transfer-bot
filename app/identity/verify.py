"""M2 — 学校身份校验与隔离机制。

任务要求：核实域名、学校名称、官网归属；发现不匹配时隔离数据，禁止自动归属。

实现：
- 对每所候选学校实际抓取其官网（或 Phase1 已落盘证据），提取 <title>/og:site_name。
- 用校名（中/英）与页面标识做匹配打分。
- 低于阈值 / NXDOMAIN / 指向他校 → verdict=quarantine，reason 必填。
- 绝不"猜一个最近的名字"：分数不够就是隔离。

Phase 1 已证明的 3 类错误（NXDOMAIN / 同名不同校）都在测试用例中复现。
"""
from __future__ import annotations

import json
import re
import socket
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from ..config import MAX_RETRIES, NAME_MATCH_THRESHOLD, RETRY_BACKOFF_S, USER_AGENT
from ..db import now_iso, session

TITLE_TAGS = ("title", "og:site_name", "og:title")


def norm_text(s: str | None) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", str(s)).lower()
    # 去标点/空格，保留中日韩与字母数字
    return re.sub(r"[^0-9a-z\u3400-\u9fff\u3040-\u30ff]+", "", s)


def similarity(a: str, b: str) -> float:
    na, nb = norm_text(a), norm_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ratio = SequenceMatcher(None, na, nb).ratio()
    # 子串包含是强信号（校名常被站点标题包住）
    if na in nb or nb in na:
        short, long_ = (na, nb) if len(na) <= len(nb) else (nb, na)
        if len(short) >= 3:
            ratio = max(ratio, 0.75 + 0.2 * (len(short) / len(long_)))
    return round(ratio, 4)


def resolve_domain(domain: str, retries: int = 2) -> tuple[str | None, str | None]:
    """返回 (ip, error)。裸域无 A 记录时回退试 www.（常见配置）。

    真实缺陷修复（P1 规模化阶段）：原实现把任何 gaierror 都当成 NXDOMAIN:8，
    且不做重试。实测 66 所学校被标 DNS_FAIL，但事后手工 socket.gethostbyname
    多数能解析——说明是本机解析器瞬时失败/限速，被误判成"域名不存在"。
    这会白白丢掉大量可用学校。

    现在：区分"域名确实不存在(EAI_NONAME)"与"临时解析失败"，
    临时失败做退避重试；仍失败则标 DNS_TEMP_FAIL 而非 NXDOMAIN。
    """
    last_temp = None
    for host in (domain, f"www.{domain}"):
        for attempt in range(retries + 1):
            try:
                info = socket.getaddrinfo(host, None, socket.AF_INET)
                if info:
                    return info[0][4][0], None
                last_temp = f"NO_ADDR:{host}"
            except socket.gaierror as e:
                code = getattr(e, "errno", None)
                # EAI_NONAME(-2)=域名不存在；EAI_AGAIN(-3)=临时失败
                if code == socket.EAI_NONAME:
                    last_temp = f"NXDOMAIN:{host}"
                else:
                    last_temp = f"DNS_TEMP_FAIL:{type(e).__name__}"
                    time.sleep(0.6 * (attempt + 1))
                    continue
                break
            except Exception as e:  # noqa: BLE001
                last_temp = f"DNS_ERROR:{type(e).__name__}"
                time.sleep(0.4)
            break
    return None, last_temp or "DNS_UNKNOWN"


def follow_meta_refresh(html: str, base_url: str, depth: int = 0) -> str | None:
    """解析 meta refresh 跳转目标（Phase1 实测 wahyan/lasalle 均用此法）。"""
    if depth > 2:
        return None
    m = re.search(
        r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+content=["\']?\s*\d+\s*;\s*url=([^"\'>\s]+)',
        html,
        re.I,
    )
    if not m:
        return None
    target = m.group(1).strip()
    return urljoin(base_url, target)


def fetch_page_signals(url: str) -> dict:
    """抓取页面标识；失败时返回 error，不抛异常。"""
    last_err = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            r = requests.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"},
                timeout=20,
                allow_redirects=True,
            )
            if r.status_code >= 400:
                return {
                    "ok": False,
                    "error": f"HTTP_{r.status_code}",
                    "status": r.status_code,
                    "final_url": r.url,
                }
            html = r.text
            soup = BeautifulSoup(html[:400000], "lxml")
            title = soup.title.get_text(strip=True) if soup.title else ""
            # 处理 meta refresh 跳转（无 title 时）
            hops = 0
            while not title and hops < 2:
                nxt = follow_meta_refresh(html, r.url)
                if not nxt:
                    break
                r = requests.get(
                    nxt,
                    headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"},
                    timeout=20,
                    allow_redirects=True,
                )
                html = r.text
                soup = BeautifulSoup(html[:400000], "lxml")
                title = soup.title.get_text(strip=True) if soup.title else ""
                hops += 1
            og_site = ""
            og_title = ""
            for m in soup.find_all("meta"):
                prop = (m.get("property") or m.get("name") or "").lower()
                if prop == "og:site_name":
                    og_site = m.get("content") or ""
                elif prop == "og:title":
                    og_title = m.get("content") or ""
            return {
                "ok": True,
                "status": r.status_code,
                "final_url": r.url,
                "title": title,
                "og_site_name": og_site,
                "og_title": og_title,
                "html_len": len(r.text),
            }
        except requests.exceptions.SSLError as e:
            last_err = f"TLS_ERROR:{type(e).__name__}"
        except requests.exceptions.Timeout:
            last_err = "TIMEOUT"
        except requests.exceptions.ConnectionError as e:
            last_err = f"CONN_ERROR:{type(e).__name__}"
        except Exception as e:  # noqa: BLE001
            last_err = f"ERROR:{type(e).__name__}"
        if attempt < MAX_RETRIES:
            time.sleep(RETRY_BACKOFF_S * (attempt + 1))
    return {"ok": False, "error": last_err}


STOPWORDS = {"the","a","an","of","and","school","college","primary","secondary",
             "division","junior","kindergarten","evening","day","section","campus",
             "convent","conventual","church","sisters","society","limited",
             "home","homepage","welcome","official","site","website","page","中文","香港"}


def distinctive_tokens(name: str) -> set[str]:
    """提取"决定性"词元：去掉通用词（school/college/primary...）。

    Phase1 实测教训：La Salle College vs La Salle Primary School 相似度 0.59，
    但 smcc.edu.hk 错配案 0.49 —— 单靠分数无法区分"同集团姊妹校"与"真错误"。
    因此必须校验决定性词元（地名/圣名/团体名）是否一致。
    """
    toks = set(re.findall(r"[A-Za-z]{3,}", (name or "").lower()))
    return {t for t in toks if t not in STOPWORDS}


def token_conflict(name_a: str, name_b: str) -> tuple[bool, set[str], set[str]]:
    """判断决定性词元是否互斥。返回 (冲突?, A独有词元, B独有词元)。"""
    a, b = distinctive_tokens(name_a), distinctive_tokens(name_b)
    if not a or not b:
        return False, a, b
    only_a, only_b = a - b, b - a
    # 双方都有对方没有的决定性词元 => 很可能是不同实体
    return bool(only_a and only_b), only_a, only_b


def acronym_variants(name_en: str) -> set[str]:
    """生成可能的缩写变体。

    Phase1 实测：EDB 存 'THE CHINESE FOUNDATION SECONDARY SCHOOL'，
    但站方自用缩写是 'CFSS'（省略冠词 THE）。两种都要认。
    """
    words = [w for w in re.findall(r"[A-Za-z]+", name_en or "")]
    if len(words) < 2:
        return set()
    out = set()
    out.add("".join(w[0] for w in words).upper())
    no_article = [w for w in words if w.upper() not in {"THE", "A", "AN", "OF", "AND"}]
    if len(no_article) >= 2:
        out.add("".join(w[0] for w in no_article).upper())
    return out


def acronym_of(name_en: str) -> str:
    """向后兼容：返回主缩写。"""
    vs = acronym_variants(name_en)
    return sorted(vs, key=len)[0] if vs else ""


def score_identity(name_cn: str, name_en: str, signals: dict) -> tuple[float, str]:
    """返回 (最高匹配分, 命中来源)。

    Phase1 实测：部分学校站只写缩写（cfss.edu.hk title=CFSS）。
    缩写精确命中视为强信号，但给 0.70 而非 1.0——足以过阈值，仍留人工复核余地。
    """
    acros = acronym_variants(name_en)
    candidates = [
        ("title", signals.get("title") or ""),
        ("og_site_name", signals.get("og_site_name") or ""),
        ("og_title", signals.get("og_title") or ""),
    ]
    best = 0.0
    best_src = ""
    for src, text in candidates:
        if not text:
            continue
        for nm in (name_cn, name_en):
            if not nm:
                continue
            s = similarity(nm, text)
            if s > best:
                best, best_src = s, src
        # 缩写命中（仅当页面标识本身很短，避免 CFSS 命中长标题里的偶然字母）
        nt = norm_text(text)
        for acro in acros:
            if nt == norm_text(acro) and 0.70 > best:
                best, best_src = 0.70, f"{src}:acronym({acro})"
    # 决定性词元否决：即使分數高，若词元互斥则大幅降权
    # 缩写命中不需要词元校验（缩写本身就是权威标识）
    if best >= 0.4 and name_en and ":acronym" not in best_src:
        conflict, only_a, only_b = token_conflict(name_en, max(candidates, key=lambda c: similarity(name_en, c[1]))[1])
        if conflict:
            parent_co = _looks_like_sister_school(name_en, max(candidates, key=lambda c: similarity(name_en, c[1]))[1])
            if not parent_co:
                best = round(best * 0.5, 4)
                best_src = f"{best_src}|token_conflict({sorted(only_a)} vs {sorted(only_b)})"
    return round(best, 4), best_src


def _looks_like_sister_school(name_en: str, page_text: str) -> bool:
    """同集团姊妹校保护：页面文本完整包含本校名时不算冲突。"""
    n = norm_text(name_en)
    return bool(n) and n in norm_text(page_text)


def verify_school(school: dict, evidence_dir: Path | None = None) -> dict:
    """对单校执行身份校验，返回结果字典（不写库）。"""
    domain = school.get("domain")
    name_cn = school.get("name_cn") or ""
    name_en = school.get("name_en") or ""
    url = school.get("website_norm") or ""

    result = {
        "school_id": school["school_id"],
        "domain": domain,
        "resolved_ip": None,
        "page_title": None,
        "og_site_name": None,
        "match_score": 0.0,
        "verdict": "quarantine",
        "reason": "",
        "checked_at": now_iso(),
        "evidence_path": None,
    }

    if not domain or not url:
        result["reason"] = "NO_DOMAIN:EDB 无可用官网 URL"
        return result

    ip, dns_err = resolve_domain(domain)
    result["resolved_ip"] = ip
    if ip is None:
        result["reason"] = f"DNS_FAIL:{dns_err}"
        return result

    signals = fetch_page_signals(url)
    if not signals.get("ok"):
        result["reason"] = f"UNREACHABLE:{signals.get('error')}"
        # 网络不可达 ≠ 域名错；仍隔离，但原因区分开，供人工复核
        return result

    result["page_title"] = signals.get("title")
    result["og_site_name"] = signals.get("og_site_name")
    score, src = score_identity(name_cn, name_en, signals)
    result["match_score"] = score

    if evidence_dir:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        p = evidence_dir / f"identity_{school['school_id']}.json"
        p.write_text(
            json.dumps(
                {"school": school, "signals": signals, "score": score, "source": src},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        result["evidence_path"] = str(p)

    if score >= NAME_MATCH_THRESHOLD:
        result["verdict"] = "active"
        result["reason"] = f"NAME_MATCH:{score:.2f} via {src} (threshold {NAME_MATCH_THRESHOLD})"
    else:
        result["verdict"] = "quarantine"
        result["reason"] = (
            f"NAME_MISMATCH:{score:.2f} via {src or 'none'} < {NAME_MATCH_THRESHOLD}; "
            f"page_title={signals.get('title')!r} — 禁止自动归属，需人工复核"
        )
    result["final_url"] = signals.get("final_url")
    return result


def verify_batch(schools: list[dict], store: bool = True, evidence_dir: Path | None = None) -> list[dict]:
    results = []
    for s in schools:
        try:
            r = verify_school(s, evidence_dir=evidence_dir)
        except Exception as e:  # noqa: BLE001
            r = {
                "school_id": s.get("school_id"),
                "domain": s.get("domain"),
                "verdict": "quarantine",
                "reason": f"CHECK_ERROR:{type(e).__name__}:{e}",
                "match_score": 0.0,
                "checked_at": now_iso(),
            }
        results.append(r)
        if store:
            with session() as conn:
                conn.execute(
                    """INSERT INTO school_identity
                       (school_id,domain,resolved_ip,page_title,og_site_name,match_score,
                        verdict,reason,checked_at,evidence_path)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        r["school_id"],
                        r.get("domain"),
                        r.get("resolved_ip"),
                        r.get("page_title"),
                        r.get("og_site_name"),
                        r.get("match_score"),
                        r["verdict"],
                        r["reason"],
                        r["checked_at"],
                        r.get("evidence_path"),
                    ),
                )
    return results


def load_candidates(limit: int | None = None, names: list[str] | None = None) -> list[dict]:
    with session() as conn:
        if names:
            sql = "SELECT * FROM school_master WHERE " + " OR ".join(
                "name_cn LIKE ?" for _ in names
            )
            rows = conn.execute(sql, [f"%{n}%" for n in names]).fetchall()
        else:
            sql = "SELECT * FROM school_master WHERE in_crawl_pool=1 ORDER BY school_id"
            if limit:
                sql += f" LIMIT {int(limit)}"
            rows = conn.execute(sql).fetchall()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    import sys

    cands = load_candidates(names=sys.argv[1:] or None)
    if not sys.argv[1:]:
        cands = load_candidates(limit=20)
    out = verify_batch(cands, store=False)
    for r in out:
        print(f"{r['verdict']:<11} {r.get('match_score')} {r.get('domain')} :: {r['reason'][:110]}")
