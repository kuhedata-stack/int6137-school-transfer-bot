"""M7 — Chatbot（状态语义严格隔离）。

铁律：
1. "接受申请" ≠ "有空缺学位"。措辞必须分离，凡 ACCEPTING_APPLICATION 一律
   带"未确认是否有空缺学位"的限定。
2. 不编造：字段缺失就说"官方未载明"，并给出官方链接。
3. 每条答复必须给出来源 URL + 抓取时间。
4. 无法回答时说"无法判定"，不给假答案。
"""
from __future__ import annotations

import json
import re
import uuid

from ..db import now_iso, session
from .context import is_followup, load_context, merge_context
from ..util.zh import expand_query_variants, to_simplified

# 地区/学段别名
DISTRICT_ALIASES = {
    "中西区": "CENTRAL AND WESTERN", "中西區": "CENTRAL AND WESTERN",
    "湾仔": "WAN CHAI", "灣仔": "WAN CHAI",
    "东区": "EASTERN", "東區": "EASTERN",
    "南区": "SOUTHERN", "南區": "SOUTHERN",
    "油尖旺": "YAU TSIM MONG",
    "深水埗": "SHAM SHUI PO",
    "九龙城": "KOWLOON CITY", "九龍城": "KOWLOON CITY",
    "黄大仙": "WONG TAI SIN", "黃大仙": "WONG TAI SIN",
    "观塘": "KWUN TONG", "觀塘": "KWUN TONG",
    "葵青": "KWAI TSING",
    "荃湾": "TSUEN WAN", "荃灣": "TSUEN WAN",
    "屯门": "TUEN MUN", "屯門": "TUEN MUN",
    "元朗": "YUEN LONG",
    "北区": "NORTH", "北區": "NORTH",
    "大埔": "TAI PO",
    "沙田": "SHA TIN",
    "西贡": "SAI KUNG", "西貢": "SAI KUNG",
    "离岛": "ISLANDS", "離島": "ISLANDS",
}
LEVEL_ALIASES = {
    "小学": "PRIMARY", "小學": "PRIMARY", "primary": "PRIMARY",
    "中学": "SECONDARY", "中學": "SECONDARY", "secondary": "SECONDARY",
}

GRADE_RE = re.compile(r"(小[一二三四五六]|中[一二三四五六]|P[1-6]|S[1-6])", re.I)
CN_GRADE = {"小一": "P1", "小二": "P2", "小三": "P3", "小四": "P4", "小五": "P5", "小六": "P6",
            "中一": "S1", "中二": "S2", "中三": "S3", "中四": "S4", "中五": "S5", "中六": "S6"}

def evidence_grade(state: str, d_status: str, dl_state: str | None) -> str:
    """给家长看的数据可信度分级。

    区分"官方明说"与"系统推断"是本项目的学术底线：家长不能把系统按日期
    算出来的结论当成学校承诺。A_ 一定有官方用语支撑，B_ 只是日期运算结果。
    """
    if state == "ACCEPTING_APPLICATION":
        return "A_官方明示开放申请"
    if state == "CLOSED":
        return "A_官方明示已截止"
    # 注意：申请状态无法判定时，不能拿"截止日期已过"冒充整体依据很强。
    # 那两个维度回答的是不同问题（学校有没有说在收 vs 日期过去没有），
    # 混在一行会让家长以为"状态已确认"（实测出现过"依据B / 状态无法判定"的矛盾）。
    if dl_state == "EXPIRED":
        return "C_状态未明，但截止日已过"
    if dl_state == "OPEN_UNTIL":
        return "C_状态未明，但截止日未到"
    if d_status == "VALID":
        return "C_有日期但状态未载明"
    return "D_仅知有招生安排"


STATUS_DISCLOSURE = {
    "ACCEPTING_APPLICATION": "该校正在接受插班申请，但**官方并未表示一定有学位空缺**（接受申请 ≠ 有空缺）。",
    "VACANCY_CONFIRMED": "该校官方明确表示**有空缺学位/尚余学额**。",
    "NO_OFFICIAL_CONFIRMATION": "该校有插班招生安排，但**官方未确认目前是否仍有空缺学位**。",
    "CLOSED": "该申请已**截止**。",
    "UNKNOWN": "**无法判定**该校当前申请状态（官方页面信息不足）。",
}


