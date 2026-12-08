"""Event binding normalization shared by the compiler and the reference host.

MCL accepts two spellings for a component event:

* a bare handler expression: ``"onClick": "open_detail($t.id)"``
* an object with explicit dispatch intent:
  ``"onClick": {"handler": "open_detail($t.id)", "bubble": true}``

Runtime V2 dispatches the click to the nearest bound element only; ``bubble``
opts the element back into the legacy "every ancestor also runs" behaviour.
Normalizing in one place keeps the compiler, the action resolver and the
browser renderer from disagreeing about the shape.
"""

from __future__ import annotations

from typing import Any, Tuple


def normalize_event_binding(raw: Any) -> Tuple[str, bool]:
    """Return ``(handler_expression, bubble)`` for one event value."""

    if isinstance(raw, dict):
        handler = raw.get("handler")
        if handler is None:
            handler = raw.get("action")
        return str(handler or "").strip(), bool(raw.get("bubble"))
    return str(raw or "").strip(), False


def event_binding_bubble_opt_in(events: Any, event_name: str) -> bool:
    """Whether one event on an element explicitly opts into bubbling."""

    if not isinstance(events, dict):
        return False
    for key, value in events.items():
        if str(key).lower() == str(event_name).lower():
            return normalize_event_binding(value)[1]
    return False
