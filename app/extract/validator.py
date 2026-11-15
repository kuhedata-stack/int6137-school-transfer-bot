"""M5c — 字段验证与冲突分离（严禁编造的执行体）。

职责：
1. 对抽取结果做二次校验（不信任抽取器自己的 ok）。
2. source_span 回验：必须能在原文中逐字找到，否则降级 EXTRACT_FAILED。
3. 三态分离写入 DB：
   - SOURCE_MISSING  源数据缺失（页面没有）
   - EXTRACT_FAILED  页面有但没取到/回验失败
   - CONFLICT        多值互斥未解决
4. 与 EDB 主数据交叉校验电话（EDB 电话可作兜底，但必须标来源）。
"""
from __future__ import annotations

import json
import re
from datetime import date

from ..config import FIELD_NAMES
from ..db import now_iso, session
from .base import FieldResult
from .rules import (RuleExtractor, normalize_grade_label, normalize_school_year,
                    validate_deadline_in_school_year, validate_grade, validate_phone,
                    validate_school_year)


WS = re.compile(r"[ \t\u00a0\u3000\u2000-\u200b]+")


def _nfkc_fold(s: str) -> str:
    """NFKC 归一化：PDF 中常出现 CJK 兼容表意文字（如 年 U+F98E vs U+5E74），
    视觉相同但码点不同，逐字比对必然失败。这是编码问题，不是幻觉。"""
    import unicodedata
    return unicodedata.normalize("NFKC", s or "")


def _ws_fold(s: str) -> str:
    """把各种空白（含 &nbsp; \xa0 全角空格 零宽）统一为单空格，用于比对。"""
    return WS.sub(" ", s or "").strip()


def verify_span(span: str | None, text: str) -> tuple[bool, str]:
    """source_span 必须能定位到原文。

    真实站点大量使用 &nbsp;(\xa0) 与全角空格做排版；LLM 复制时会写成普通空格。
    这是编码差异而非幻觉，因此比对时先做空白折叠。
    """
    if not span:
        return False, "SPAN_MISSING"
    if span in text:
        return True, ""
    if _ws_fold(span) and _ws_fold(span) in _ws_fold(text):
        return True, "SPAN_OK_WS_FOLDED"
    if _nfkc_fold(_ws_fold(span)) in _nfkc_fold(_ws_fold(text)):
        return True, "SPAN_OK_NFKC_FOLDED"
    return False, "SPAN_NOT_IN_SOURCE"


def cross_check_with_edb(field_res: dict[str, FieldResult], edb_phone: str | None) -> None:
    """电话兜底：页面无电话时用 EDB 官方数据，但标 extractor=edb_master（非编造）。"""
    pr = field_res.get("phone")
    if pr and pr.status in {"SOURCE_MISSING", "CONFLICT"} and edb_phone:
        digits = "".join(ch for ch in str(edb_phone) if ch.isdigit())
        ok, _ = validate_phone(digits, digits)
        if ok and len(digits) == 8:
            field_res["phone"] = FieldResult(
                "phone",
                status="VALID",
                value=digits,
                raw_value=digits,
                source_span=None,
                extractor="edb_master",
                confidence=0.95,
                certainty="exact",
                note="页面未载电话；采用教育局开放数据中的联络电话（官方来源）",
            )