def parse_intent(text: str) -> dict:
    t = text or ""
    districts = [v for k, v in DISTRICT_ALIASES.items() if k.lower() in t.lower()]
    levels = [v for k, v in LEVEL_ALIASES.items() if k.lower() in t.lower()]
    grades = []
    for m in GRADE_RE.finditer(t):
        g = m.group(1).upper()
        grades.append(CN_GRADE.get(m.group(1), g))
    # 学校名（中文连续 2+ 汉字片段，粗匹配交给 DB LIKE）
    return {
        "districts": sorted(set(districts)),
        "levels": sorted(set(levels)),
        "grades": sorted(set(grades)),
        "raw": t,
        "asks_vacancy": bool(re.search(r"(有空缺|有學位|有位|学额|學額|vacanc|还有位|還有位)", t)),
        "asks_deadline": bool(re.search(r"(截止|幾時|何时|when|deadline|申請到|申请到)", t)),
    }


def search_announcements(intent: dict, school_hint: str | None = None) -> list[dict]:
    sql = """
    SELECT DISTINCT a.ann_id, a.school_id, sm.name_cn, sm.name_en, sm.district_cn,
           sm.district_en, sm.level, sm.address_cn, sm.phone AS edb_phone,
           a.lifecycle, a.source_url, a.first_seen
    FROM announcements a JOIN school_master sm ON sm.school_id=a.school_id
    WHERE 1=1
    """
    params: list = []
    if intent["districts"]:
        sql += " AND sm.district_en IN (%s)" % ",".join("?" * len(intent["districts"]))
        params += intent["districts"]
    if intent["levels"]:
        sql += " AND sm.level IN (%s)" % ",".join("?" * len(intent["levels"]))
        params += intent["levels"]
    if intent["grades"]:
        # 必须支持区间包含：P3 应命中 P2-P6。
        # 用同层数值比较（P* / S* 前缀一致且数字在区间内）。
        gs = intent["grades"]
        clauses, cparams = [], []
        for g in gs:
            m = re.fullmatch(r"([PS])(\d)", g.upper())
            if not m:
                continue
            prefix, num = m.group(1), int(m.group(2))
            clauses.append(
                "(grade_from LIKE ? AND grade_to LIKE ? "
                "AND CAST(SUBSTR(grade_from,2) AS INTEGER) <= ? "
                "AND CAST(SUBSTR(grade_to,2) AS INTEGER) >= ?)"
            )
            cparams += [f"{prefix}%", f"{prefix}%", num, num]
        if clauses:
            sql += " AND a.ann_id IN (SELECT ann_id FROM grade_scope WHERE " + " OR ".join(clauses) + ")"
            params += cparams
    if school_hint:
        variants = expand_query_variants(school_hint)
        sql += " AND (" + " OR ".join(["sm.name_cn LIKE ? OR sm.name_en LIKE ?"] * len(variants)) + ")"
        for v in variants:
            params += [f"%{v}%", f"%{v}%"]
    sql += " LIMIT 30"
    with session() as conn:
        return [dict(r) for r in conn.execute(sql, params)]


def field_value(conn, ann_id: int, field: str) -> tuple[str, object, str | None]:
    # value_norm 是规范化后的标准值（目前仅 grade 有）。展示优先用规范值，
    # 便于家长和筛选逻辑使用；raw_value 始终保留以便溯源。
    r = conn.execute(
        "SELECT status,value_json,note,raw_value,value_norm FROM ann_fields "
        "WHERE ann_id=? AND field=?",
        (ann_id, field),
    ).fetchone()
    if not r:
        return "SOURCE_MISSING", None, "该字段未被抽取"
    if r["status"] == "VALID":
        try:
            norm = r["value_norm"]
        except (IndexError, KeyError):
            norm = None
        if norm:
            return "VALID", norm, r["raw_value"]
        return "VALID", json.loads(r["value_json"]) if r["value_json"] else None, r["raw_value"]
    return r["status"], None, r["note"]


