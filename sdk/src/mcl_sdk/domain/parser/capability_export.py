"""Renderer capability matrix for the DOM / Canvas / Native adapters (T3).

The component registry stays the single source of truth for *component*
capabilities.  This module adds the renderer-neutral primitives (boxes, text,
lists, conditions, modal overlays, scrolling) and the adapter support policy
that turns a declaration such as ``canvas: "planned"`` into a concrete
strategy (``hybrid-dom``) the renderer can execute.

Two artifacts are generated and checked in:

* ``contracts/renderer-capability.json`` — consumed by native hosts, docs and
  the Go/No-Go report;
* ``browser/src/render/adapter/capabilityMatrix.generated.ts`` — consumed by
  the browser adapters.

Run ``python scripts/generate-renderer-capability.py`` after changing the
registry or the policy below.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from .component_export import contract_table

CAPABILITY_VERSION = 1
CAPABILITY_SOURCE = "sdk/src/mcl_sdk/domain/parser/registry.py"

#: Structural primitives are not components; the compiler emits them as
#: containers/text nodes.  They are part of the adapter contract, not the
#: component library, so they are declared here.
STRUCTURAL_PRIMITIVES: Dict[str, Dict[str, Any]] = {
    "container": {
        "display_name": "Container / Box",
        "dom": "full",
        "canvas": "full",
        "native": "full",
        "notes": "block / flex-row / flex-column / grid-subset box, padding and border",
    },
    "text": {
        "display_name": "Text",
        "dom": "full",
        "canvas": "full",
        "native": "full",
        "notes": "measure, wrap, CJK line breaking, ellipsis and line clamp",
    },
    "list": {
        "display_name": "List (each)",
        "dom": "full",
        "canvas": "full",
        "native": "full",
        "notes": "stable instance keys; layout only, no DOM requirement",
    },
    "conditional": {
        "display_name": "Conditional (when)",
        "dom": "full",
        "canvas": "full",
        "native": "full",
        "notes": "subtree inclusion is resolved before the adapter sees it",
    },
    "modal": {
        "display_name": "Modal overlay",
        "dom": "full",
        "canvas": "full",
        "native": "full",
        "notes": "position:fixed overlay + centered dialog box + z-order",
    },
    "scroll": {
        "display_name": "Scroll viewport",
        "dom": "full",
        "canvas": "full",
        "native": "full",
        "notes": "clipped painting, wheel offset and hit testing in scrolled content",
    },
}

#: Components the T3 Canvas adapter paints itself.  ``input`` is painted as a
#: box plus a host input overlay (IME/caret/clipboard stay host responsibilities).
CANVAS_NATIVE = frozenset({"button", "input"})
NATIVE_NATIVE = frozenset({"button", "input"})

LEVELS = ("full", "partial", "fallback", "planned", "none")


def _strategy(level: str, implemented: bool, planned_fallback: str) -> str:
    if level in ("full", "partial") and implemented:
        return "native" if level == "full" else "native-partial"
    if level in ("full", "partial"):
        # The descriptor says the renderer can do it, but this adapter cannot
        # yet: fall back instead of silently drawing an empty box.
        return planned_fallback
    if level == "planned":
        return planned_fallback
    return "none"


def _row(
    name: str,
    kind: str,
    display_name: str,
    support: Dict[str, str],
    fallback_strategy: str = "",
    notes: str = "",
) -> Dict[str, Any]:
    dom = str(support.get("dom") or "planned")
    canvas = str(support.get("canvas") or "planned")
    native = str(support.get("native") or "planned")
    if dom not in LEVELS:
        dom = "planned"
    if canvas not in LEVELS:
        canvas = "planned"
    if native not in LEVELS:
        native = "planned"
    canvas_strategy = _strategy(canvas, name in CANVAS_NATIVE, "hybrid-dom")
    native_strategy = _strategy(native, name in NATIVE_NATIVE, "placeholder")
    return {
        "name": name,
        "kind": kind,
        "display_name": display_name,
        "dom": dom,
        "canvas": canvas,
        "native": native,
        "canvas_strategy": canvas_strategy,
        "native_strategy": native_strategy,
        "canvas_fallback": "hybrid-dom" if canvas_strategy != "native" else "",
        "native_fallback": "placeholder" if native_strategy != "native" else "",
        "fallback_strategy": fallback_strategy,
        "notes": notes,
    }


def capability_table() -> Dict[str, Any]:
    table = contract_table()
    components: Dict[str, Any] = {}
    for name, descriptor in sorted((table.get("components") or {}).items()):
        components[name] = _row(
            name,
            "component",
            str(descriptor.get("display_name") or name),
            dict(descriptor.get("renderer_support") or {}),
            str(descriptor.get("fallback_strategy") or ""),
            "",
        )
    primitives: List[Dict[str, Any]] = []
    for name, spec in STRUCTURAL_PRIMITIVES.items():
        row = _row(
            name,
            "structural",
            str(spec.get("display_name") or name),
            spec,
            "",
            str(spec.get("notes") or ""),
        )
        # Structural primitives are paint-level contracts for every adapter
        # that implements them; the narrow prototype implements all of them.
        row["canvas_strategy"] = "native"
        row["native_strategy"] = "native"
        row["canvas_fallback"] = ""
        row["native_fallback"] = ""
        row["fallback_strategy"] = ""
        row["notes"] = str(spec.get("notes") or "")
        primitives.append(row)
    return {
        "version": CAPABILITY_VERSION,
        "source": CAPABILITY_SOURCE,
        "renderers": {
            "dom": {"kind": "dom", "default": "full", "fallback": "none"},
            "canvas": {"kind": "canvas", "default": "full", "fallback": "hybrid-dom"},
            "native": {"kind": "native", "default": "full", "fallback": "placeholder"},
        },
        "primitives": primitives,
        "components": components,
    }


def render_capability_json() -> str:
    return json.dumps(capability_table(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


TS_HEADER = """/* eslint-disable */
// GENERATED FILE - DO NOT EDIT.
// Source: sdk/src/mcl_sdk/domain/parser/registry.py
// Regenerate: python scripts/generate-renderer-capability.py
"""

TS_TYPES = """
export type RendererCapabilityLevel = "full" | "partial" | "fallback" | "planned" | "none";
export type RendererStrategy = "native" | "native-partial" | "hybrid-dom" | "placeholder";

