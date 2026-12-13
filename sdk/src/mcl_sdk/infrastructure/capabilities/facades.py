"""Port-backed façades for the opt-in compatibility import lowering.

These objects are *not* the standard-library modules.  They expose only the
shapes the Space corpus uses and route every host interaction through a
capability port, so ``MCL_CAP_COMPAT_IMPORTS=1`` can compile existing method
bodies without handing the sandbox the real ``urllib``/``os``/``zipfile``.

Every façade set is bound to one invocation's cloned ports; nothing is stored
in module globals, so concurrent invocations cannot share a budget or audit
context.
"""

from __future__ import annotations

import csv as _csv
import functools
import html as _html
import io as _io
import os as _os
import re as _re
import types
import zipfile as _zipfile
import zlib as _zlib
from typing import Any, Dict, Iterable, List, Optional, Tuple
from xml.etree import ElementTree as _ET

from .models import (
    CAPABILITY_DENIED,
    CAPABILITY_INVALID_REQUEST,
    CAPABILITY_LIMIT_EXCEEDED,
    CAPABILITY_UNAVAILABLE,
    CapabilityError,
    CapabilityFailure,
    CapabilityResult,
)

_DOCTYPE_RE = _re.compile(r"<!(?:DOCTYPE|ENTITY)", _re.IGNORECASE)


def _failure(result: CapabilityResult) -> CapabilityFailure:
    return result.error or CapabilityFailure("CAPABILITY_FAILURE", "能力调用失败")


def _unwrap(result: CapabilityResult) -> Any:
    if result.ok:
        return result.value
    raise CapabilityError(_failure(result))


# ---------------------------------------------------------------------------
# urllib
# ---------------------------------------------------------------------------


class _Request:
    def __init__(
        self,
        url: str,
        data: Any = None,
        headers: Optional[Dict[str, str]] = None,
        origin_req_host: Any = None,
        unverifiable: bool = False,
        method: Optional[str] = None,
    ) -> None:
        self.full_url = str(url)
        self.data = data
        self.headers = dict(headers or {})
        self.method = method or ("POST" if data is not None else "GET")

    def get_header(self, name: str, default: Any = None) -> Any:
        for key, value in self.headers.items():
            if str(key).lower() == str(name).lower():
                return value
        return default

    def add_header(self, name: str, value: str) -> None:
        self.headers[str(name)] = str(value)


class _HttpResponse:
    def __init__(self, body: bytes, meta: Dict[str, Any]) -> None:
        self._body = body
        self._offset = 0
        self.status = int(meta.get("status") or 0)
        self.headers = dict(meta.get("headers") or {})
        self.url = str(meta.get("url") or "")
        self.reason = ""

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            chunk = self._body[self._offset:]
            self._offset = len(self._body)
            return chunk
        chunk = self._body[self._offset:self._offset + int(size)]
        self._offset += len(chunk)
        return chunk

    def readline(self, size: int = -1) -> bytes:
        if self._offset >= len(self._body):
            return b""
        newline = self._body.find(b"\n", self._offset)
        end = len(self._body) if newline < 0 else newline + 1
        if size is not None and size > 0:
            end = min(end, self._offset + size)
        chunk = self._body[self._offset:end]
        self._offset = end
        return chunk

    def getcode(self) -> int:
        return self.status

    def geturl(self) -> str:
        return self.url

    def close(self) -> None:
        self._offset = len(self._body)

    def __enter__(self) -> "_HttpResponse":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def __iter__(self) -> Iterable[bytes]:
        while True:
            line = self.readline()
            if not line:
                return
            yield line


class _URLError(OSError):
    def __init__(self, reason: Any) -> None:
        super().__init__(str(reason))
        self.reason = reason


class _HTTPError(_URLError):
    def __init__(self, url: str, code: int, msg: str, hdrs: Any = None, fp: Any = None) -> None:
        super().__init__(msg)
        self.url = url
        self.code = int(code)
        self.hdrs = hdrs or {}
        self.fp = fp


class _ParseFacade:
    def __init__(self, urls: Any) -> None:
        self._urls = urls

    def quote(self, value: Any, safe: str = "/") -> str:
        return self._urls.quote(value, safe=safe)

    def unquote(self, value: Any) -> str:
        return self._urls.unquote(value)

    def urlencode(self, params: Any, doseq: bool = False) -> str:
        return self._urls.urlencode(params)

    def parse_qs(self, query: Any) -> Dict[str, List[str]]:
        return self._urls.parse_qs(query)

    def urlsplit(self, url: Any):
        return self._urls.urlsplit(url)

    def urljoin(self, base: Any, path: Any) -> str:
        return self._urls.urljoin(base, path)


# ---------------------------------------------------------------------------
# open / os
# ---------------------------------------------------------------------------