def answer(question: str, school_hint: str | None = None, session_id: str | None = None) -> dict:
    session_id = session_id or "s_" + uuid.uuid4().hex[:12]
    intent = parse_intent(question)

    # ── 多轮上下文 ──
    # 家长真实追问是「那沙田呢？」「有電話嗎？」，省略了上一轮的地区/年级。
    # 只在语义上是追问时才继承，且必须向用户披露沿用了什么，
    # 不能让家长误以为系统在回答一个他没问过的条件。
    inherited: list[str] = []
    if is_followup(question):
        ctx = load_context(session_id)
        intent, inherited = merge_context(intent, ctx)

    # 若问题里出现学校名片段，尝试作为 school_hint
    hint = school_hint
    if not hint:
        with session() as conn:
            for row in conn.execute("SELECT name_cn FROM school_master"):
                nm = row["name_cn"] or ""
                core = nm.replace("中學", "").replace("小學", "").replace("書院", "").replace("學校", "")
                if len(core) < 2:
                    continue
                core_s = to_simplified(core)
                q_s = to_simplified(question)
                if core in question or core_s in q_s:
                    hint = core
                    break

    # 意图里没有任何结构化约束（地区/学段/年级）且没匹配到学校名时，
    # 问题多半是"查某所本校未收录的学校"（实测「哈爾濱魔法學院插班」曾返回 30 条无关结果）。
    # 此时应明确澄清，而不是把全库公告倒给家长。
    unconstrained = not (intent["districts"] or intent["levels"] or intent["grades"] or hint)

    results = search_announcements(intent, school_hint=hint)

    with session() as conn:
        conn.execute("INSERT OR IGNORE INTO chat_sessions (session_id,created_at) VALUES (?,?)",
                     (session_id, now_iso()))

    def _stat(kind: str) -> str:
        with session() as _c:
            if kind == "schools_total":
                return str(_c.execute("SELECT COUNT(*) c FROM school_master").fetchone()["c"])
            if kind == "schools_with_ann":
                return str(_c.execute(
                    "SELECT COUNT(DISTINCT school_id) c FROM announcements").fetchone()["c"])
            return str(_c.execute("SELECT COUNT(*) c FROM announcements").fetchone()["c"])

    if unconstrained:
        lines = [
            "**未能确定您想查询哪所学校或哪个地区。**",
            "",
            f"本站已对 **{_stat('schools_total')} 所**香港中小学建档，"
            f"其中 **{_stat('schools_with_ann')} 所**已抓取到官方招生页面，"
            f"可检索公告 **{_stat('announcements')} 条**。",
            "",
            "请补充任一条件，我就能给出带官方来源的答案：",
            "- **地区**：例如「九龍城區」「沙田區」「中西區」",
            "- **学段/年级**：例如「小學」「中一」「P4」",
            "- **学校名**：例如「喇沙小學」「拔萃男書院」",
            "",
            f"您刚才问的是：「{question}」",
        ]
        text = "\n".join(lines)
        _log_turn(session_id, question, "clarify", text, [], slots=intent)
        return {"session_id": session_id, "intent": intent, "answer": text,
                "cited": [], "result_count": 0}

    if not results:
        lines = [
            "**查无结果（不是「没有学位」，而是「本站未收录匹配公告」）。**",
            "",
            f"- 提问解析：地区={intent['districts'] or '未指定'}，学段={intent['levels'] or '未指定'}，年级={intent['grades'] or '未指定'}",
            "- 本站目前仅收录已通过合规审查、可公开监测的学校。",
            "- 建议：放宽地区/年级条件，或直接查看学校官网。",
        ]
        text = "\n".join(lines)
        _log_turn(session_id, question, "no_result", text, [], slots=intent)
        return {"session_id": session_id, "intent": intent, "answer": text,
                "cited": [], "result_count": 0}

    # 同一学校多条公告合并：优先保留"信息最完整"的一条（VALID 字段最多）
    def completeness(row):
        with session() as conn:
            return conn.execute(
                "SELECT COUNT(*) c FROM ann_fields WHERE ann_id=? AND status='VALID'", (row["ann_id"],)
            ).fetchone()["c"]

    by_school: dict = {}
    for r in results:
        prev = by_school.get(r["school_id"])
        if prev is None or completeness(r) > completeness(prev):
            by_school[r["school_id"]] = r
    results = list(by_school.values())

    # 同校同 URL 多次抓取会各建一条公告（实测 ann2/61/68/1669 都是
    # kcobaps2.edu.hk/tc/application 的 4 次抓取），对外只保留最新那一条，
    # 否则家长会看到同一页面被重复列 4 次，且过期状态被重复计数。
    _by_url: dict = {}
    for _r in results:
        _k = (_r.get("school_id"), (_r.get("source_url") or "").rstrip("/"))
        _cur = _by_url.get(_k)
        if _cur is None or (_r.get("ann_id") or 0) > (_cur.get("ann_id") or 0):
            _by_url[_k] = _r
    results = list(_by_url.values())

    # 同校同学段的多条公告（例如不同年份的招生页）也不该并列展示：
    # 实测「合一堂學校」会因两个学年各一条而重复出现两次，家长会以为
    # 系统分不清学校。这里按 (school_id, level) 收敛，保留年份最新的那条，
    # 但把另一个学年的信息写进 notes，不丢数据。
    _by_school: dict = {}
    for _r in results:
        _k2 = (_r.get("school_id"), _r.get("level"))
        _cur2 = _by_school.get(_k2)
        # school_year 不在本查询的 SELECT 里，这里只用 ann_id 取最新一条，
        # 不再比较学年（否则两边都是 None，会误判）。
        if _cur2 is None or (_r.get("ann_id") or 0) > (_cur2.get("ann_id") or 0):
            _by_school[_k2] = _r

    # 数据层存在同校双建档：school_id 1199 与 1207 都叫「合一堂學校」，
    # 区别只是 www.hycs.edu.hk 与 hycs.edu.hk。这是 school_master 的历史遗留，
    # 不能让家长看到同一所学校被列两次，否则会怀疑系统分不清学校。
    # 这里按 (校名, 地区, 学段) 再收敛一次，保留公告最新的一条。
    _by_name: dict = {}
    for _r in _by_school.values():
        _k3 = (_r.get("name_cn"), _r.get("district_cn"), _r.get("level"))
        _c3 = _by_name.get(_k3)
        if _c3 is None or (_r.get("ann_id") or 0) > (_c3.get("ann_id") or 0):
            _by_name[_k3] = _r
    _by_school = _by_name
    results = list(_by_school.values())

    # 家长问"有没有空缺"时，若命中结果里没有任何一条是强断言，
    # 必须明确说明"≠ 确认有空位"（红线 R3）。
    vacancy_note = ""
    if intent.get("asks_vacancy"):
        with session() as conn:
            confirmed = conn.execute(
                """SELECT COUNT(*) c FROM ann_classification
                   WHERE ann_id IN (%s) AND vacancy_status='VACANCY_CONFIRMED'"""
                % ",".join("?" * len(results)),
                [r["ann_id"] for r in results]).fetchone()["c"]
        if confirmed == 0:
            vacancy_note = ("\n> ⚠️ 本次结果中 **没有任何学校官方明确写出「尚有学位」**。"
                            "「正在接受申请」只表示申请通道开放，**并不等于确认有剩余学位**。\n")

    blocks, cited = [], []
    for r in results[:8]:
        with session() as conn:
            st_status, st_val, st_note = field_value(conn, r["ann_id"], "announcement_status")
            d_status, d_val, d_raw = field_value(conn, r["ann_id"], "deadline")
            g_status, g_val, _ = field_value(conn, r["ann_id"], "grade")
            y_status, y_val, _ = field_value(conn, r["ann_id"], "school_year")
            p_status, p_val, _ = field_value(conn, r["ann_id"], "phone")
            # 截止日期的相对今天状态：只陈述日期事实，不推断"是否正在收申请"
            _ds = conn.execute(
                "SELECT deadline_state, deadline_evidence FROM ann_classification WHERE ann_id=?",
                (r["ann_id"],)).fetchone()
            dl_state = _ds["deadline_state"] if _ds else None
            try:
                dl_ev = json.loads(_ds["deadline_evidence"]) if _ds and _ds["deadline_evidence"] else {}
            except Exception:
                dl_ev = {}

        state = st_val if st_status == "VALID" else "UNKNOWN"
        disclosure = STATUS_DISCLOSURE.get(state, STATUS_DISCLOSURE["UNKNOWN"])

        # 截止日期：绝不编造
        if d_status == "VALID" and d_val == "OPEN_START":
            dl = "即日起接受申请（开放式窗口，官方未给固定截止日）"
        elif d_status == "VALID" and d_val == "TBA":
            dl = "官方另行通知（日期待定）"
        elif d_status == "VALID" and str(d_val).strip().lower() in ("tba", "待定"):
            dl = "官方另行通知（日期待定）"
        elif d_status == "VALID" and re.search(
                r"(即日起|現正|現已|现在|接受申請|接受申请|now open|year-round|through)",
                str(d_val), re.I):
            dl = "即日起接受申请（开放式窗口，官方未给固定截止日）"
        elif d_status == "VALID" and not re.search(r"\d{4}[-/年]|\d{1,2}\s*[月/]", str(d_val)):
            # 抽到的既不是日期、也不是已知标记值（例如 CLOSED / UNKNOWN 这类枚举）。
            # 直接展示会让家长以为「截止日期是 CLOSED」，属于系统性串味，
            # 所以退回「未载明」，而不是硬把状态当日期显示。
            dl = "**官方页面未载明截止日期**"
        elif d_status == "VALID":
            dl = f"**{d_val}**"
            # 相对今天的事实陈述。注意措辞：过了截止日说"已过"，
            # 没过只说"尚余 N 天"，绝不说"正在接受申请"——那是 application_status 的事。
            _days = dl_ev.get("days_from_today")
            if dl_state == "EXPIRED" and isinstance(_days, int):
                dl += f"（**已过 {-_days} 天**，请留意是否已开放新一轮）"
            elif dl_state == "OPEN_UNTIL" and isinstance(_days, int):
                dl += f"（尚余 {_days} 天，**不代表已开放申请**）"
        elif d_status == "CONFLICT":
            dl = f"官方页面出现多个日期，需人工核对（{d_raw}）"
        elif d_status == "SOURCE_MISSING":
            dl = "**官方页面未载明截止日期**"
        else:
            dl = "抽取失败，请查官网"

        # grade 的 raw_value 可能夹带整段标题文字（如 "小一至小五插班生"），
        # 展示前收敛成可读的年级表达；抽不到纯年级就保留原文但不截断语义。
        grade = g_val if g_status == "VALID" else ("官方未载明年级" if g_status == "SOURCE_MISSING" else "年级抽取失败")
        if g_status == "VALID" and isinstance(grade, str):
            grade = grade.replace("\n", " ").strip()
            if len(grade) > 40:
                grade = grade[:40] + "…"
        sy = y_val if y_status == "VALID" else ("未载学年" if y_status == "SOURCE_MISSING" else "学年冲突")
        phone = p_val if p_status == "VALID" else "未载电话"

        # 年级级状态：公告常一条覆盖多个年级，且不同年级截止日/开放状态可能不同。
        # 系统当前只能给"整条公告"级别的状态，必须把这一限制说给家长听，
        # 不能让家长以为"我校这四个年级都还在收"。
        grade_scope_note = ""
        if g_status == "VALID" and isinstance(g_val, str) and re.search(r"[至到\-–~]", g_val):
            grade_scope_note = "（该公告覆盖多个年级，**各年级截止日期可能不同，请以官网为准**）"

        _grade = evidence_grade(state, d_status, dl_state)
        blocks.append(
            f"**{r['name_cn']}**（{r['district_cn']}｜{r['level']}）\n"
            f"- 依据强度：`{_grade}`\n"
            f"- 状态：{disclosure}\n"
            f"- 申请年级：{grade}{grade_scope_note}｜学年：{sy}\n"
            f"- 截止日期：{dl}\n"
            f"- 联系电话：{phone}\n"
            + (f"- 学校地址：{r['address_cn']}（教育局注册地址）\n"
               if r.get("address_cn") else "")
            + f"- 官方来源：{r['source_url']}（抓取于 {r['first_seen']}）"
        )
        cited.append({"ann_id": r["ann_id"], "school": r["name_cn"],
                      "deadline_state": dl_state,
                      "evidence_grade": evidence_grade(state, d_status, dl_state),
                      "url": r["source_url"], "status": state})

    header = "以下为**官方页面**信息，逐条附来源链接与抓取时间："
    if intent.get("asks_vacancy"):
        header += "\n> ⚠️ 特别注意：「接受申请」**不等于**「有空缺学位」，请看每校的状态说明。"
    inherit_note = ""
    if inherited:
        inherit_note = (
            f"> 🔗 沿用上一轮条件：**{'、'.join(inherited)}**"
            f"（如需更换，请直接说出新的地区或年级）\n\n"
        )
    # header 行尾需补换行，否则引用块会与上一句挤在同一行
    text = header + "\n" + inherit_note + vacancy_note + "\n\n" + "\n\n".join(blocks)
    _log_turn(session_id, question, "search", text, cited,
              status_used=",".join({c["status"] for c in cited}), slots=intent)
    if blocks:
        text += ("\n> **依据强度说明**：`A_` 为学校官方页面明确写出申请状态；"
                 "`C_` 表示官方未写状态、仅有日期或其他弱信息；`D_` 表示仅知有招生安排。"
                 "**请以官网为准**。截止日未到不等于已开放申请，"
                 "官网未写「尚有学位」也不等于没有学位。\n")
    return {"session_id": session_id, "intent": intent, "answer": text,
            "cited": cited, "result_count": len(results)}


def _log_turn(session_id: str, q: str, intent: str, a: str, cited: list,
              status_used: str = "", slots: dict | None = None):
    """记录一轮对话。

    注意 intent 列存的是**分类标签**（search/clarify/no_result），
    历史上就是这样用的，不改语义；结构化槽位另存 slots 列供多轮继承。
    """
    with session() as conn:
        conn.execute(
            """INSERT INTO chat_turns
               (session_id,question,intent,answer,cited_ann_ids,status_used,slots,created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (session_id, q, intent, a, json.dumps([c["ann_id"] for c in cited]),
             status_used,
             json.dumps({k: slots.get(k) for k in
                         ("districts", "levels", "grades", "asks_vacancy", "asks_deadline")},
                        ensure_ascii=False) if slots else None,
             now_iso()),
        )
