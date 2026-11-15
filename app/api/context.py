"""多轮对话上下文继承。

家长真实追问形态：
  「九龍城區小四插班」→「那沙田呢？」→「有電話嗎？」
系统需要记住前一轮的地区/年级，只在用户给出**新的明确指令**时覆盖。

设计原则（防串味）：
1. 只继承「指代型追问」的槽位，绝不把上一轮的完整意图套到新问题上。
2. 用户明确给了新值就覆盖旧值；没给的沿用，但要在回答里说明「沿用」。
3. 指代词（那/呢/還有/其他）识别失败时，宁可不继承，也不猜。
4. 跨话题（用户换了完全不同的问题）不继承，避免把 A 校信息挂到 B 问题下。
"""

from __future__ import annotations

import json
import re

__all__ = ["is_followup", "merge_context", "load_context", "save_context"]

# 指代型追问信号：句首连接词 / 句尾「呢」/ 省略式短句
_FOLLOWUP_PATTERNS = [
    re.compile(r"^(那|哪|咁|甘|那么|还有|還有|其他|其它|另外|再|咁樣)"),
    re.compile(r"(呢|嗎|吗)\s*[?？]?\s*$"),
    re.compile(r"^(有|有沒有|有没有|幾多|几多|仲有)[^,，。]{0,10}[?？]?$"),
]

# 「这批/这些」指代上一轮结果集的信号
_REFER_RESULT = re.compile(r"(呢間|这间|這間|呢啲|这些|這些|佢|它|該校|该校|呢幾間)")


def is_followup(question: str) -> bool:
    """判断当前问题是否为依赖上一轮的追问。

    仅当句法上明显是省略式/指代式时才返回 True。
    过长且自带完整约束的句子视为新话题。
    """
    q = (question or "").strip()
    if not q:
        return False
    if any(p.search(q) for p in _FOLLOWUP_PATTERNS):
        return True
    if _REFER_RESULT.search(q):
        return True
    # 极短的省略式（如「小四」「沙田」「中學」）通常承接上文
    if len(q) <= 6 and not re.search(r"[?？]", q):
        return True
    return False


def load_context(session_id: str) -> dict | None:
    """取该 session 最近一轮的可继承槽位。"""
    from app.db import session

    with session() as conn:
        row = conn.execute(
            "SELECT slots FROM chat_turns WHERE session_id=? AND slots IS NOT NULL "
            "ORDER BY turn_id DESC LIMIT 1",
            (session_id,),
        ).fetchone()
    if not row or not row["slots"]:
        return None
    try:
        intent = json.loads(row["slots"]) if isinstance(row["slots"], str) else row["slots"]
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(intent, dict):
        return None
    # 澄清轮没有有效约束，不作为继承源
    if intent.get("_clarify"):
        return None
    ctx = {
        "districts": intent.get("districts") or [],
        "levels": intent.get("levels") or [],
        "grades": intent.get("grades") or [],
        "asks_vacancy": bool(intent.get("asks_vacancy")),
        "asks_deadline": bool(intent.get("asks_deadline")),
    }
    if not (ctx["districts"] or ctx["levels"] or ctx["grades"]):
        return None
    return ctx


def merge_context(intent: dict, ctx: dict | None) -> tuple[dict, list[str]]:
    """把上下文槽位并入当前意图。

    返回 (merged_intent, inherited_fields)。
    inherited_fields 用于向用户披露「沿用了哪些条件」—— 不能悄悄继承。
    """
    merged = dict(intent)
    inherited: list[str] = []
    if not ctx:
        return merged, inherited

    for key, label in (("districts", "地区"), ("levels", "学段"), ("grades", "年级")):
        cur = merged.get(key) or []
        prev = ctx.get(key) or []
        if not cur and prev:
            merged[key] = list(prev)
            inherited.append(label)
        # 用户给了新值 → 覆盖，不继承

    # 追问「有空缺吗」继承上一轮的约束，但反问句本身不改变筛选条件
    if merged.get("asks_vacancy") and not (
        merged.get("districts") or merged.get("levels") or merged.get("grades")
    ):
        for key in ("districts", "levels", "grades"):
            if ctx.get(key):
                merged[key] = list(ctx[key])

    merged["_inherited"] = inherited
    return merged, inherited


def save_context(session_id: str) -> None:
    """占位：上下文由 chat_turns.intent 自动保留，无需额外写入。

    保留此函数以便未来切换为独立上下文表。
    """
    return None