class _FileHandle:
    def __init__(self, data: bytes, *, name: str, mode: str, encoding: Optional[str]) -> None:
        self._buffer = _io.BytesIO(data)
        self.name = name
        self.mode = mode
        self.encoding = encoding
        self._encoding = encoding or "utf-8"
        self._text = "b" not in mode

    def read(self, size: int = -1) -> Any:
        payload = self._buffer.read(size)
        return payload.decode(self._encoding, errors="replace") if self._text else payload

    def readline(self, size: int = -1) -> Any:
        payload = self._buffer.readline(size)
        return payload.decode(self._encoding, errors="replace") if self._text else payload

    def readlines(self) -> List[Any]:
        return list(self)

    def __iter__(self) -> Iterable[Any]:
        while True:
            line = self.readline()
            if not line:
                return
            yield line

    def close(self) -> None:
        self._buffer.close()

    def __enter__(self) -> "_FileHandle":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


class _OsPathFacade:
    def __init__(self, files: Any) -> None:
        self._files = files

    def exists(self, path: Any) -> bool:
        result = self._files.exists(path)
        if result.ok:
            return bool(result.value)
        if result.error and result.error.code == CAPABILITY_UNAVAILABLE:
            raise CapabilityError(result.error)
        return False

    def isfile(self, path: Any) -> bool:
        result = self._files.stat(path)
        if result.ok:
            return bool((result.value or {}).get("is_file"))
        if result.error and result.error.code == CAPABILITY_UNAVAILABLE:
            raise CapabilityError(result.error)
        return False

    def isdir(self, path: Any) -> bool:
        result = self._files.stat(path)
        if result.ok:
            return bool((result.value or {}).get("is_dir"))
        if result.error and result.error.code == CAPABILITY_UNAVAILABLE:
            raise CapabilityError(result.error)
        return False

    def getsize(self, path: Any) -> int:
        result = self._files.stat(path)
        if not result.ok:
            raise CapabilityError(_failure(result))
        return int((result.value or {}).get("size") or 0)

    @staticmethod
    def join(*parts: Any) -> str:
        return _os.path.join(*[str(part) for part in parts])

    @staticmethod
    def basename(path: Any) -> str:
        return _os.path.basename(str(path))

    @staticmethod
    def dirname(path: Any) -> str:
        return _os.path.dirname(str(path))

    @staticmethod
    def splitext(path: Any) -> Tuple[str, str]:
        return _os.path.splitext(str(path))

    @staticmethod
    def abspath(path: Any) -> str:
        return _os.path.abspath(str(path))


# ---------------------------------------------------------------------------
# façade bundle bound to one invocation
# ---------------------------------------------------------------------------


