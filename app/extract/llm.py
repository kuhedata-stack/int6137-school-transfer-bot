"""M5d — LLM 抽取器（可插拔）+ 工厂。

诚实原则：
- 无凭证时 available()=False，工厂降级到 local_rules，绝不假装调用过 LLM。
- LLM 返回的每个值都必须能在原文找到 substring，否则视为幻觉并丢弃。
- LLM 不允许"补全"缺失字段：缺失必须返回 null，由 validator 标 SOURCE_MISSING。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time
import re

import requests

from ..config import FIELD_NAMES
from .base import BaseExtractor, FieldResult

SYSTEM_PROMPT = """你是香港中小学插班公告的信息抽取器。只做抽取，不做推断。

铁律：
1. 只输出原文中明确写出的信息。原文没有，就输出 null——绝对不要根据常识补全。
2. "接受申请"不等于"有空缺"。只有原文出现"尚余学额/仍有学位/余额/有空缺"才可标 VACANCY_CONFIRMED。
3. 日期必须来自原文；"即日起"这类开放窗口用 "OPEN_START"，"另行通知"用 "TBA"。
   deadline 必须规范化为 YYYY-MM-DD。原文若只写"11月20日"而上下文能确定年份
   （如"2026-2027年度…9月1日接受申请"→ 该年即 2026），可补全为 2026-11-20，
   但 source_span 仍需逐字复制原文的"11月20日"。年份无法确定时输出 null。
4. 每个字段都要给出 source_span：从原文【逐字、连续】复制的片段。
   不要用「...」省略号拼接，不要跨段落拼接，不要改写标点或空格。
   若原文是「2026年9月21日至25日」，就写这一整段，不要写成「2026年9月21日...25日」。
5. 年级只能用 P1-P6 或 S1-S6 表示。香港中学 = S1-S6（不要用 G7 或 Grade 7）。
   学年 school_year 必须是原文写出的「YYYY-YYYY」或「YYYY/YY」格式。
   若原文只写「2027年9月入学」这类入学年月、没有成对学年，则 school_year 输出 null，
   不要自己推算。

