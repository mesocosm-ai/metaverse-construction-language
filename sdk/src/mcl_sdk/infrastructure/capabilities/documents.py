"""``documents`` capability: stdlib xlsx/csv/html parsing plus optional adapters.

The stdlib parsers are always available.  Path-based calls delegate to the
``files`` port, so the files policy is enforced in one place.  DOCX/PDF parsing
is delegated to an explicitly configured host adapter; without one the call
fails with ``CAPABILITY_ADAPTER_MISSING`` rather than silently trying to import
third-party packages into the sandbox.
"""

from __future__ import annotations

import csv
import html as html_module
import importlib
import io
import re
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from .base import CapabilityPort
from .models import (
    CAPABILITY_ADAPTER_MISSING,
    CAPABILITY_INVALID_REQUEST,
    CAPABILITY_LIMIT_EXCEEDED,
    CAPABILITY_UNAVAILABLE,
    CapabilityError,
    CapabilityFailure,
    CapabilityResult,
)

_DOCTYPE_RE = re.compile(r"<!(?:DOCTYPE|ENTITY)", re.IGNORECASE)


def _col_index(ref: Any) -> int:
    letters = ""
    for char in str(ref or ""):
        if char.isalpha():
            letters += char
        else:
            break
    if not letters:
        return -1
    index = 0
    for char in letters.upper():
        index = index * 26 + (ord(char) - 64)
    return index - 1


def _normalize_columns(raw: List[Any]) -> List[str]:
    columns: List[str] = []
    seen: Dict[str, int] = {}
    for index, value in enumerate(raw):
        text = str(value or "").strip() or f"列{index + 1}"
        count = seen.get(text, 0)
        seen[text] = count + 1
        columns.append(text if count == 0 else f"{text}_{count + 1}")
    return columns


