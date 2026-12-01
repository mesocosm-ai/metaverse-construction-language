"""Cron guidance shared by schedule tools and the runtime matcher.

The matcher understands five fields: minute, hour, day-of-month, month,
day-of-week. Each field is '*', '*/step', or a comma-separated integer list.
Ranges such as '1-5' are rejected so the caller can expand them.
Fields are matched in UTC.
"""

from __future__ import annotations

from typing import Any, Optional

CRON_SYNTAX_HELP = (
    "cron_expression has 5 UTC fields: minute hour day-of-month month day-of-week. "
    "Each field is '*', '*/step', or comma-separated integers such as '1,2,3,4,5'. "
    "Ranges such as '1-5' are invalid. "
    "Day-of-week uses 0=Sunday, 1=Monday, 2=Tuesday, 3=Wednesday, 4=Thursday, 5=Friday, 6=Saturday. "
    "The timezone field does not shift these numbers. "
    "15:35 Asia/Shanghai is 07:35 UTC, so weekday market close is "
    "\"35 7 * * 1,2,3,4,5\"."
)

_FIELD_LIMITS = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("day-of-month", 1, 31),
    ("month", 1, 12),
    ("day-of-week", 0, 6),
)


def cron_expression_error(expression: str) -> Optional[str]:
    raw = (expression or "").strip()
    if not raw:
        return "trigger.cron_expression is empty. " + CRON_SYNTAX_HELP
    fields = raw.split()
    if len(fields) != 5:
        return (
            f"trigger.cron_expression {raw!r} has {len(fields)} fields, expected 5. "
            + CRON_SYNTAX_HELP
        )
    for field, (name, low, high) in zip(fields, _FIELD_LIMITS):
        field_error = _field_error(name, field, low, high)
        if field_error:
            return f"{field_error} {CRON_SYNTAX_HELP}"
    return None


def normalize_schedule_task_definition(task_definition: dict[str, Any], space_id: str) -> dict[str, Any]:
    """Copy a tool payload into the stored schedule shape.

    space_id always comes from the current Space. Agents may also send the
    shorter names name, trigger.type, interval_minutes, and action.method.
    """
    payload = dict(task_definition)
    payload.pop("space_id", None)
    payload["space_id"] = space_id
    if not str(payload.get("task_name") or "").strip() and payload.get("name"):
        payload["task_name"] = payload["name"]
    payload.pop("name", None)

    action = payload.get("action")
    if isinstance(action, dict):
        if not str(payload.get("method_name") or "").strip() and action.get("method"):
            payload["method_name"] = action["method"]
        if "args_template" not in payload and isinstance(action.get("args"), dict):
            payload["args_template"] = action["args"]
        payload.pop("action", None)
    if "args_template" not in payload and isinstance(payload.get("args"), dict):
        payload["args_template"] = payload["args"]
    payload.pop("args", None)
    payload.pop("enabled", None)

    trigger = payload.get("trigger")
    if isinstance(trigger, dict):
        trigger = dict(trigger)
        if not str(trigger.get("trigger_type") or "").strip() and trigger.get("type"):
            trigger["trigger_type"] = trigger["type"]
        trigger.pop("type", None)
        if not str(trigger.get("cron_expression") or "").strip():
            if trigger.get("cron") not in (None, ""):
                trigger["cron_expression"] = trigger["cron"]
            elif trigger.get("expression") not in (None, ""):
                trigger["cron_expression"] = trigger["expression"]
        trigger.pop("cron", None)
        trigger.pop("expression", None)
        if trigger.get("interval_seconds") in (None, "") and trigger.get("interval_minutes") not in (None, ""):
            minutes = trigger.get("interval_minutes")
            try:
                seconds = int(minutes) * 60
            except (TypeError, ValueError):
                seconds = 0
            if seconds > 0:
                trigger["interval_seconds"] = seconds
                trigger.pop("interval_minutes", None)
        payload["trigger"] = trigger
    return payload


