"""M5a — 可插拔抽取层。

设计：
- Extractor 接口统一，实现三种：llm_gateway（有 API key 时）/ local_rules（规则）/ none（不可用）。
- 每个字段都返回 (status, value, raw_value, source_span, certainty)。
- 铁律：抽不到就是 SOURCE_MISSING 或 EXTRACT_FAILED，绝不写猜测值。
- source_span 必须能被程序回验为原文 substring，否则降级。
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, asdict
from typing import Any

from ..config import FIELD_NAMES


@dataclass
class FieldResult:
    field: str
    status: str = "SOURCE_MISSING"
    value: Any = None
    raw_value: str | None = None
    source_span: str | None = None
    extractor: str = "none"
    confidence: float = 0.0
    certainty: str = "none"
    note: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class BaseExtractor:
    name = "base"

    def available(self) -> bool:
        return True

    def extract(self, text: str, html: str = "", url: str = "") -> dict[str, FieldResult]:
        raise NotImplementedError


class NoneExtractor(BaseExtractor):
    """抽取器不可用时的显式降级：所有字段 UNEXTRACTED（不是空、不是猜）。"""

    name = "none"

    def available(self) -> bool:
        return False

    def extract(self, text: str, html: str = "", url: str = "") -> dict[str, FieldResult]:
        return {
            f: FieldResult(field=f, status="UNEXTRACTED", extractor="none",
                           note="提取器未配置（LLM 无凭证且规则提取被禁用）")
            for f in FIELD_NAMES
        }
