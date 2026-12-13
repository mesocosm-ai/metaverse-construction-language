"""``http`` capability port: allowlisted, size- and time-bounded GET requests."""

from __future__ import annotations

import ipaddress
import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Mapping, Optional, Tuple

from .base import CapabilityPort
from .models import (
    CAPABILITY_DENIED,
    CAPABILITY_FAILURE,
    CAPABILITY_INVALID_REQUEST,
    CAPABILITY_LIMIT_EXCEEDED,
    CAPABILITY_TIMEOUT,
    CapabilityError,
    CapabilityFailure,
    CapabilityResult,
)

_MAX_HEADERS = 32
_MAX_HEADER_CHARS = 8192

# Neutral default so the open-source runtime never advertises a product brand to
# third-party servers; hosts override it through ``MCL_CAP_HTTP_UA``.
DEFAULT_USER_AGENT = "MCL-Capability/1.0"


def _is_private_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


class _ValidatingRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, port: "HttpCapability") -> None:
        super().__init__()
        self.port = port
        self.count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - stdlib signature
        self.count += 1
        if self.count > self.port.config.http_max_redirects:
            raise urllib.error.HTTPError(
                newurl,
                code,
                f"重定向次数超过上限 {self.port.config.http_max_redirects}",
                headers,
                fp,
            )
        self.port._validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HttpCapability(CapabilityPort):
    name = "http"

    @property
    def enabled(self) -> bool:
        return self.config.http_enabled

    # -- policy ----------------------------------------------------------
    def _validate_url(self, url: str) -> urllib.parse.SplitResult:
        text = str(url or "").strip()
        if not text:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_INVALID_REQUEST, "URL 不能为空")
            )
        try:
            parsed = urllib.parse.urlsplit(text)
        except ValueError as exc:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_INVALID_REQUEST, f"URL 无法解析: {exc}")
            ) from exc
        scheme = str(parsed.scheme or "").lower()
        if scheme not in {"http", "https"}:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_DENIED, f"只允许 http(s) URL，收到 {scheme or '<空>'}")
            )
        if scheme == "http" and not (self.config.http_allow_http or self.config.http_allow_private):
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_DENIED, "只允许 https URL（MCL_CAP_HTTP_ALLOW_HTTP 可放开）")
            )
        if parsed.username or parsed.password:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_DENIED, "URL 不得携带凭据")
            )
        host = str(parsed.hostname or "").lower()
        if not host:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_INVALID_REQUEST, "URL 缺少主机名")
            )
        netloc = str(parsed.netloc or "").lower()
        allowed = self.config.http_hosts
        if not any(entry == host or entry == netloc for entry in allowed):
            raise CapabilityError(
                CapabilityFailure(
                    CAPABILITY_DENIED,
                    f"域名 {host} 不在白名单内",
                    details={"host": host},
                )
            )
        if not self.config.http_allow_private:
            try:
                infos = socket.getaddrinfo(host, parsed.port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM)
            except OSError as exc:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_FAILURE, f"域名解析失败: {host}: {exc}")
                ) from exc
            for info in infos:
                address = info[4][0]
                if _is_private_address(address):
                    raise CapabilityError(
                        CapabilityFailure(
                            CAPABILITY_DENIED,
                            f"域名 {host} 解析到私有/本机地址 {address}",
                        )
                    )
        return parsed

    def _build_headers(self, headers: Optional[Mapping[str, Any]]) -> Dict[str, str]:
        user_agent = getattr(self.config, "http_user_agent", "") or DEFAULT_USER_AGENT
        output: Dict[str, str] = {"User-Agent": user_agent}
        if not headers:
            return output
        if not isinstance(headers, Mapping):
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_INVALID_REQUEST, "headers 必须是映射")
            )
        if len(headers) > _MAX_HEADERS:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, f"请求头数量超过上限 {_MAX_HEADERS}")
            )
        total = 0
        for key, value in headers.items():
            name = str(key or "").strip()
            text = str(value or "")
            if not name or "\n" in name or "\r" in name or "\n" in text or "\r" in text:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_INVALID_REQUEST, "请求头包含非法字符")
                )
            total += len(name) + len(text)
            if total > _MAX_HEADER_CHARS:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, "请求头总长度超过上限")
                )
            output[name] = text
        return output

    # -- transport -------------------------------------------------------
    def _fetch(
        self,
        url: str,
        headers: Optional[Mapping[str, Any]],
        timeout_ms: Optional[int],
    ) -> Tuple[bytes, Dict[str, Any]]:
        parsed = self._validate_url(url)
        request = urllib.request.Request(
            urllib.parse.urlunsplit(parsed),
            headers=self._build_headers(headers),
            method="GET",
        )
        opener = urllib.request.build_opener(_ValidatingRedirectHandler(self))
        effective = self._effective_timeout_ms(timeout_ms, self.config.http_timeout_ms)
        if effective <= 0:
            raise CapabilityError(CapabilityFailure(CAPABILITY_TIMEOUT, "没有剩余墙钟预算"))
        max_bytes = int(self.config.http_max_bytes)
        chunks = []
        total = 0
        try:
            with opener.open(request, timeout=effective / 1000.0) as response:
                while True:
                    if self._cancelled():
                        raise CapabilityError(
                            CapabilityFailure("CAPABILITY_CANCELLED", "能力调用已取消")
                        )
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise CapabilityError(
                            CapabilityFailure(
                                CAPABILITY_LIMIT_EXCEEDED,
                                f"响应体超过上限 {max_bytes} 字节",
                            )
                        )
                    chunks.append(chunk)
                status = int(getattr(response, "status", 0) or response.getcode() or 0)
                response_headers = dict(response.headers.items()) if response.headers else {}
        except urllib.error.HTTPError as exc:
            raise CapabilityError(
                CapabilityFailure(
                    CAPABILITY_FAILURE,
                    f"HTTP {exc.code}: {exc.reason}",
                    retryable=int(exc.code or 0) >= 500,
                    details={"status": int(exc.code or 0)},
                )
            ) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_TIMEOUT, f"请求超时: {reason}", retryable=True)
                ) from exc
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_FAILURE, f"请求失败: {reason}", retryable=True)
            ) from exc
        body = b"".join(chunks)
        return body, {
            "status": status,
            "headers": response_headers,
            "bytes": len(body),
            "url": urllib.parse.urlunsplit(parsed),
        }

    def get_text(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, Any]] = None,
        timeout_ms: Optional[int] = None,
    ) -> CapabilityResult:
        return self.call(
            "get_text",
            lambda _timeout: self._decode_text(self._fetch(url, headers, timeout_ms)),
            target=str(url),
            timeout_ms=timeout_ms,
            default_timeout_ms=self.config.http_timeout_ms,
        )

    def get_json(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, Any]] = None,
        timeout_ms: Optional[int] = None,
    ) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            text, meta = self._decode_text(self._fetch(url, headers, timeout_ms))
            try:
                data = json.loads(text)
            except ValueError as exc:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_FAILURE, f"响应不是合法 JSON: {exc}")
                ) from exc
            return data, meta

        return self.call(
            "get_json",
            run,
            target=str(url),
            timeout_ms=timeout_ms,
            default_timeout_ms=self.config.http_timeout_ms,
        )

    def get_bytes(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, Any]] = None,
        timeout_ms: Optional[int] = None,
    ) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            body, meta = self._fetch(url, headers, timeout_ms)
            return body, meta

        return self.call(
            "get_bytes",
            run,
            target=str(url),
            timeout_ms=timeout_ms,
            default_timeout_ms=self.config.http_timeout_ms,
        )

    @staticmethod
    def _decode_text(payload: Tuple[bytes, Dict[str, Any]]) -> Tuple[str, Dict[str, Any]]:
        body, meta = payload
        encoding = "utf-8"
        headers = meta.get("headers") or {}
        content_type = ""
        for key, value in headers.items():
            if str(key).lower() == "content-type":
                content_type = str(value)
                break
        try:
            import email.message

            message = email.message.Message()
            message["content-type"] = content_type
            encoding = message.get_content_charset() or "utf-8"
        except Exception:  # pragma: no cover - defensive
            encoding = "utf-8"
        try:
            text = body.decode(encoding, errors="replace")
        except LookupError:
            text = body.decode("utf-8", errors="replace")
            encoding = "utf-8"
        updated = dict(meta)
        updated["encoding"] = encoding
        return text, updated