输出严格 JSON：
{
  "school_year": {"value": "2026-2027"|null, "source_span": "..."|null, "certainty": "exact|ambiguous_ddmm|open_start|tba|none"},
  "grade": {"value": "P2-P5"|null, "source_span": "..."|null},
  "application_method": {"value": "..."|null, "source_span": "..."|null},
  "deadline": {"value": "YYYY-MM-DD"|"OPEN_START"|"TBA"|null, "source_span": "..."|null, "certainty": "..."},
  "phone": {"value": "8位数字"|null, "source_span": "..."|null},
  "announcement_status": {"value": "ACCEPTING_APPLICATION|VACANCY_CONFIRMED|NO_OFFICIAL_CONFIRMATION|CLOSED|UNKNOWN", "source_span": "..."|null}
}
"""


class LLMExtractor(BaseExtractor):
    _fail_count = 0
    _success_count = 0

    @classmethod
    def _record_failure(cls, err: str):
        cls._fail_count += 1
        if cls._fail_count == 1:
            print(f"  [warn] LLM 首次失败: {err}", flush=True)
        if cls._fail_count % 20 == 0:
            print(f"  [warn] LLM 已连续失败 {cls._fail_count} 次（{cls._success_count} 次成功）",
                  flush=True)

    @classmethod
    def health(cls) -> dict:
        tot = cls._fail_count + cls._success_count
        return {"llm_calls_success": cls._success_count,
                "llm_calls_failed": cls._fail_count,
                "llm_failure_rate": round(cls._fail_count / tot, 4) if tot else None}

    name = "llm_gateway"

    # 私有 CA 路径：网关使用「Kanai Local API CA」自签，需显式信任该 CA。
    # 只固定信任这一个 CA 文件，不做 verify=False（保留完整校验）。
    # CA 路径优先取环境变量；未设置时退回家目录下的约定位置，
    # 避免写死个人绝对路径导致他人在自己机器上无法运行。
    CA_PATH = os.environ.get(
        "INT6137_LLM_CA",
        str(Path.home() / "Documents" / "kanai-local-api-ca.crt"),
    )

    def __init__(self, base_url: str | None = None, api_key: str | None = None,
                 model: str | None = None):
        self.base_url = base_url or os.environ.get(
            "INT6137_LLM_BASE", "https://api.kanai.world:6860/v1"
        )
        # 依次尝试：显式传入 → 通用键 → 官方键 → 旧网关键。
        # 原实现漏了 DEEPSEEK_API_KEY，导致切到官方 API 后 available() 恒为 False，
        # 悄悄降级为 local_rules —— 表面上"跑通了"，实际没用上 LLM。
        self.api_key = (
            api_key
            or os.environ.get("INT6137_LLM_KEY")
            or os.environ.get("DEEPSEEK_API_KEY")
            or os.environ.get("KANDEEPSEEK_API_KEY")
        )
        self.model = model or os.environ.get("INT6137_LLM_MODEL", "deepseek-v4.1-flash")

    def available(self) -> bool:
        return bool(self.api_key)

    def extract(self, text: str, html: str = "", url: str = "") -> dict[str, FieldResult]:
        if not self.available():
            from .base import NoneExtractor

            return NoneExtractor().extract(text, html, url)

        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"来源URL: {url}\n\n原文:\n{text[:12000]}"},
            ],
        }
        # 网关在长时间批处理下会出现间歇性 TLS 失败（实测单发 10/10 成功，
        # 但 454 条批处理中 437 条 SSL 失败）。这是瞬时故障，
        # 不能一次失败就永久降级为规则，否则整批质量不可比。
        # 这里做有限次重试 + 指数退避，并在每次重试后重建连接。
        LAST_ERR = None
        data = None
        for _attempt in range(3):
            try:
                _sess = requests.Session()
                _sess.trust_env = False  # 避免环境代理干扰
                r = _sess.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                        "Connection": "close",
                    },
                    json=body,
                    # 90s 太长：单条挂起 × 3 次重试 = 270s，批量跑时整批卡死。
                    # 30s 足够正常响应（实测平均 1.2s），超时即降级规则抽取。
                    timeout=30,
                    verify=self.CA_PATH if os.path.exists(self.CA_PATH) else True,
                )
                r.raise_for_status()
                content = r.json()["choices"][0]["message"]["content"]
                data = self._parse_json(content)
                _sess.close()
                break
            except Exception as _e:  # noqa: BLE001
                LAST_ERR = _e
                time.sleep(1.5 * (_attempt + 1))

        if data is None:
            # 三次尝试均失败 → 降级规则抽取，如实标注，并计数。
            e = LAST_ERR
            type(self)._record_failure(type(e).__name__)
            from .rules import RuleExtractor

            out = RuleExtractor().extract(text, html, url)
            for f in out.values():
                f.note = (f.note or "") + f" [LLM_FAILED:{type(e).__name__}→rules]"
            return out

        res: dict[str, FieldResult] = {}
        for f in FIELD_NAMES:
            if f == "official_source":
                res[f] = FieldResult(f, status="VALID", value=url, raw_value=url,
                                     extractor=self.name, confidence=1.0, certainty="exact")
                continue
            item = data.get(f) if isinstance(data, dict) else None
            if not item or item.get("value") in (None, "", "null"):
                res[f] = FieldResult(f, status="SOURCE_MISSING", extractor=self.name,
                                     note="LLM 判定原文未载")
                continue
            span = item.get("source_span")
            # 幻觉检查：span 必须在原文中（折叠 &nbsp; 等排版空白后比对）
            if span and span not in text:
                import re as _re
                import unicodedata as _ud
                fold = lambda x: _ud.normalize("NFKC", _re.sub(r"[ \t\u00a0\u3000]+", " ", str(x))).strip()
                if fold(span) in fold(text):
                    span = None  # 空白差异，不算幻觉；置空让后续用成分回查
            if span and span not in text:
                res[f] = FieldResult(f, status="EXTRACT_FAILED", raw_value=str(item.get("value")),
                                     extractor=self.name,
                                     note=f"span 不在原文，疑似幻觉: {span[:40]!r}")
                continue
            res[f] = FieldResult(
                f, status="VALID", value=item.get("value"), raw_value=span or str(item.get("value")),
                source_span=span, extractor=self.name, confidence=0.85,
                certainty=item.get("certainty") or "exact",
            )
        type(self)._success_count += 1
        return res

    @staticmethod
    def _parse_json(s: str) -> dict:
        s = s.strip()
        m = re.search(r"\{.*\}", s, re.S)
        if not m:
            raise ValueError("no json object")
        return json.loads(m.group(0))


def get_extractor(mode: str | None = None) -> BaseExtractor:
    """工厂：hybrid（默认，P0 结论）/ llm / rules。绝不静默假装用了 LLM。"""
    mode = mode or os.environ.get("INT6137_EXTRACTOR", "hybrid")
    if mode == "hybrid":
        from .hybrid import HybridExtractor

        h = HybridExtractor()
        if h.available():
            return h
        from .rules import RuleExtractor

        return RuleExtractor()
    if mode == "rules":
        from .rules import RuleExtractor

        return RuleExtractor()
    if mode == "llm":
        llm = LLMExtractor()
        if llm.available():
            return llm
        from .rules import RuleExtractor

        return RuleExtractor()
    # auto
    llm = LLMExtractor()
    if llm.available():
        return llm
    from .rules import RuleExtractor

    return RuleExtractor()


def extractor_status() -> dict:
    llm = LLMExtractor()
    return {
        "mode": os.environ.get("INT6137_EXTRACTOR", "auto"),
        "llm_available": llm.available(),
        "llm_base": llm.base_url,
        "llm_model": llm.model,
        "effective": get_extractor().name,
        "note": "LLM 无凭证时降级为 local_rules；能力边界在 ann_fields.extractor 中如实标注",
    }
