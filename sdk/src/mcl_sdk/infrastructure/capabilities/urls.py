"""``urls`` capability: deterministic URL helpers (never touches the network)."""

from __future__ import annotations

import urllib.parse
from typing import Any, Iterable, Mapping

from .base import CapabilityPort


class UrlsCapability(CapabilityPort):
    name = "urls"

    @property
    def enabled(self) -> bool:
        return True

    def quote(self, value: Any, safe: str = "") -> str:
        return urllib.parse.quote(str(value or ""), safe=str(safe or ""))

    def unquote(self, value: Any) -> str:
        return urllib.parse.unquote(str(value or ""))

    def urlencode(self, params: Any) -> str:
        if isinstance(params, Mapping):
            return urllib.parse.urlencode(dict(params))
        if isinstance(params, Iterable):
            pairs = []
            for item in params:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    pairs.append((item[0], item[1]))
            return urllib.parse.urlencode(pairs)
        return urllib.parse.urlencode({"value": params})

    def parse_qs(self, query: Any) -> dict:
        return urllib.parse.parse_qs(str(query or ""))

    def urlsplit(self, url: Any):
        return urllib.parse.urlsplit(str(url or ""))

    def urljoin(self, base: Any, path: Any) -> str:
        return urllib.parse.urljoin(str(base or ""), str(path or ""))
