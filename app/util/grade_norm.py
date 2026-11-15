"""年级表达规范化。

原始抽取得到的 `grade` 字段混入大量非规范形态：
  '小一至小五插班生申請' / '二至五年級' / 'FORM 1 to FORM 4' / 'G7 (F1) Admission'
  以及全角/异体字（'⼩⼀入學' 中的 U+2F49 等）。

规范化目标：输出可比较的标准值，如 'P1'、'P1-P5'、'S2-S4'。

设计原则：
1. 规范化只做「收敛表达」，不做「推断」。原文没说的一律不补。
2. 无法确定时返回 None 并保留原文，绝不猜一个看起来合理的值。
3. 范围必须两端同属一个学段（P/S），跨学段（如小六至中一）不合并。
"""

from __future__ import annotations

import re
import unicodedata

__all__ = ["normalize_grade", "explain"]

# 中文数字 → 阿拉伯数字（仅 1-6，香港学制只到中六）
_CN_NUM = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
    "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6,
}

# 英文数词
_EN_WORD = {"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,
            "first":1,"second":2,"third":3,"fourth":4,"fifth":5,"sixth":6}

# 小学/中学标记
_PRIMARY = ("小", "primary", "p")
_SECONDARY = ("中", "secondary", "s", "form", "f", "grade", "g")


def _fold(text: str) -> str:
    """统一全角/异体字并折叠空白。

    港校 PDF 常见 U+2F00–U+2FDF 康熙部首与 U+FE30–U+FE4F 兼容形式，
    NFKC 可将其还原为常用汉字（如 '⼩' → '小'）。
    """
    t = unicodedata.normalize("NFKC", text or "")
    t = t.replace("\u3000", " ").replace("\xa0", " ")
    return re.sub(r"\s+", " ", t).strip()


def _parse_single(token: str) -> tuple[str, int] | None:
    """解析单个年级表述，返回 (学段, 数字)，如 ('P',1)。

    只接受能明确判断学段与年级的形态；其余返回 None。
    """
    t = _fold(token).lower()

    # 中文：小一/小二…/中一/中二…（须紧邻，避免「小一入學」误判为范围）
    m = re.search(r"([小中])\s*([一二三四五六])", t)
    if m:
        seg = "P" if m.group(1) == "小" else "S"
        return seg, _CN_NUM[m.group(2)]

    # 小学「X年級」：二至五年級 → 需上下文；单独「三年級」按小学处理
    m = re.search(r"([一二三四五六])\s*年[級级]", t)
    if m and not re.search(r"[中]", t):
        return "P", _CN_NUM[m.group(1)]

    # 英文 primary / secondary / form / grade + 数字
    m = re.search(r"\bprimary\s*([1-6])\b", t)
    if m:
        return "P", int(m.group(1))
    m = re.search(r"\bsecondary\s*([1-6])\b", t)
    if m:
        return "S", int(m.group(1))
    m = re.search(r"\bform\s*([1-7])\b", t)
    if m:
        # 香港 FORM 1-6 = 中一至中六；FORM 7 视作中六上限
        return "S", min(int(m.group(1)), 6)
    m = re.search(r"\bgrade\s*(one|two|three|four|five|six)\b", t)
    if m:
        n = ["one", "two", "three", "four", "five", "six"].index(m.group(1)) + 1
        # Grade One 在港校语境多为小一；Grade 7+ 才是中一
        return "P", n
    m = re.search(r"\bg\s*([1-7])\b", t)
    if m:
        n = int(m.group(1))
        return ("P", n) if n <= 6 else ("S", n - 6)

    # F.1 / F.One / Form Two（先于通用 P/S 简写，避免 F1 被误读）
    m = re.search(r"\bf\.?\s*(?:orm\s*)?([1-7]|one|two|three|four|five|six)\b", t)
    if m:
        g = m.group(1)
        n = _EN_WORD.get(g) or (int(g) if g.isdigit() else None)
        if n:
            return "S", min(n, 6)
    # Secondary Two / Primary One（数词形态）
    m = re.search(r"\b(primary|secondary)\s+(one|two|three|four|five|six)\b", t)
    if m:
        seg = "P" if m.group(1) == "primary" else "S"
        return seg, _EN_WORD[m.group(2)]

    # 简写 P.1 / S.1 / P1
    m = re.search(r"\b([ps])\.?\s*([1-6])\b", t)
    if m:
        return ("P" if m.group(1) == "p" else "S"), int(m.group(2))

    return None


def normalize_grade(raw: str) -> str | None:
    """把原始年级表达规范化为 'P1' / 'P1-P5' / 'S2-S4'。

    无法可靠判断时返回 None —— 调用方应保留原文，不要填猜测值。
    """
    if not raw:
        return None
    t = _fold(raw)

    # 英文数词范围：Secondary Two to Secondary Four → S2-S4
    m = re.search(
        r"\b(primary|secondary)\s+(one|two|three|four|five|six)\s*"
        r"(?:to|and|-|–|~)\s*(?:\1\s+)?(one|two|three|four|five|six)\b", t, re.I)
    if m:
        seg = "P" if m.group(1).lower() == "primary" else "S"
        a, b = _EN_WORD[m.group(2).lower()], _EN_WORD[m.group(3).lower()]
        if a <= b:
            return f"{seg}{a}" if a == b else f"{seg}{a}-{seg}{b}"

    # 先尝试范围：X 至/到/to/- Y
    range_pat = re.compile(
        r"([小中]?[一二三四五六]年?[級级]?|[A-Za-z.\s]*?\d|Grade\s*\w+|FORM\s*\d)"
        r"\s*(?:至|到|-|–|~|to|TO|and)\s*"
        r"([小中]?[一二三四五六]年?[級级]?|[A-Za-z.\s]*?\d|Grade\s*\w+|FORM\s*\d)"
    )
    m = range_pat.search(t)
    if m:
        # 中文裸数字（如「二至五年級」的「二」）本身无学段信息，
        # 若同一串里出现「年級」且无「中」，按小学处理。
        seg_hint = None
        if re.search(r"年[級级]", t) and not re.search(r"中[一二三四五六]", t):
            seg_hint = "P"

        def _side(tok):
            r = _parse_single(tok)
            if r:
                return r
            mm = re.match(r"^([一二三四五六])$", _fold(tok))
            if mm and seg_hint:
                return seg_hint, _CN_NUM[mm.group(1)]
            return None

        a = _side(m.group(1))
        b = _side(m.group(2))
        if a and b and a[0] == b[0] and a[1] <= b[1]:
            seg = a[0]
            if a[1] == b[1]:
                return f"{seg}{a[1]}"
            return f"{seg}{a[1]}-{seg}{b[1]}"
        # 跨学段或无法对齐 → 不合并，退回单值解析

    single = _parse_single(t)
    if single:
        seg, num = single
        return f"{seg}{num}"
    return None


def explain(raw: str) -> dict:
    """返回规范化详情，便于审计与调试。"""
    norm = normalize_grade(raw)
    return {
        "raw": raw,
        "normalized": norm,
        "changed": norm is not None and norm != (raw or "").strip(),
        "failed": norm is None,
    }
