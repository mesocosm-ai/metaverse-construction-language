"""``files`` capability port: read-only access confined to configured roots."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .base import CapabilityPort
from .models import (
    CAPABILITY_DENIED,
    CAPABILITY_LIMIT_EXCEEDED,
    CAPABILITY_UNAVAILABLE,
    CapabilityError,
    CapabilityFailure,
    CapabilityResult,
)


class FilesCapability(CapabilityPort):
    name = "files"

    @property
    def enabled(self) -> bool:
        return self.config.files_enabled

    # -- path guard ------------------------------------------------------
    def resolve_path(self, path: Any) -> Path:
        text = str(path or "").strip()
        if not text:
            raise CapabilityError(
                CapabilityFailure("CAPABILITY_INVALID_REQUEST", "路径不能为空")
            )
        candidate = Path(text).expanduser()
        if not candidate.is_absolute():
            candidate = self.config.base_dir / candidate
        try:
            resolved = candidate.resolve(strict=False)
        except OSError as exc:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_DENIED, f"路径无法解析: {exc}")
            ) from exc
        for root in self.config.files_roots:
            if resolved == root or root in resolved.parents:
                return resolved
        raise CapabilityError(
            CapabilityFailure(
                CAPABILITY_DENIED,
                f"路径不在允许的根目录内: {resolved}",
                details={"roots": [str(root) for root in self.config.files_roots]},
            )
        )

    # -- operations ------------------------------------------------------
    def _read_bytes_raw(self, path: Any, limit: int) -> Tuple[bytes, Dict[str, Any]]:
        resolved = self.resolve_path(path)
        try:
            info = resolved.stat()
        except OSError as exc:
            raise CapabilityError(
                CapabilityFailure("CAPABILITY_FAILURE", f"读取失败: {exc}", retryable=True)
            ) from exc
        if not resolved.is_file():
            raise CapabilityError(
                CapabilityFailure("CAPABILITY_INVALID_REQUEST", f"不是普通文件: {resolved}")
            )
        if int(info.st_size) > limit:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, f"文件超过上限 {limit} 字节")
            )
        chunks = []
        total = 0
        try:
            with open(resolved, "rb") as handle:
                while True:
                    if self._cancelled():
                        raise CapabilityError(
                            CapabilityFailure("CAPABILITY_CANCELLED", "能力调用已取消")
                        )
                    chunk = handle.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise CapabilityError(
                            CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, f"文件超过上限 {limit} 字节")
                        )
                    chunks.append(chunk)
        except OSError as exc:
            raise CapabilityError(
                CapabilityFailure("CAPABILITY_FAILURE", f"读取失败: {exc}", retryable=True)
            ) from exc
        return b"".join(chunks), {"bytes": total}

    def read_bytes(self, path: Any, *, max_bytes: Optional[int] = None) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            return self._read_bytes_raw(path, int(max_bytes or self.config.files_max_bytes))

        return self.call("read_bytes", run, target=str(path))

    def read_text(
        self,
        path: Any,
        *,
        encoding: str = "utf-8",
        max_bytes: Optional[int] = None,
    ) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            body, meta = self._read_bytes_raw(path, int(max_bytes or self.config.files_max_bytes))
            try:
                text = body.decode(str(encoding or "utf-8"))
            except (LookupError, UnicodeDecodeError) as exc:
                raise CapabilityError(
                    CapabilityFailure("CAPABILITY_FAILURE", f"文本解码失败({encoding}): {exc}")
                ) from exc
            return text, {**meta, "encoding": str(encoding or "utf-8")}

        return self.call("read_text", run, target=str(path))

    def exists(self, path: Any) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            try:
                resolved = self.resolve_path(path)
            except CapabilityError as exc:
                if exc.code == CAPABILITY_DENIED:
                    return False, {"denied": True}
                raise
            try:
                return resolved.exists(), {}
            except OSError:
                return False, {}

        return self.call("exists", run, target=str(path))

    def stat(self, path: Any) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            resolved = self.resolve_path(path)
            try:
                info = resolved.stat()
            except OSError as exc:
                raise CapabilityError(
                    CapabilityFailure("CAPABILITY_FAILURE", f"无法读取文件信息: {exc}")
                ) from exc
            return (
                {
                    "size": int(info.st_size),
                    "mtime": float(info.st_mtime),
                    "is_file": resolved.is_file(),
                    "is_dir": resolved.is_dir(),
                },
                {},
            )

        return self.call("stat", run, target=str(path))

    # -- helper for ``key`` lowering ------------------------------------
    def unavailable_open(self) -> CapabilityResult:
        return self._fail(
            CAPABILITY_UNAVAILABLE,
            "能力端口 files 未配置（open）",
        )
