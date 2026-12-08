"""Structured component layout properties.

MCL components describe layout through a small, closed ``layout`` block instead
of free CSS:

```mcl
[card]
    {
        "class": "task-card",
        "layout": {"direction": "row", "gap": 8, "align": "center"}
    }
```

The compiler turns that block into inline styles on the component, so a page
can keep its visual structure in the component declaration and leave free CSS
to the compatibility path.  Unknown keys are reported by the caller instead of
being silently injected into the DOM.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Tuple

#: Layout key -> (CSS property, value translation).
LAYOUT_KEYS: Dict[str, Tuple[str, Dict[str, str]]] = {
    "direction": ("flex-direction", {"row": "row", "column": "column", "horizontal": "row", "vertical": "column"}),
    "gap": ("gap", {}),
    "align": ("align-items", {"start": "flex-start", "center": "center", "end": "flex-end", "stretch": "stretch", "baseline": "baseline"}),
    "justify": ("justify-content", {"start": "flex-start", "center": "center", "end": "flex-end", "between": "space-between", "around": "space-around", "evenly": "space-evenly"}),
    "wrap": ("flex-wrap", {"": "wrap", "wrap": "wrap", "nowrap": "nowrap"}),
    "padding": ("padding", {}),
    "margin": ("margin", {}),
    "width": ("width", {}),
    "height": ("height", {}),
    "min_width": ("min-width", {}),
    "min_height": ("min-height", {}),
}

DISPLAY_KEYS = {"direction", "gap", "align", "justify", "wrap"}


def _css_length(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return f"{value}px"
    return str(value)


def layout_to_styles(layout: Any) -> Tuple[Dict[str, str], List[str]]:
    """Convert one ``layout`` block into inline CSS.

    Returns ``(styles, unknown_keys)``; the caller turns unknown keys into a
    diagnostic.  Empty/invalid blocks return an empty style map.
    """

    styles: Dict[str, str] = {}
    unknown: List[str] = []
    if not isinstance(layout, Mapping):
        return styles, ["layout"]
    for raw_key, value in layout.items():
        key = str(raw_key).strip().lower()
        entry = LAYOUT_KEYS.get(key)
        if entry is None:
            unknown.append(str(raw_key))
            continue
        property_name, translations = entry
        if key == "width" and str(value) == "full":
            styles[property_name] = "100%"
            continue
        if key == "height" and str(value) == "full":
            styles[property_name] = "100%"
            continue
        if translations:
            translated = translations.get(str(value).strip().lower())
            if translated is None:
                unknown.append(f"{raw_key}={value!r}")
                continue
            styles[property_name] = translated
        else:
            styles[property_name] = _css_length(value)
    if DISPLAY_KEYS & {str(key).strip().lower() for key in layout} and "display" not in styles:
        styles["display"] = "flex"
    return styles, unknown