class DocumentsCapability(CapabilityPort):
    name = "documents"

    @property
    def enabled(self) -> bool:
        return True

    # -- helpers ---------------------------------------------------------
    def _files(self):
        files = getattr(self, "files_port", None)
        if files is not None:
            return files
        runtime = getattr(self, "runtime", None)
        if runtime is None:
            return None
        return getattr(runtime, "files", None)

    def _read_via_files(self, path: Any) -> bytes:
        files = self._files()
        if files is None or not files.enabled:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_UNAVAILABLE, "documents 路径解析需要 files 端口")
            )
        result = files.read_bytes(path)
        if not result.ok:
            raise CapabilityError(result.error or CapabilityFailure("CAPABILITY_FAILURE", "读取失败"))
        return result.value or b""

    def _guard_xml(self, payload: bytes, *, label: str) -> bytes:
        if len(payload) > self.config.documents_max_bytes:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, f"{label} 超过文档上限")
            )
        if _DOCTYPE_RE.search(payload.decode("utf-8", errors="ignore")):
            raise CapabilityError(
                CapabilityFailure("CAPABILITY_DENIED", f"{label} 包含 DOCTYPE/ENTITY，已拒绝解析")
            )
        return payload

    def _parse_xml(self, payload: bytes, *, label: str = "XML"):
        return ET.fromstring(self._guard_xml(payload, label=label))

    def _adapter(self, spec: str) -> Callable[[str], str]:
        text = str(spec or "").strip()
        if not text:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_ADAPTER_MISSING, "未配置可选宿主适配器")
            )
        if ":" not in text:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_ADAPTER_MISSING, f"适配器配置应形如 module:function: {text}")
            )
        module_name, function_name = text.split(":", 1)
        try:
            module = importlib.import_module(module_name)
            function = getattr(module, function_name)
        except (ImportError, AttributeError) as exc:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_ADAPTER_MISSING, f"适配器不可用: {exc}")
            ) from exc
        if not callable(function):
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_ADAPTER_MISSING, f"适配器 {text} 不可调用")
            )
        return function

    # -- xlsx ------------------------------------------------------------
    def xlsx_sheets(self, path: Any) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            raw = self._read_via_files(path)
            if len(raw) > self.config.documents_max_bytes:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, "xlsx 超过文档上限")
                )
            try:
                archive = zipfile.ZipFile(io.BytesIO(raw))
            except zipfile.BadZipFile as exc:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_INVALID_REQUEST, f"不是合法的 xlsx: {exc}")
                ) from exc
            try:
                names = set(archive.namelist())
                total_uncompressed = 0
                for info in archive.infolist():
                    total_uncompressed += int(info.file_size or 0)
                    if total_uncompressed > self.config.documents_max_bytes:
                        raise CapabilityError(
                            CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, "xlsx 解压后超过文档上限")
                        )
                shared = self._shared_strings(archive, names)
                sheets = self._sheet_table(archive, names)
                parsed = []
                for name, target in sheets:
                    if target not in names:
                        continue
                    root = self._parse_xml(archive.read(target), label=f"sheet {target}")
                    grid = self._sheet_grid(root, shared)
                    if not grid:
                        parsed.append({"name": name, "columns": ["列1"], "rows": []})
                        continue
                    columns = _normalize_columns(grid[0][:40])
                    rows = [row[: len(columns)] for row in grid[1:]]
                    parsed.append({"name": name, "columns": columns, "rows": rows})
                return parsed, {"bytes": len(raw), "sheets": len(parsed)}
            finally:
                archive.close()

        return self.call("xlsx_sheets", run, target=str(path))

    def _shared_strings(self, archive: zipfile.ZipFile, names: set) -> List[str]:
        if "xl/sharedStrings.xml" not in names:
            return []
        root = self._parse_xml(archive.read("xl/sharedStrings.xml"), label="sharedStrings")
        shared: List[str] = []
        for item in root:
            if item.tag.split("}")[-1] != "si":
                continue
            parts = []
            for text_node in item.iter():
                if text_node.tag.split("}")[-1] == "t" and text_node.text:
                    parts.append(text_node.text)
            shared.append("".join(parts))
        return shared

    def _sheet_table(self, archive: zipfile.ZipFile, names: set) -> List[Tuple[str, str]]:
        rels: Dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            root = self._parse_xml(archive.read("xl/_rels/workbook.xml.rels"), label="workbook.rels")
            for rel in root:
                rels[str(rel.attrib.get("Id", ""))] = str(rel.attrib.get("Target", ""))
        sheets: List[Tuple[str, str]] = []
        if "xl/workbook.xml" in names:
            root = self._parse_xml(archive.read("xl/workbook.xml"), label="workbook")
            for sheet in root.iter():
                if sheet.tag.split("}")[-1] != "sheet":
                    continue
                name = str(sheet.attrib.get("name", "Sheet"))
                rel_id = ""
                for key in sheet.attrib:
                    if key.endswith("}id"):
                        rel_id = str(sheet.attrib.get(key, ""))
                target = rels.get(rel_id, "")
                if target == "":
                    target = f"worksheets/sheet{len(sheets) + 1}.xml"
                if target.startswith("/"):
                    target = target[1:]
                if not target.startswith("xl/"):
                    target = "xl/" + target
                sheets.append((name, target))
        if not sheets:
            for name in sorted(names):
                if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                    sheets.append((f"Sheet{len(sheets) + 1}", name))
        return sheets

    def _sheet_grid(self, root: ET.Element, shared: List[str]) -> List[List[str]]:
        grid: List[List[str]] = []
        max_rows = int(self.config.documents_max_rows)
        for row_node in root.iter():
            if row_node.tag.split("}")[-1] != "row":
                continue
            cells: Dict[int, str] = {}
            for cell in row_node:
                if cell.tag.split("}")[-1] != "c":
                    continue
                ref = str(cell.attrib.get("r", ""))
                column_index = _col_index(ref)
                if column_index < 0:
                    continue
                cell_type = str(cell.attrib.get("t", ""))
                value = ""
                if cell_type == "inlineStr":
                    parts = []
                    for text_node in cell.iter():
                        if text_node.tag.split("}")[-1] == "t" and text_node.text:
                            parts.append(text_node.text)
                    value = "".join(parts)
                else:
                    raw_value = None
                    for child in cell:
                        if child.tag.split("}")[-1] == "v":
                            raw_value = child.text
                    if raw_value is None:
                        value = ""
                    elif cell_type == "s":
                        index = int(raw_value)
                        value = shared[index] if 0 <= index < len(shared) else ""
                    elif cell_type == "b":
                        value = "是" if str(raw_value) == "1" else "否"
                    else:
                        value = str(raw_value)
                cells[column_index] = value
            if not cells:
                continue
            width = max(cells.keys()) + 1
            grid.append([str(cells.get(index, "")) for index in range(width)])
            if len(grid) >= max_rows:
                break
        return grid

    # -- csv / html ------------------------------------------------------
    def csv_rows(
        self,
        text: Any,
        *,
        delimiter: Optional[str] = None,
        max_rows: Optional[int] = None,
    ) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            source = str(text or "")
            if len(source.encode("utf-8", errors="ignore")) > self.config.documents_max_bytes:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, "CSV 超过文档上限")
                )
            chosen = str(delimiter or "")
            if not chosen:
                try:
                    dialect = csv.Sniffer().sniff(source[:4096], delimiters=",;\t|")
                    chosen = dialect.delimiter
                except Exception:
                    chosen = ","
            reader = csv.reader(io.StringIO(source), delimiter=chosen)
            limit = int(max_rows or self.config.documents_max_rows)
            grid: List[List[str]] = []
            for row in reader:
                grid.append([str(cell or "").strip() for cell in row])
                if len(grid) >= limit:
                    break
            if not grid:
                return {"columns": ["列1"], "rows": []}, {"rows": 0}
            columns = _normalize_columns(grid[0][:40])
            rows = []
            for raw_row in grid[1:]:
                padded = raw_row[: len(columns)]
                while len(padded) < len(columns):
                    padded.append("")
                rows.append(padded)
            return {"columns": columns, "rows": rows}, {"rows": len(rows)}

        return self.call("csv_rows", run)

    def html_to_text(self, text: Any) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            raw = str(text or "")
            if len(raw) > self.config.documents_max_bytes:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_LIMIT_EXCEEDED, "HTML 超过文档上限")
                )
            value = re.sub(r"(?is)<head.*?</head>", "", raw)
            value = re.sub(r"(?is)<(script|style).*?</\1>", "", value)
            value = re.sub(r"(?is)<!--.*?-->", "", value)
            value = re.sub(r"(?i)<br\s*/?>", "\n", value)
            value = re.sub(r"(?i)</(p|div|section|article|h[1-6]|li|tr)>", "\n", value)
            value = re.sub(r"(?i)<h1[^>]*>", "\n# ", value)
            value = re.sub(r"(?i)<h2[^>]*>", "\n## ", value)
            value = re.sub(r"(?i)<h3[^>]*>", "\n### ", value)
            value = re.sub(r"(?i)<li[^>]*>", "\n- ", value)
            value = re.sub(r"(?s)<[^>]+>", "", value)
            value = html_module.unescape(value)
            value = re.sub(r"[ \t]+", " ", value)
            value = re.sub(r"\n\s*\n\s*\n+", "\n\n", value).strip()
            return value, {"chars": len(value)}

        return self.call("html_to_text", run)

    # -- optional adapters ----------------------------------------------
    def docx_to_markdown(self, path: Any) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            function = self._adapter(self.config.docx_adapter)
            files = self._files()
            if files is not None:
                files.resolve_path(path)
            text = function(str(path))
            return str(text or ""), {}

        return self.call("docx_to_markdown", run, target=str(path))

    def pdf_to_text(self, path: Any) -> CapabilityResult:
        def run(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            function = self._adapter(self.config.pdf_adapter)
            files = self._files()
            if files is not None:
                files.resolve_path(path)
            text = function(str(path))
            return str(text or ""), {}

        return self.call("pdf_to_text", run, target=str(path))
