"""P0 结论实现 — 混合抽取器（hybrid）。

P0 实测结论（12 样本 / 60 字段检查，人工标准答案）：
  rules  准确率 26.53%  漏提 22.45%  编造 0.00%
  llm    准确率 45.45%  漏提 15.91%  编造 0.00%

LLM 在数值/文本类字段（学年、年级、截止日、电话）明显更强；
但 announcement_status 一项两法都不可靠（LLM 6 例选错、rules 同样有多例），
因为公告页大量是导航/FAQ 页，本身并不承载"当前是否招生"的语义。

因此混合策略：
  1) school_year / grade / deadline / phone / application_method → LLM 优先
  2) announcement_status → 规则严格判定优先；规则无法确定时输出 UNKNOWN
     （宁可 UNKNOWN，也不为整页导航垃圾编一个"接受申请"）
  3) LLM 结果必须通过 validate 二次规则校验（父类 validator 会再做一遍）
  4) 任一环节失败 → 该字段降级，不静默通过

这一策略不是"取两者最好的那个凑数"，而是按字段可靠性分工，
每个字段的选择都有上表数据支撑。
"""
from __future__ import annotations

from ..config import FIELD_NAMES
from .base import BaseExtractor, FieldResult, NoneExtractor


class HybridExtractor(BaseExtractor):
    name = "hybrid(llm+strict_rules)"

    def __init__(self):
        from .llm import LLMExtractor
        from .rules import RuleExtractor

        self._llm = LLMExtractor()
        self._rules = RuleExtractor()

    def available(self) -> bool:
        return self._llm.available() and self._rules.available()

    def extract(self, text: str, html: str = "", url: str = "") -> dict[str, FieldResult]:
        if not self._llm.available():
            out = self._rules.extract(text, html, url)
            for f in out.values():
                f.note = (f.note or "") + " [hybrid:llm_unavailable→rules]"
            return out

        llm_res = self._llm.extract(text, html, url)
        rule_res = self._rules.extract(text, html, url)
        res: dict[str, FieldResult] = {}

        # LLM 主导的字段
        for f in ("school_year", "grade", "deadline", "phone", "application_method"):
            lr = llm_res.get(f)
            rr = rule_res.get(f)
            if lr and lr.status == "VALID":
                res[f] = lr
            elif rr and rr.status == "VALID":
                # LLM 没抽到但规则抽到 → 用规则，并标注
                rr.note = (rr.note or "") + " [hybrid:llm_missed→rules]"
                res[f] = rr
            elif lr:
                res[f] = lr
            elif rr:
                res[f] = rr
            else:
                res[f] = FieldResult(f, status="EXTRACT_FAILED", extractor=self.name,
                                     note="LLM 与规则均无结果")

        # 状态字段：规则严格优先。
        #
        # P1 状态评估集实测暴露的真实缺陷：规则无法判定时落到 LLM，
        # LLM 会对几乎任何页面回 ACCEPTING_APPLICATION（80 条中 16 例
        # UNKNOWN→ACCEPTING_APPLICATION）。这是最危险的错误方向——
        # 把一个不承载招生语义的导航页说成"正在招生"。
        #
        # 修正：LLM 必须提供【页面级证据】才可采信其状态。
        # 判据是"招生语义词＋学年/日期语义词同页出现"，
        # 只是菜单里出现"入學"两个字不算。
        rs = rule_res.get("announcement_status")
        ls = llm_res.get("announcement_status")
        if rs and rs.status == "VALID" and rs.value:
            res["announcement_status"] = rs
        elif ls and ls.status == "VALID" and ls.value in {
            "VACANCY_CONFIRMED", "CLOSED", "ACCEPTING_APPLICATION"
        } and self._page_has_status_evidence(text):
            ls.note = (ls.note or "") + " [hybrid:rules_undetermined→llm(有页面级证据)]"
            res["announcement_status"] = ls
        else:
            res["announcement_status"] = FieldResult(
                "announcement_status", status="VALID", value="UNKNOWN",
                extractor=self.name, certainty="heuristic",
                note=("页面未提供足够证据判定招生状态（可能为导航/新闻/FAQ 页），"
                      "按规则输出 UNKNOWN，不默认视为接受申请"),
            )

        # 来源
        res["official_source"] = (llm_res.get("official_source") or rule_res.get("official_source")
                                  or FieldResult("official_source", status="EXTRACT_FAILED",
                                                 extractor=self.name, note="无来源URL"))
        return res

    @staticmethod
    def _page_has_status_evidence(text: str) -> bool:
        """页面是否真的承载"招生状态"语义。

        要求：招生语义词 与 时间锚点（学年/日期词）同时出现，
        且页面正文（剥离菜单后）达到最低长度。
        仅凭菜单里的"入學申請"不足以判定状态。
        """
        import re

        if not text:
            return False
        # 剥离菜单：菜单项无论中英文都是"短标签"，不含句读。
        # 之前用 len>14 过滤，中文菜单/英文菜单项都混进来了。
        # 改为要求"含句读的句子行"，这才是正文的标志。
        PUNCT = ("。", "，", "；", "：", ".", ",", ";", "!", "?", "！", "？")
        body_lines = []
        for ln in text.split("\n"):
            s_ = ln.strip()
            if len(s_) < 18:
                continue
            if any(pc in s_ for pc in PUNCT):
                body_lines.append(s_)
        body = "\n".join(body_lines)
        if len(body) < 100:
            return False
        # 正文里菜单式短标签占比过高 → 仍是导航页
        all_lines = [x.strip() for x in text.split("\n") if x.strip()]
        if all_lines and len(body_lines) / len(all_lines) < 0.08:
            return False
        admission = ("插班", "招生", "入學申請", "入学申请", "叩門", "接受申請",
                     "接受申请", "現正接受", "现正接受", "收生", "轉校", "转校",
                     "admission", "application")
        anchor = re.compile(r"20\d{2}|\d{1,2}\s*月|\d{1,2}/\d{1,2}|"
                            r"(january|february|march|april|may|june|july|august|"
                            r"september|october|november|december)", re.I)
        low = body.lower()
        if not any(w in body or w in low for w in admission):
            return False
        return bool(anchor.search(body))