class _FacadeBundle:
    def __init__(self, clients: Dict[str, Any], config: Any) -> None:
        self.clients = clients
        self.config = config

    # -- urllib ----------------------------------------------------------
    def urlopen(self, request: Any, data: Any = None, timeout: Optional[float] = None, **kwargs: Any) -> _HttpResponse:
        if data is not None:
            raise _URLError(CapabilityError(CapabilityFailure(CAPABILITY_DENIED, "只允许 GET 请求")))
        if isinstance(request, _Request):
            url = request.full_url
            headers = dict(request.headers)
            data = request.data
        else:
            url = str(request)
            headers = {}
        if data is not None:
            raise _URLError(CapabilityError(CapabilityFailure(CAPABILITY_DENIED, "只允许 GET 请求")))
        timeout_ms = int(max(1, float(timeout) * 1000)) if timeout else None
        result = self.clients["http"].get_bytes(url, headers=headers or None, timeout_ms=timeout_ms)
        if not result.ok:
            raise _URLError(CapabilityError(_failure(result)))
        return _HttpResponse(result.value or b"", result.meta or {})

    # -- open ------------------------------------------------------------
    def open(
        self,
        path: Any,
        mode: str = "r",
        buffering: Any = None,
        encoding: Optional[str] = None,
        **kwargs: Any,
    ) -> _FileHandle:
        mode_text = str(mode or "r")
        if any(flag in mode_text for flag in ("w", "a", "x", "+")):
            raise CapabilityError(CapabilityFailure(CAPABILITY_DENIED, "files 端口只允许只读 open"))
        result = self.clients["files"].read_bytes(path)
        if not result.ok:
            failure = _failure(result)
            raise OSError(f"[{failure.code}] {failure.message}")
        return _FileHandle(result.value or b"", name=str(path), mode=mode_text, encoding=encoding)

    # -- zipfile ---------------------------------------------------------
    def make_zipfile_class(self) -> type:
        bundle = self

        class ZipFile:
            def __init__(self, file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> None:
                if str(mode or "r") != "r":
                    raise CapabilityError(CapabilityFailure(CAPABILITY_DENIED, "zipfile 只允许只读模式"))
                result = bundle.clients["files"].read_bytes(file)
                if not result.ok:
                    raise CapabilityError(_failure(result))
                try:
                    self._zip = _zipfile.ZipFile(_io.BytesIO(result.value or b""))
                except _zipfile.BadZipFile as exc:
                    raise CapabilityError(
                        CapabilityFailure(CAPABILITY_INVALID_REQUEST, f"不是合法的 zip: {exc}")
                    ) from exc

            def namelist(self) -> List[str]:
                return list(self._zip.namelist())

            def read(self, name: Any, pwd: Any = None) -> bytes:
                info = self._zip.getinfo(str(name))
                limit = int(bundle.config.documents_max_bytes)
                if int(info.file_size or 0) > limit:
                    raise CapabilityError(CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, "zip 成员超过文档上限"))
                data = self._zip.read(str(name), pwd=pwd)
                if len(data) > limit:
                    raise CapabilityError(CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, "zip 成员解压后超过文档上限"))
                return data

            def close(self) -> None:
                self._zip.close()

            def __enter__(self) -> "ZipFile":
                return self

            def __exit__(self, *exc: Any) -> None:
                self.close()

        return ZipFile

    # -- xml / zlib ------------------------------------------------------
    def et_fromstring(self, text: Any, parser: Any = None) -> Any:
        payload = text if isinstance(text, bytes) else str(text or "").encode("utf-8")
        if len(payload) > int(self.config.documents_max_bytes):
            raise CapabilityError(CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, "XML 超过文档上限"))
        if _DOCTYPE_RE.search(payload.decode("utf-8", errors="ignore")):
            raise CapabilityError(CapabilityFailure(CAPABILITY_DENIED, "XML 包含 DOCTYPE/ENTITY，已拒绝解析"))
        return _ET.fromstring(payload)

    def zlib_decompress(self, data: Any, wbits: int = 15, bufsize: int = 16384) -> bytes:
        raw = bytes(data or b"")
        limit = int(self.config.documents_max_bytes)
        try:
            engine = _zlib.decompressobj(wbits)
            output = engine.decompress(raw, limit)
            if engine.unconsumed_tail or not engine.eof:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, "解压输出超过上限")
                )
            return output
        except _zlib.error as exc:
            raise CapabilityError(CapabilityFailure("CAPABILITY_FAILURE", f"zlib 解压失败: {exc}")) from exc


def build_facades(
    cloned_ports: Dict[str, Any],
    capability_config: Any,
    budget: Any,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    bundle = _FacadeBundle(cloned_ports, capability_config)

    error_namespace = types.SimpleNamespace(URLError=_URLError, HTTPError=_HTTPError)
    request_namespace = types.SimpleNamespace(Request=_Request, urlopen=bundle.urlopen)
    parse_namespace = _ParseFacade(cloned_ports["urls"])
    urllib_root = types.SimpleNamespace(
        request=request_namespace,
        parse=parse_namespace,
        error=error_namespace,
    )
    os_root = types.SimpleNamespace(path=_OsPathFacade(cloned_ports["files"]))
    zipfile_root = types.SimpleNamespace(
        ZipFile=bundle.make_zipfile_class(),
        BadZipFile=_zipfile.BadZipFile,
        ZIP_STORED=_zipfile.ZIP_STORED,
        ZIP_DEFLATED=_zipfile.ZIP_DEFLATED,
    )
    etree_root = types.SimpleNamespace(
        fromstring=bundle.et_fromstring,
        ParseError=_ET.ParseError,
        Element=_ET.Element,
        ElementTree=_ET.ElementTree,
    )
    xml_root = types.SimpleNamespace(etree=types.SimpleNamespace(ElementTree=etree_root))
    csv_root = types.SimpleNamespace(
        reader=_csv.reader,
        writer=_csv.writer,
        Sniffer=_csv.Sniffer,
        Dialect=_csv.Dialect,
        Error=_csv.Error,
    )
    io_root = types.SimpleNamespace(StringIO=_io.StringIO, BytesIO=_io.BytesIO, TextIOWrapper=_io.TextIOWrapper)
    html_root = types.SimpleNamespace(escape=_html.escape, unescape=_html.unescape)
    zlib_root = types.SimpleNamespace(decompress=bundle.zlib_decompress, error=_zlib.error)

    modules = {
        "urllib": urllib_root,
        "os": os_root,
        "zipfile": zipfile_root,
        "csv": csv_root,
        "io": io_root,
        "html": html_root,
        "zlib": zlib_root,
        "xml": xml_root,
    }
    return modules, {"open": bundle.open}