def schedule_task_definition_error(task_definition: Any) -> Optional[str]:
    """Return an agent-facing correction, or None when the payload can be stored."""
    if not isinstance(task_definition, dict):
        return "task_definition must be an object."
    problems: list[str] = []
    if "args" in task_definition and "args_template" not in task_definition:
        problems.append(
            "Unknown field args. Put method arguments in args_template. "
            "Example: \"args_template\": {}."
        )
    if "trigger" not in task_definition:
        problems.append(
            "task_definition.trigger is required. "
            "A cron trigger looks like "
            "{\"trigger_type\":\"cron\",\"cron_expression\":\"35 7 * * 1,2,3,4,5\"}."
        )
        return " ".join(problems)
    trigger = task_definition.get("trigger")
    if not isinstance(trigger, dict):
        problems.append("trigger must be an object with trigger_type and its matching field.")
        return " ".join(problems)

    trigger_type = str(trigger.get("trigger_type") or "").strip()
    cron_value = trigger.get("cron")
    expression_alias = trigger.get("expression")
    if cron_value not in (None, "") and not str(trigger.get("cron_expression") or "").strip():
        problems.append(
            f"Unknown field trigger.cron={cron_value!r}. "
            "Rename it to trigger.cron_expression. "
            + CRON_SYNTAX_HELP
        )
    elif expression_alias not in (None, "") and not str(trigger.get("cron_expression") or "").strip():
        problems.append(
            f"Unknown field trigger.expression={expression_alias!r}. "
            "Rename it to trigger.cron_expression. "
            + CRON_SYNTAX_HELP
        )
    elif trigger_type == "cron":
        expression = trigger.get("cron_expression")
        if not isinstance(expression, str) or not expression.strip():
            problems.append(
                "trigger_type is cron, so trigger.cron_expression is required. " + CRON_SYNTAX_HELP
            )
        else:
            expression_error = cron_expression_error(expression)
            if expression_error:
                problems.append(expression_error)
    elif trigger_type == "interval" and trigger.get("interval_seconds") in (None, ""):
        if trigger.get("interval_minutes") not in (None, ""):
            problems.append(
                "interval_minutes must be a positive number. "
                "5 minutes is stored as interval_seconds 300."
            )
        else:
            problems.append(
                "trigger_type is interval, so set interval_seconds or interval_minutes. "
                "5 minutes is interval_minutes 5, which is stored as interval_seconds 300."
            )
    elif trigger_type == "once" and not str(trigger.get("run_at") or trigger.get("at") or "").strip():
        problems.append(
            "trigger_type is once, so trigger.run_at is required. Use an ISO 8601 timestamp."
        )
    if not problems:
        return None
    return " ".join(problems)


def _field_error(name: str, field: str, low: int, high: int) -> Optional[str]:
    if field == "*":
        return None
    if field.startswith("*/"):
        step_text = field[2:]
        if step_text.isdigit() and int(step_text) > 0:
            return None
        return f"Field {name} has invalid step {field!r}."
    if any("-" in part for part in field.split(",")):
        suggestion = _expand_ranges(field, low, high)
        rewrite = f" Write {suggestion!r} instead." if suggestion else ""
        return f"Field {name} uses a range in {field!r}.{rewrite}"
    parts = [part for part in field.split(",") if part]
    if parts and all(part.isdigit() and low <= int(part) <= high for part in parts):
        return None
    return f"Field {name} value {field!r} must be integers from {low} to {high}, separated by commas."


def _expand_ranges(field: str, low: int, high: int) -> Optional[str]:
    expanded: list[str] = []
    for part in field.split(","):
        if not part:
            return None
        if "-" not in part:
            if not part.isdigit() or not low <= int(part) <= high:
                return None
            expanded.append(part)
            continue
        start_text, end_text = part.split("-", 1)
        if not start_text.isdigit() or not end_text.isdigit():
            return None
        start, end = int(start_text), int(end_text)
        if not low <= start <= end <= high:
            return None
        expanded.extend(str(value) for value in range(start, end + 1))
    return ",".join(expanded)
