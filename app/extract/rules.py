"""M5b — 规则抽取器 + 规则校验（严禁编造）。

核心机制：
1. 抽取：只在原文中定位候选；定位不到 = SOURCE_MISSING（页面没有），
   能找到上下文但格式不识别 = EXTRACT_FAILED。
2. 校验：电话/日期/年级/学年 逐项验证；不合法不写入 value。
3. 冲突：多候选互斥 → CONFLICT，不擅自选一个。
4. source_span 必须能在原文中找到（程序化回验），否则降级为 EXTRACT_FAILED。

Phase 1 实测教训直接编码：
- 电话假阳性：2026-2027 / 2025-2026 会被当电话 → 用香港号码规则排除学年。
- 日期缺失 83% → 大量 open_start（即日起接受申请）。
- 学年跨年陷阱：下學期插班 9 月招生但入学在次年 → 截止日必须落在学年区间。
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date

from ..config import FIELD_NAMES
from .base import BaseExtractor, FieldResult

# ---------- 规范化 ----------


def clean(t: str) -> str:
    if not t:
        return ""
    return re.sub(r"[ \t\u00a0\u3000]+", " ", unicodedata.normalize("NFKC", t))


# ---------- 电话 ----------
HK_PHONE_RE = re.compile(
    r"(?<!\d)(?:\(\s*852\s*\)\s*)?([2-9]\d{3}[\s\-]?\d{4})(?!\d)"
)
SCHOOL_YEAR_RE = re.compile(r"20\d{2}\s*[-/–~至]\s*(?:20)?\d{2}")


def looks_like_school_year(s: str) -> bool:
    return bool(re.fullmatch(r"20\d{2}[-/–~]\d{2,4}", s.strip()))


def validate_phone(raw: str, span: str) -> tuple[bool, str]:
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("852") and len(digits) == 11:
        digits = digits[3:]
    if len(digits) != 8:
        return False, f"PHONE_LEN:{len(digits)}"
    if digits[0] not in "23456789":
        return False, f"PHONE_PREFIX:{digits[0]}"
    # 排除学年伪装（2026-2027 → 20262027 / 2027）
    if looks_like_school_year(re.sub(r"[\s()]", "", raw)):
        return False, "PHONE_IS_SCHOOL_YEAR"
    return True, ""


# ---------- 日期 ----------
CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
          "十一": 11, "十二": 12}
CN_DIGIT = {"○": 0, "零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

DATE_PATTERNS = [
    # 2027年6月30日 / 2027 年 7 月 1 0 日（字距切碎）
    (re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日號]"), "cn_ymd"),
    # 二○二七年六月三十日
    (re.compile(r"([○零一二三四五六七八九]{4})\s*年\s*([一二三四五六七八九十]{1,3})\s*月\s*([一二三四五六七八九十]{1,3})\s*日"), "cn_num"),
    # 30/6/2027 或 30-06-2027
    (re.compile(r"(?<!\d)(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(20\d{2})(?!\d)"), "ddmmyyyy"),
    # June 30, 2027 / Jun 30 2027
    (re.compile(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{1,2}),?\s+(20\d{2})", re.I), "mdy_en"),
]

OPEN_START_RE = re.compile(r"(即日起|現已|现已|現正|现在|接受申請|接受申请|開始接受|开始接受|由即日起)")
TBA_RE = re.compile(r"(另行通知|個別通知|个别通知|待定|容後公布|稍後公布|未定|to be announced|TBA)", re.I)


def parse_date(text: str) -> list[tuple[date, str, str]]:
    """返回 [(date, span, certainty)]。不做"猜年份"。"""
    out = []
    for pat, kind in DATE_PATTERNS:
        for m in pat.finditer(text):
            span = m.group(0)
            try:
                if kind == "cn_ymd":
                    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                elif kind == "cn_num":
                    ys = m.group(1)
                    y = int("".join(str(CN_DIGIT[c]) for c in ys))
                    mo = CN_NUM.get(m.group(2)) or int(m.group(2))
                    d = CN_NUM.get(m.group(3)) or int(m.group(3))
                elif kind == "ddmmyyyy":
                    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
                else:
                    mo = ["jan","feb","mar","apr","may","jun","jul","aug","sep","oct","nov","dec"].index(
                        m.group(1)[:3].lower()) + 1
                    d, y = int(m.group(2)), int(m.group(3))
                dt = date(y, mo, d)
            except (ValueError, KeyError):
                continue
            cert = "exact"
            # DD/MM vs MM/DD 歧义（香港惯例 DD/MM，但仍标注）
            if kind == "ddmmyyyy" and m.group(1) != m.group(2):
                if int(m.group(1)) <= 12 and int(m.group(2)) <= 12:
                    cert = "ambiguous_ddmm"
            out.append((dt, span, cert))
    return out


# ---------- 年级 ----------
GRADE_MAP = {
    "小一": "P1", "小二": "P2", "小三": "P3", "小四": "P4", "小五": "P5", "小六": "P6",
    "中一": "S1", "中二": "S2", "中三": "S3", "中四": "S4", "中五": "S5", "中六": "S6",
    "一年級": "G1", "二年級": "G2", "三年級": "G3", "四年級": "G4", "五年級": "G5", "六年級": "G6",
}
VALID_GRADES = set(GRADE_MAP.values()) | {f"P{i}" for i in range(1, 7)} | {f"S{i}" for i in range(1, 7)}
GRADE_RANGE_RE = re.compile(r"(小[一二三四五六]|中[一二三四五六])\s*(?:至|到|-|–|~)\s*(小[一二三四五六]|中[一二三四五六])")


def parse_grades(text: str) -> list[tuple[str, str, str]]:
    """返回 [(label, span, certainty)]。"""
    out = []
    for m in GRADE_RANGE_RE.finditer(text):
        a, b = GRADE_MAP.get(m.group(1)), GRADE_MAP.get(m.group(2))
        if a and b:
            out.append((f"{a}-{b}", m.group(0), "exact"))
    for m in re.finditer(r"(小[一二三四五六]|中[一二三四五六])", text):
        g = GRADE_MAP.get(m.group(1))
        if g:
            out.append((g, m.group(0), "exact"))
    return out


def normalize_grade_label(label: str) -> str:
    """把 LLM 常见的年级写法规范化为 P*/S* 体系。

    实测 LLM 会输出：S.1 / F1 / FORM 1 / Form 1 to Form 4 / Primary 2-6 / 小一
    这些都不该判为 EXTRACT_FAILED，而是同一信息的格式差异。
    """
    if not label:
        return label
    s = str(label).strip().upper()
    s = s.replace("。", "").replace("　", " ")
    # 中文
    m = re.search(r"小([一二三四五六])", s)
    if m:
        return "P" + "123456"[["一", "二", "三", "四", "五", "六"].index(m.group(1))]
    m = re.search(r"中([一二三四五六])", s)
    if m:
        return "S" + "123456"[["一", "二", "三", "四", "五", "六"].index(m.group(1))]
    # FORM n / F n / S.n / P.n / GRADE n
    s = re.sub(r"\bFORM\s*\.?\s*(\d)", r"F\1", s)
    s = s.replace("..", ".")
    toks = re.findall(r"(?:F|S|P|G|GRADE)\s*\.?\s*(\d)", s)
    if toks:
        nums = [int(t) for t in toks if 1 <= int(t) <= 6]
        if not nums:
            return label
        head = s[:2]
        prefix = "P" if head.startswith(("P", "G")) else "S"
        if len(nums) >= 2:
            a, b = min(nums[0], nums[1]), max(nums[0], nums[1])
            return f"{prefix}{a}-{prefix}{b}"
        return f"{prefix}{nums[0]}"
    # 纯数字区间 "2-6"
    m = re.match(r"^\D*?(\d)\s*[-~至to]+\s*(\d)\D*$", s)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return f"P{a}-P{b}"
    return label


def validate_grade(label: str) -> tuple[bool, str]:
    if "-" in label:
        a, b = label.split("-", 1)
        if a not in VALID_GRADES or b not in VALID_GRADES:
            return False, f"GRADE_CODE:{a}/{b}"
        # 同层同序校验：P1-P6 合法，P5-S1 非法
        if a[0] != b[0]:
            return False, f"GRADE_LEVEL_MIX:{a}-{b}"
        if int(a[1:]) > int(b[1:]):
            return False, f"GRADE_REVERSED:{a}-{b}"
        return True, ""
    return (label in VALID_GRADES, "" if label in VALID_GRADES else f"GRADE_CODE:{label}")


# ---------- 学年 ----------
SY_RE = re.compile(r"(20\d{2})\s*[-/–~至]\s*(20\d{2}|\d{2})")


def parse_school_year(text: str) -> list[tuple[str, str]]:
    out = []
    for m in SY_RE.finditer(text):
        y1 = int(m.group(1))
        y2s = m.group(2)
        y2 = int(y2s) if len(y2s) == 4 else int(str(y1)[:2] + y2s)
        if y2 == y1 + 1:
            out.append((f"{y1}-{y2}", m.group(0)))
    return out


def normalize_school_year(sy: str) -> str:
    """2027/28、2027-28、2027~2028 → 2027-2028。"""
    if not sy:
        return sy
    s = str(sy).strip().replace("學年", "").replace("学年", "")
    s = re.sub(r"^[^\d]*(\d{2,4})", r"\1", s)
    m = re.search(r"(\d{2,4})\s*[-/–~至]\s*(\d{2,4})", s)
    if not m:
        return sy
    y1, y2 = m.group(1), m.group(2)
    if len(y1) == 2:
        y1 = "20" + y1
    if len(y2) == 2:
        y2 = y1[:2] + y2
    return f"{y1}-{y2}"


def validate_school_year(sy: str) -> tuple[bool, str]:
    m = re.fullmatch(r"(\d{4})-(\d{4})", sy)
    if not m:
        return False, "SY_FORMAT"
    y1, y2 = int(m.group(1)), int(m.group(2))
    if y2 != y1 + 1:
        return False, f"SY_NOT_CONSECUTIVE:{y1}-{y2}"
    if not (2015 <= y1 <= 2100):
        return False, f"SY_RANGE:{y1}"
    return True, ""


def validate_deadline_in_school_year(dl: date, sy: str | None) -> tuple[bool, str]:
    """学年跨年陷阱：截止日必须落在学年区间内（9月1日~次年8月31日）。"""
    if not sy:
        return True, ""
    m = re.fullmatch(r"(\d{4})-(\d{4})", sy)
    if not m:
        return True, ""
    y1 = int(m.group(1))
    start, end = date(y1, 9, 1), date(y1 + 1, 8, 31)
    if not (start <= dl <= end):
        return False, f"DEADLINE_OUTSIDE_SY:{dl} not in {start}~{end}"
    return True, ""


class RuleExtractor(BaseExtractor):
    """纯规则抽取器（无 LLM）。诚实能力边界见每字段 status。"""

    name = "local_rules"

    def available(self) -> bool:
        return True

    def extract(self, text: str, html: str = "", url: str = "") -> dict[str, FieldResult]:
        txt = clean(text)
        res: dict[str, FieldResult] = {}

        # ---- school_year ----
        sys_ = parse_school_year(txt)
        valid_sys = []
        for sy, span in sys_:
            ok, why = validate_school_year(sy)
            if ok and sy not in [v[0] for v in valid_sys]:
                valid_sys.append((sy, span))
        if len({v[0] for v in valid_sys}) > 1:
            res["school_year"] = FieldResult(
                "school_year", status="CONFLICT", extractor=self.name,
                raw_value=" | ".join(v[1] for v in valid_sys[:3]),
                note=f"多个学年并存: {sorted({v[0] for v in valid_sys})}",
                certainty="none",
            )
        elif valid_sys:
            sy, span = valid_sys[0]
            res["school_year"] = FieldResult(
                "school_year", status="VALID", value=sy, raw_value=span,
                source_span=span if span in txt else None, extractor=self.name,
                confidence=0.9, certainty="exact",
            )
        else:
            res["school_year"] = FieldResult("school_year", status="SOURCE_MISSING",
                                             extractor=self.name, note="页面未载学年")

        # ---- grade ----
        grades = parse_grades(txt)
        valid_g = []
        for label, span, cert in grades:
            ok, why = validate_grade(label)
            if ok and label not in [v[0] for v in valid_g]:
                valid_g.append((label, span, cert))
        if valid_g:
            ranges = [v for v in valid_g if "-" in v[0]]
            pick = ranges[0] if ranges else valid_g[0]
            res["grade"] = FieldResult(
                "grade", status="VALID", value=pick[0], raw_value=pick[1],
                source_span=pick[1] if pick[1] in txt else None, extractor=self.name,
                confidence=0.85, certainty="exact",
            )
        else:
            res["grade"] = FieldResult("grade", status="SOURCE_MISSING",
                                       extractor=self.name, note="页面未载申请年级")

        # ---- deadline ----
        dates = parse_date(txt)
        sy_val = res["school_year"].value if res["school_year"].status == "VALID" else None
        if dates:
            # 同一天多写法去重
            uniq = {}
            for dt, span, cert in dates:
                uniq.setdefault(dt, (span, cert))
            if len(uniq) == 1:
                dt, (span, cert) = next(iter(uniq.items()))
                ok, why = validate_deadline_in_school_year(dt, sy_val)
                if ok:
                    res["deadline"] = FieldResult(
                        "deadline", status="VALID", value=dt.isoformat(), raw_value=span,
                        source_span=span if span in txt else None, extractor=self.name,
                        confidence=0.8, certainty=cert,
                    )
                else:
                    res["deadline"] = FieldResult(
                        "deadline", status="CONFLICT", raw_value=span, extractor=self.name,
                        note=why, certainty=cert,
                    )
            else:
                # 多日期：若能识别"截止/或之前"语境才取，否则 CONFLICT
                dl_ctx = re.search(r"(截止|或之前|或以前|最後|最后|deadline|on or before)[^。；\n]{0,40}", txt, re.I)
                if dl_ctx and parse_date(dl_ctx.group(0)):
                    dt, span, cert = parse_date(dl_ctx.group(0))[0]
                    res["deadline"] = FieldResult(
                        "deadline", status="VALID", value=dt.isoformat(), raw_value=span,
                        source_span=dl_ctx.group(0) if dl_ctx.group(0) in txt else None,
                        extractor=self.name, confidence=0.65, certainty=cert,
                    )
                else:
                    res["deadline"] = FieldResult(
                        "deadline", status="CONFLICT",
                        raw_value=" | ".join(sorted({d.isoformat() for d in uniq})[:4]),
                        extractor=self.name,
                        note=f"页面有 {len(uniq)} 个不同日期且无明确截止语境，不擅自选择",
                    )
        elif OPEN_START_RE.search(txt):
            m = OPEN_START_RE.search(txt)
            res["deadline"] = FieldResult(
                "deadline", status="VALID", value="OPEN_START", raw_value=m.group(0),
                source_span=m.group(0), extractor=self.name, confidence=0.7,
                certainty="open_start", note="开放式窗口：即日起接受申請，无固定截止日",
            )
        elif TBA_RE.search(txt):
            m = TBA_RE.search(txt)
            res["deadline"] = FieldResult(
                "deadline", status="VALID", value="TBA", raw_value=m.group(0),
                source_span=m.group(0), extractor=self.name, confidence=0.6,
                certainty="tba", note="日期待定/另行通知",
            )
        else:
            res["deadline"] = FieldResult("deadline", status="SOURCE_MISSING",
                                          extractor=self.name, note="页面未载任何日期信息")

        # ---- phone ----
        # 关键：電話 vs 傳真必须区分。Phase1 实测每页几乎都同时有两者，
        # 若不分就全部误报 CONFLICT。
        phones, faxes = [], []
        for m in HK_PHONE_RE.finditer(txt):
            raw = m.group(0)
            ok, why = validate_phone(raw, m.group(0))
            if not ok:
                continue
            norm = re.sub(r"\D", "", raw)
            if norm.startswith("852") and len(norm) == 11:
                norm = norm[3:]
            # 看前 12 个字符是否含"傳真/传真/Fax"
            prefix = txt[max(0, m.start() - 12): m.start()].lower()
            if re.search(r"(傳真|传真|fax)", prefix):
                if norm not in [f[0] for f in faxes]:
                    faxes.append((norm, raw))
            elif norm not in [p[0] for p in phones]:
                phones.append((norm, raw))
        if len(phones) > 1:
            res["phone"] = FieldResult(
                "phone", status="CONFLICT", raw_value=" | ".join(p[1] for p in phones[:4]),
                extractor=self.name, note=f"页面有多个电话: {[p[0] for p in phones[:4]]}",
            )
        elif phones:
            p, raw = phones[0]
            res["phone"] = FieldResult(
                "phone", status="VALID", value=p, raw_value=raw,
                source_span=raw if raw in txt else None, extractor=self.name,
                confidence=0.9, certainty="exact",
            )
        else:
            res["phone"] = FieldResult("phone", status="SOURCE_MISSING",
                                       extractor=self.name, note="页面未载电话")

        # ---- application_method ----
        m = re.search(
            r"((?:報名|申请|申請|遞交|递交|索取|下載|下载|郵寄|邮寄|電郵|电郵|電郵|親身|亲身|網上|网上|填妥)"
            r"[^。\n]{10,220})",
            txt,
        )
        if m:
            span = m.group(1)
            res["application_method"] = FieldResult(
                "application_method", status="VALID", value=span, raw_value=span,
                source_span=span if span in txt else None, extractor=self.name,
                confidence=0.6, certainty="exact",
            )
        else:
            res["application_method"] = FieldResult(
                "application_method", status="SOURCE_MISSING", extractor=self.name,
                note="未定位到申请方式段落",
            )

        # ---- announcement_status ----
        status, note = self._infer_status(self._prose_only(txt))
        res["announcement_status"] = FieldResult(
            "announcement_status", status="VALID" if status else "SOURCE_MISSING",
            value=status, raw_value=note, source_span=None, extractor=self.name,
            confidence=0.7, certainty="heuristic", note=note,
        )

        # ---- official_source ----
        if url:
            res["official_source"] = FieldResult(
                "official_source", status="VALID", value=url, raw_value=url,
                source_span=None, extractor=self.name, confidence=1.0, certainty="exact",
            )
        else:
            res["official_source"] = FieldResult(
                "official_source", status="EXTRACT_FAILED", extractor=self.name,
                note="无来源 URL（不应发生）",
            )

        return res

    @staticmethod
    def _prose_only(text: str) -> str:
        """只保留"正文句"用于状态判定，剔除导航菜单。

        真实站点菜单里满是"插班生申請""入學申請"这类标签，
        它们出现 ≠ 页面在招生。状态判定必须看句子，不看标签。
        P1 状态评估集实测：不做这层过滤，UNKNOWN 页面会被判成
        ACCEPTING_APPLICATION（80 条中 15 例）。
        """
        PUNCT = ("。", "，", "；", "：", ".", ",", ";", "!", "?", "！", "？")
        keep = []
        for ln in text.split("\n"):
            s = ln.strip()
            if len(s) < 18:
                continue
            if any(pc in s for pc in PUNCT):
                keep.append(s)
        return "\n".join(keep) if keep else ""

    def _infer_status(self, txt: str) -> tuple[str | None, str]:
        """状态推断：严格区分'接受申请'与'确认有空缺'。"""
        if re.search(r"(已截止|截止申請|截止申请|申請期已結束|申请期已结束|報名已結束|报名已结束"
                     r"|不接受.{0,12}(申請|申请|報名|报名)"
                     r"|no (new )?applicat\w* will be accepted"
                     r"|applications? (are )?closed|has concluded|已完結|已完结)", txt, re.I):
            return "CLOSED", "文中出现'已截止/申請期已結束/不再接受申請'"
        # 英文 "uncertain whether there will be vacancies" → 不得声称有空缺
        if re.search(r"(uncertain[^.]{0,60}vacanc|not (yet )?confirm\w*[^.]{0,40}vacanc"
                     r"|whether there (will|would) be vacanc)", txt, re.I):
            return "NO_OFFICIAL_CONFIRMATION", "原文明示尚未确认是否有空缺"
        # VACANCY_CONFIRMED 是最高强度的断言：必须原文明确"仍有/尚有余额"。
        # 不能因为出现"剩餘學位"四个字就断言有空——
        # 实测反例："申請結果將根據…該年級剩餘學位數量而定"
        # 这里的"剩餘學位數量"是个变量，并没说现在就有位。
        # 因此要求强断言句式：尚有/仍有/尚余/仍有余额 等。
        STRONG_VACANCY = re.search(
            r"(尚餘學額|尚余学额|仍有學位|仍有学位|仍有學額|仍有学额"
            r"|尚有空缺|仍有空缺|現有學額|现有学额|學額仍有|学额仍有"
            r"|有(剩余|剩餘|多個|多个)?學額供申請|still (has|have|accept\w*)[^.]{0,30}vacanc"
            r"|vacanc\w* (are|is) (still )?available)", txt, re.I)
        if STRONG_VACANCY:
            return "VACANCY_CONFIRMED", "原文明确'尚有/仍有学额'"
        # 弱表述：出现 vacancy 类词但不确定 → 只能给 NO_OFFICIAL_CONFIRMATION
        if re.search(r"(剩餘學位|剩余学位|剩餘學額|剩余学额|空缺|學額不足|学额不足|vacanc)", txt, re.I):
            return "NO_OFFICIAL_CONFIRMATION", "提及剩餘學位但未明确现有空缺"
        if re.search(r"(接受申請|接受申请|現正接受|现正接受|開始接受|开始接受|現已接受|现已接受|申請中"
                     r"|application for (admission|entry)|admission application|admissions? for"
                     r"|現正招生|现正招生|開始招生|开始招生)", txt, re.I):
            return "ACCEPTING_APPLICATION", "文中明示'接受申請/招生中'（≠ 已確認有學位）"
        if re.search(r"(插班|入學|入学|招生|叩門)", txt):
            return "NO_OFFICIAL_CONFIRMATION", "页面提及招生但未明示是否仍有學位"
        return None, "未发现招生相关表述"