export interface RendererCapabilityRow {
  name: string;
  kind: "structural" | "component";
  display_name: string;
  dom: RendererCapabilityLevel;
  canvas: RendererCapabilityLevel;
  native: RendererCapabilityLevel;
  canvas_strategy: RendererStrategy;
  native_strategy: RendererStrategy;
  canvas_fallback: string;
  native_fallback: string;
  fallback_strategy: string;
  notes: string;
}
"""

TS_HELPERS = """
export function getRendererCapability(name?: string | null): RendererCapabilityRow | null {
  if (!name) return null;
  return RENDERER_CAPABILITY_MATRIX[String(name)] ?? null;
}

export function resolveCanvasStrategy(name?: string | null): RendererStrategy {
  const row = getRendererCapability(name);
  // Unknown names are structural nodes emitted by the compiler (page blocks,
  // wrappers); they are laid out and painted as boxes.
  return row ? row.canvas_strategy : "native";
}

export function resolveNativeStrategy(name?: string | null): RendererStrategy {
  const row = getRendererCapability(name);
  return row ? row.native_strategy : "native";
}
"""


def render_capability_ts() -> str:
    table = capability_table()
    version = int(table.get("version") or 1)
    primitives = json.dumps(table.get("primitives") or [], ensure_ascii=False, indent=2, sort_keys=True)
    components = json.dumps(table.get("components") or {}, ensure_ascii=False, indent=2, sort_keys=True)
    return (
        TS_HEADER
        + TS_TYPES
        + f"\nexport const RENDERER_CAPABILITY_VERSION = {version};\n"
        + f"\nexport const RENDERER_PRIMITIVES: RendererCapabilityRow[] = {primitives} as RendererCapabilityRow[];\n"
        + f"\nexport const RENDERER_COMPONENTS: Record<string, RendererCapabilityRow> = {components} as Record<string, RendererCapabilityRow>;\n"
        + "\nexport const RENDERER_CAPABILITY_MATRIX: Record<string, RendererCapabilityRow> = {\n"
        + "  ...Object.fromEntries(RENDERER_PRIMITIVES.map((row) => [row.name, row])),\n"
        + "  ...RENDERER_COMPONENTS,\n"
        + "};\n"
        + TS_HELPERS
    )


__all__ = [
    "CANVAS_NATIVE",
    "CAPABILITY_VERSION",
    "NATIVE_NATIVE",
    "STRUCTURAL_PRIMITIVES",
    "capability_table",
    "render_capability_json",
    "render_capability_ts",
]
