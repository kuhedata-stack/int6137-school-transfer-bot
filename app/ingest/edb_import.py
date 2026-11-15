"""M1 — 导入 EDB 开放学校数据，建立标准化学校主数据表。

数据源：EDB "Geo-referenced data of school location and other relevant information"
（经 data.gov.hk 发布，条款允许商业使用，须标明来源）

原则：
- 原始值全保留（website_raw），规范化另存（website_norm/domain）。
- 每个已知数据陷阱都打 quality_flag，不做静默修正。
- 只有"可进入抓取池"的学校才 in_crawl_pool=1；判断依据是数据质量，不是猜测。
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from ..config import BASE_DIR
from ..db import now_iso, session

EDB_CSV = BASE_DIR / "evidence" / "SCH_LOC_EDB.csv"
SOURCE_REF = "EDB School Location and Information via data.gov.hk (hk-edb-schinfo-school-location-and-information)"

TARGET_LEVELS = ("PRIMARY", "SECONDARY")
SPECIAL_MARKERS = ("Special",)

# 办学团体总站/共用域名：不能当作单校公告源
SHARED_DOMAIN_MIN = 2


def norm_space(s: str | None) -> str:
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    return re.sub(r"\s+", " ", s).strip()


def normalize_website(raw: str) -> tuple[str | None, str | None]:
    """返回 (normalized_url, domain)。无法规范化则 (None, None)。"""
    s = norm_space(raw)
    if not s or s in {"N.A.", "0", "-", "NA", "n.a."}:
        return None, None
    if not re.match(r"^https?://", s, re.I):
        s = "http://" + s.lstrip("/")
    try:
        p = urlparse(s)
    except Exception:
        return None, None
    host = (p.hostname or "").lower()
    if not host or "." not in host:
        return None, None
    # 去掉 www. 做域名聚合键，但保留完整 URL 供抓取
    domain = host[4:] if host.startswith("www.") else host
    norm = urlunparse((p.scheme.lower(), host, p.path or "/", "", p.query, ""))
    return norm, domain


def quality_flags(raw_website: str, domain: str | None) -> list[str]:
    flags = []
    s = norm_space(raw_website)
    if s in {"N.A.", ""}:
        flags.append("NA")
    elif s == "0":
        flags.append("ZERO_STRING")
    if domain is None and s not in {"N.A.", "", "0"}:
        flags.append("BAD_URL")
    return flags


def ingest(csv_path: Path | None = None, verbose: bool = True) -> dict:
    csv_path = csv_path or EDB_CSV
    if not csv_path.exists():
        raise FileNotFoundError(f"EDB CSV not found: {csv_path}")

    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    # 先算域名聚合：区分两类"共用域名"
    #   1) 同一办学实体（同名学校 PRI+SEC 两个 EDB 记录）→ 属合法单校站点，不排除
    #   2) 办学团体总站（不同校名共用）→ 无法当单校公告源，标记 SHARED_DOMAIN
    domain_entities: dict[str, set[str]] = defaultdict(set)
    parsed = []
    for r in rows:
        url, dom = normalize_website(r.get("WEBSITE", ""))
        parsed.append((r, url, dom))
        if dom:
            domain_entities[dom].add(norm_space(r.get("中文名稱")))

    # 实体数>=2 才是真正的"团体总站"
    group_sites = {d for d, names in domain_entities.items() if len(names) >= SHARED_DOMAIN_MIN}

    stats = {
        "total_rows": len(rows),
        "imported": 0,
        "skipped_non_target_level": 0,
        "skipped_special": 0,
        "no_website": 0,
        "shared_domain": 0,
        "flag_counts": Counter(),
        "crawl_pool": 0,
        "levels": Counter(),
        "districts": Counter(),
    }
    ts = now_iso()

    with session() as conn:
        conn.execute("DELETE FROM school_master")
        for r, url, dom in parsed:
            level = norm_space(r.get("SCHOOL LEVEL"))
            category = norm_space(r.get("ENGLISH CATEGORY"))
            if level not in TARGET_LEVELS:
                stats["skipped_non_target_level"] += 1
                continue
            # 特殊学校单独排除（本次 MVP 范围：主流中小学）
            if any(m in category for m in SPECIAL_MARKERS) or any(
                m in norm_space(r.get("中文類別")) for m in ("特殊",)
            ):
                stats["skipped_special"] += 1
                continue

            raw_web = norm_space(r.get("WEBSITE"))
            flags = quality_flags(raw_web, dom)
            shared = dom in group_sites
            if shared:
                flags.append("SHARED_DOMAIN")
                stats["shared_domain"] += 1
            elif dom and len(domain_entities[dom]) == 1 and list(
                domain_entities[dom]
            )[0] == norm_space(r.get("中文名稱")):
                pass  # 单一实体（含 PRI+SEC 双记录），属正常单校站
            if url is None:
                stats["no_website"] += 1

            # 抓取池条件：有可规范化官网URL + 域名非共用 + 无 BAD_URL
            in_pool = int(
                url is not None and "SHARED_DOMAIN" not in flags and "BAD_URL" not in flags
            )

            for fl in flags:
                stats["flag_counts"][fl] += 1

            conn.execute(
                """INSERT INTO school_master
                   (edb_school_no,name_cn,name_en,level,category_en,district_en,district_cn,
                    finance_type,address_cn,phone,website_raw,website_norm,domain,
                    quality_flags,in_crawl_pool,imported_at,source_ref)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    norm_space(r.get("SCHOOL NO.")),
                    norm_space(r.get("中文名稱")),
                    norm_space(r.get("ENGLISH NAME")),
                    level,
                    category,
                    norm_space(r.get("DISTRICT")),
                    norm_space(r.get("分區")),
                    norm_space(r.get("FINANCE TYPE")),
                    norm_space(r.get("中文地址")),
                    norm_space(r.get("TELEPHONE")),
                    raw_web,
                    url,
                    dom,
                    json.dumps(flags, ensure_ascii=False),
                    in_pool,
                    ts,
                    SOURCE_REF,
                ),
            )
            stats["imported"] += 1
            stats["crawl_pool"] += in_pool
            stats["levels"][level] += 1
            stats["districts"][norm_space(r.get("DISTRICT"))] += 1

    out = {
        **{k: v for k, v in stats.items() if not isinstance(v, Counter)},
        "flag_counts": dict(stats["flag_counts"]),
        "levels": dict(stats["levels"]),
        "district_count": len(stats["districts"]),
        "imported_at": ts,
    }
    if verbose:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return out


if __name__ == "__main__":
    ingest()
