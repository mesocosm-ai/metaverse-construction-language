"""Structured analysis of one page's ``<style>`` block.

The selectors are compiled with the very same function the page compiler uses
(:func:`mcl_sdk.application.compiler.mcl_compiler.compile_selector`), so a
selector accepted here is accepted at compile time and a rejected one maps onto
``MCL-STYLE-001``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from mcl_sdk.application.compiler.mcl_compiler import THEME_VARIABLES, compile_selector
from mcl_sdk.domain.parser.lexer import SourceCursor, Lexer

from .source_document import SourceDocument

INSPECT_NAMESPACE = "mcl-page-inspect"

_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_QUOTED_RE = re.compile(r"'[^']*'|\"[^\"]*\"")
_VAR_REF_RE = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)")
_PSEUDO_RE = re.compile(r"::?(?:[a-zA-Z-]+)(?:\([^)]*\))?")


@dataclass
class StyleRule:
    selector: str
    line: int
    props: Dict[str, str] = field(default_factory=dict)
    compiled_selector: str = ""
    priority: str = ""
    kind: str = ""
    value: str = ""
    defined_tokens: List[Tuple[str, int]] = field(default_factory=list)
    refs: List[Tuple[str, int]] = field(default_factory=list)

    def to_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "selector": self.selector,
            "line": self.line,
            "props": len(self.props),
            "compiledSelector": self.compiled_selector,
            "priority": self.priority,
        }
        if self.kind:
            payload["kind"] = self.kind
        return payload


def _strip_comments(value: str) -> str:
    return _COMMENT_RE.sub(" ", value)


def _strip_quoted(value: str) -> str:
    return _QUOTED_RE.sub(" ", value)


def collect_style_rules(document: SourceDocument) -> Tuple[List[StyleRule], List[Dict[str, Any]]]:
    """Tokenize one ``<style>`` block into rules and rejected selectors."""

    span = document.section("style")
    rules: List[StyleRule] = []
    rejected: List[Dict[str, Any]] = []
    if span is None or span.line_count <= 0:
        return rules, rejected

    tokens = Lexer(SourceCursor(document.text), language_type="MCL").tokenize()
    current: Optional[StyleRule] = None
    for token in tokens:
        line = token.source_range.start_line
        if not (span.open_line < line < span.close_line):
            continue
        if token.token_type == "style_selector":
            selector = token.value.strip()
            compiled = compile_selector(selector, INSPECT_NAMESPACE)
            if compiled is None:
                rejected.append(
                    {
                        "selector": selector,
                        "line": line,
                        "reason": "UNRECOGNIZED_SELECTOR",
                    }
                )
                current = None
                continue
            current = StyleRule(
                selector=selector,
                line=line,
                compiled_selector=getattr(compiled, "compiled", ""),
                priority=getattr(compiled, "priority", ""),
                kind=str(getattr(compiled, "kind", "name")),
                value=getattr(compiled, "value", ""),
            )
            rules.append(current)
            continue
        if token.token_type != "style_prop" or current is None:
            continue
        raw = token.value
        if ":" not in raw:
            continue
        key, value = raw.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        current.props[key] = value
        if key.startswith("--"):
            current.defined_tokens.append((key, line))
        for token_name in _VAR_REF_RE.findall(_strip_quoted(_strip_comments(value))):
            current.refs.append((token_name, line))
    return rules, rejected


def _identity(value: str) -> str:
    text = str(value or "").strip()
    matched = _PSEUDO_RE.search(text)
    if matched:
        return text[: matched.start()].strip()
    return text


def class_names(value: str) -> List[str]:
    return [part for part in _identity(value).split(".") if part]


def analyze_style(
    document: SourceDocument,
    rules: Optional[Sequence[StyleRule]] = None,
    rejected: Optional[Sequence[Dict[str, Any]]] = None,
    page_namespace: str = "",
) -> Dict[str, Any]:
    """Rule/token/duplicate analysis of one page's ``<style>`` block."""

    if rules is None or rejected is None:
        rules, rejected = collect_style_rules(document)

    theme: List[str] = sorted(str(name) for name in THEME_VARIABLES)
    defined: Dict[str, int] = {}
    used: Dict[str, List[str]] = {}
    undefined_refs: List[str] = []
    undefined_details: List[Dict[str, Any]] = []
    unused_tokens: List[str] = []
    unused_details: List[Dict[str, Any]] = []
    duplicates: Dict[str, List[int]] = {}

    for rule in rules:
        for name, line in rule.defined_tokens:
            defined.setdefault(name, line)
        for name, line in rule.refs:
            bucket = used.setdefault(name, [])
            if rule.selector not in bucket:
                bucket.append(rule.selector)
            if name not in defined and name not in THEME_VARIABLES:
                if name not in undefined_refs:
                    undefined_refs.append(name)
                undefined_details.append(
                    {"token": name, "line": line, "selector": rule.selector}
                )
        key = rule.compiled_selector or rule.selector
        duplicates.setdefault(key, []).append(rule.line)

    for name, line in defined.items():
        if name not in used:
            unused_tokens.append(name)
            unused_details.append({"token": name, "line": line})

    duplicate_selectors = [
        {"selector": key, "lines": sorted(lines)}
        for key, lines in duplicates.items()
        if len(set(lines)) > 1
    ]

    return {
        "ruleCount": len(rules),
        "rules": [rule.to_payload() for rule in rules],
        "rejectedSelectors": [
            {"selector": item.get("selector", ""), "line": item.get("line", 0), "reason": item.get("reason", "")}
            for item in rejected
        ],
        "tokens": {
            "theme": theme,
            "defined": dict(defined),
            "used": {name: selectors for name, selectors in used.items()},
            "usedBy": {name: selectors for name, selectors in used.items()},
            "undefinedRefs": sorted(undefined_refs),
            "undefinedRefDetails": undefined_details,
            "unusedTokens": sorted(unused_tokens),
            "unusedTokenDetails": unused_details,
        },
        "duplicateSelectors": duplicate_selectors,
        "pageNamespace": page_namespace,
    }