def validate_and_store(
    ann_id: int,
    raw_text: str,
    field_res: dict[str, FieldResult],
    edb_phone: str | None = None,
    url: str = "",
    download_ok: bool = True,
) -> dict:
    """校验并写入 ann_fields。返回统计。"""
    if not download_ok:
        # 抓取失败 ≠ 源缺失：整体标 EXTRACT_FAILED
        for f in FIELD_NAMES:
            field_res[f] = FieldResult(
                f, status="EXTRACT_FAILED", extractor="none",
                note="页面抓取失败，无法判定源是否缺失",
            )
    else:
        cross_check_with_edb(field_res, edb_phone)

    stats = {"VALID": 0, "SOURCE_MISSING": 0, "EXTRACT_FAILED": 0, "CONFLICT": 0, "UNEXTRACTED": 0}
    conflicts = []

    with session() as conn:
        for f in FIELD_NAMES:
            fr = field_res.get(f) or FieldResult(f, status="EXTRACT_FAILED", note="抽取器未返回该字段")

            # ---- 先规范化（LLM 常见格式变体，非错误）----
            if fr.status == "VALID" and fr.value is not None:
                if f == "grade":
                    nv = normalize_grade_label(str(fr.value))
                    if nv != str(fr.value):
                        fr.note = (fr.note or "") + f" [normalized:{fr.value}->{nv}]"
                        fr.value = nv
                elif f == "school_year":
                    nv = normalize_school_year(str(fr.value))
                    if nv != str(fr.value):
                        fr.note = (fr.note or "") + f" [normalized:{fr.value}->{nv}]"
                        fr.value = nv

            # ---- 二次校验：值必须通过规则 ----
            if fr.status == "VALID" and fr.value is not None:
                ok, why = True, ""
                if f == "phone":
                    ok, why = validate_phone(str(fr.value), fr.source_span or str(fr.value))
                elif f == "grade":
                    ok, why = validate_grade(str(fr.value))
                elif f == "school_year":
                    ok, why = validate_school_year(str(fr.value))
                elif f == "deadline":
                    v = str(fr.value)
                    if v in {"OPEN_START", "TBA"}:
                        pass  # 非具体日期，无需区间校验
                    elif v == "CLOSED":
                        # LLM 有时把"已结束"塞进 deadline 字段；这不是日期，接受但标注
                        fr.note = (fr.note or "") + " [deadline=CLOSED:原文示意已结束]"
                    else:
                        try:
                            dl = date.fromisoformat(v)
                            # 学年窗口放宽：插班申请可在入学学年开始前 12 个月内提交。
                            # 原实现用 [9/1, 次年8/31] 硬窗口，把 2026-11 申请 2027-28 入学
                            # 的合法截止日全部误杀。
                            syr = field_res.get("school_year")
                            if syr and syr.status == "VALID":
                                syn = normalize_school_year(str(syr.value))
                                m = re.fullmatch(r"(\d{4})-(\d{4})", syn)
                                if m:
                                    y1 = int(m.group(1))
                                    lo = date(y1 - 1, 1, 1)   # 入学学年前一年年初起
                                    hi = date(y1 + 1, 12, 31) # 到入学学年末
                                    if not (lo <= dl <= hi):
                                        ok, why = False, f"DEADLINE_FAR_OUTSIDE:{dl} not in {lo}~{hi}"
                        except ValueError:
                            ok, why = False, f"DATE_FORMAT:{v}"
                if not ok:
                    fr = FieldResult(
                        f, status="EXTRACT_FAILED", raw_value=fr.raw_value,
                        source_span=fr.source_span, extractor=fr.extractor,
                        note=f"规则校验失败: {why}", certainty=fr.certainty,
                    )

            # ---- span 回验：VALID 字段必须有可定位原文 ----
            # 注意：值被规范化后（如 2026年9月25日→2026-09-25），
            # 不能再拿规范化后的 *_span 去比对；必须回查原始 raw_value。
            VERIFIABLE = {"deadline", "grade", "school_year"}
            if fr.status == "VALID" and raw_text and f in VERIFIABLE:
                cands = [fr.source_span, fr.raw_value]
                # 容错：LLM 有时用 "..." 拼接，取最长片段再试
                if fr.source_span and ("..." in str(fr.source_span) or "…" in str(fr.source_span)):
                    parts = [x.strip() for x in re.split(r"\.\.\.|…", str(fr.source_span)) if x.strip()]
                    parts.sort(key=len, reverse=True)
                    cands = parts[:2] + cands
                candidates = cands
                verified = False
                for cand in candidates:
                    if not cand:
                        continue
                    if verify_span(str(cand), raw_text)[0]:
                        verified = True
                        break
                    # 成分回查：日期/年级按数字与中文数字分别找
                    if f == "deadline":
                        m = re.search(r"(20\d{2})-(\d{2})-(\d{2})", str(fr.value or ""))
                        if m:
                            y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
                            MON = ["january","february","march","april","may","june","july",
                                   "august","september","october","november","december"]
                            pats = [f"{y}年{mo}月{d}日", f"{y}-{mo:02d}-{d:02d}",
                                    f"{y}/{mo}/{d}", f"{d}/{mo}/{y}", f"{d}-{mo}-{y}",
                                    f"{y}年{mo}月", f"{mo}月{d}日",
                                    f"{d} {MON[mo-1]} {y}", f"{d} {MON[mo-1]}",
                                    f"{MON[mo-1]} {d}, {y}", f"{MON[mo-1]} {d}",
                                    f"{d}/{mo}/{y}", f"{d:02d}/{mo:02d}/{y}"]
                            folded = _ws_fold(raw_text).lower()
                            if any(_ws_fold(p_).lower() in folded for p_ in pats):
                                verified = True
                                break
                    if f == "grade":
                        gs = re.findall(r"([PS])(\d)", str(fr.value or "").upper())
                        cn = "一二三四五六"
                        words = []
                        for pre, num in gs:
                            words.append(("小" if pre == "P" else "中") + cn[int(num) - 1])
                            words.append(("Primary " if pre == "P" else "Form ") + num)
                            words.append(("Primary " if pre == "P" else "Secondary ") + num)
                            words.append(f"{pre}{num}")
                        if any(w in raw_text for w in words):
                            verified = True
                            break
                if not verified:
                    fr = FieldResult(
                        f, status="EXTRACT_FAILED", raw_value=fr.raw_value,
                        source_span=fr.source_span, extractor=fr.extractor,
                        note=f"原文回验失败: 值 {fr.value!r} 无法在原文定位",
                        certainty=fr.certainty,
                    )

            # phone 用数字形态回验（原文常带空格/括号，逐字比对会误杀）
            if f == "phone" and fr.status == "VALID" and raw_text:
                probe = fr.value if fr.value not in (None, "") else fr.raw_value
                nd = re.sub(r"\D", "", str(probe or ""))
                # 来源是教育局主数据（非本页文本）→ 本就不该在页面中，跳过回验
                if fr.extractor == "edb_master":
                    pass
                elif nd and nd not in re.sub(r"\D", "", raw_text):
                    fr = FieldResult(
                        "phone", status="EXTRACT_FAILED", raw_value=fr.raw_value,
                        extractor=fr.extractor,
                        note=f"电话数字串 {nd} 在原文中找不到", certainty=fr.certainty,
                    )

            stats[fr.status] = stats.get(fr.status, 0) + 1
            # INSERT OR REPLACE：同一公告同一字段只保留一条。
            # 重复抽取（重跑、续跑）会覆盖旧值而非叠加 —— 早期无此约束导致
            # 11,571 条字段中 6,853 条是重复，占 59%。
            conn.execute(
                """INSERT OR REPLACE INTO ann_fields
                   (ann_id,field,value_json,raw_value,source_span,extractor,confidence,
                    certainty,status,note,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    ann_id, f,
                    None if fr.value is None else json.dumps(fr.value, ensure_ascii=False),
                    fr.raw_value, fr.source_span, fr.extractor, fr.confidence,
                    fr.certainty, fr.status, fr.note, now_iso(),
                ),
            )
            if fr.status == "CONFLICT":
                conflicts.append({"field": f, "raw": fr.raw_value, "note": fr.note})
                conn.execute(
                    """INSERT INTO field_conflicts
                       (ann_id,field,candidate_a,candidate_b,resolver,resolved_value,created_at)
                       VALUES (?,?,?,?,?,?,?)""",
                    (ann_id, f, fr.raw_value, None, "manual_review_required", None, now_iso()),
                )
    return {"stats": stats, "conflicts": conflicts}


def extract_and_store(ann_id: int, raw_text: str, url: str, edb_phone: str | None = None,
                      download_ok: bool = True, extractor=None) -> dict:
    ex = extractor or RuleExtractor()
    fr = ex.extract(raw_text, url=url)
    return validate_and_store(ann_id, raw_text, fr, edb_phone=edb_phone, url=url,
                              download_ok=download_ok)
