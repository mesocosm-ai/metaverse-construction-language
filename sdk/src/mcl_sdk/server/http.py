"""Minimal HTTP host for the MCL Space reference deployment."""

from __future__ import annotations

import json
import os
import socketserver
import time
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, unquote, urlparse

from .runtime import ReferenceRuntime, _dump
from .spaces import ReferenceSpace, ReferenceSpaces
from ..infrastructure.capabilities import CapabilityRuntime
from ..domain.contract.events import normalize_event_binding
from ..domain.contract.pages import PageRouteError, normalize_route
from ..domain.contract.skill import agent_session_result, agent_session_state_result
from ..host.filesystem import FileSpaceError

MAX_BODY_BYTES = 2 * 1024 * 1024


class _LoopbackHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer without the blocking reverse-DNS lookup.

    ``HTTPServer.server_bind`` calls ``socket.getfqdn(host)`` to fill
    ``server_name``. On a machine with no working resolver (CI runners, offline
    installs) that lookup can stall startup for tens of seconds before the
    socket is even bound. The host is loopback-only, so the bound address is a
    perfectly good server name.
    """

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


def _space_summary(space) -> Dict[str, Any]:
    return {"id": space.id, "path": space.path, "name": space.name, "description": space.description}


def _spaces_payload(host) -> list:
    return [_space_summary(space) for space in host.spaces.list()]


def _find_ir_node_by_id(node: Any, element_id: str) -> Optional[Dict[str, Any]]:
    if not isinstance(node, dict):
        return None
    attributes = node.get("attributes") or {}
    if str(attributes.get("id") or "") == element_id:
        return node
    for child in node.get("children") or []:
        found = _find_ir_node_by_id(child, element_id)
        if found is not None:
            return found
    return None


def _event_key(event: str) -> str:
    normalized = str(event or "click").strip()
    if normalized.lower() in {"click", "onclick"}:
        return "onClick"
    return "on" + normalized[:1].upper() + normalized[1:]


def _resolve_action_handler(
    artifact: Dict[str, Any],
    element_id: str,
    event: str,
    fallback: str,
    has_args: bool,
) -> tuple[str, Optional[Dict[str, Any]]]:
    """Resolve the method bound to a page element event, without executing it."""
    if not element_id:
        if fallback:
            return fallback, None
        return "", {
            "code": "ACTION_ELEMENT_REQUIRED",
            "message": "Pass elementId for TRIGGER_ACTION, or pass methodOrEvent as the handler name.",
        }
    node = _find_ir_node_by_id(artifact.get("ir") or {}, element_id)
    if node is None:
        return "", {
            "code": "ACTION_ELEMENT_NOT_FOUND",
            "message": f"No element with id {element_id!r} exists on this route.",
        }
    events = node.get("events") or {}
    raw_handler = events.get(_event_key(event)) or events.get(event) or events.get("onClick")
    handler_text, _bubble = normalize_event_binding(raw_handler)
    if not handler_text:
        return "", {
            "code": "ACTION_HANDLER_NOT_FOUND",
            "message": f"Element {element_id!r} has no {event!r} handler.",
        }
    if "(" in handler_text:
        method_name = handler_text.split("(", 1)[0].strip()
        if not has_args:
            return "", {
                "code": "ACTION_ARGS_REQUIRED",
                "message": f"Handler {handler_text!r} needs arguments; pass args explicitly.",
            }
        return method_name, None
    return handler_text, None


SUPPORTED_CONTRACT_VERSIONS = ("2.0.0", "2.1.0")


def _contract_version_error(body: Dict[str, Any]) -> Optional[str]:
    requested = str(body.get("contractVersion") or body.get("contract_version") or "").strip()
    if requested and requested not in SUPPORTED_CONTRACT_VERSIONS:
        return f"Unsupported contractVersion {requested!r}; supported: {', '.join(SUPPORTED_CONTRACT_VERSIONS)}"
    return None


def _envelope(
    *,
    ok: bool,
    snapshot_id: str = "",
    diagnostics: Optional[list] = None,
    return_data: Any = None,
    tasks: Optional[list] = None,
    error: str = "",
    content: str = "",
) -> Dict[str, Any]:
    return {
        "ok": ok,
        "snapshotId": snapshot_id,
        "diagnostics": list(diagnostics or []),
        "returnData": return_data,
        "tasks": list(tasks or []),
        "error": error,
        "content": content,
    }


def _agent_session_state_error(session_id: str, code: str, message: str) -> Dict[str, Any]:
    """Fixed failure shape for the polling half of ``trigger_agent_session``."""
    return agent_session_state_result(
        success=False,
        session_id=session_id,
        error_code=code,
        error_message=message,
    )


def _persist_space_response(host, space, response: Dict[str, Any]) -> None:
    """Persist only a dirty invoke, merging its patch into the document.

    The response no longer carries the whole document, and read-only methods
    never touch ``data.json``.
    """
    if not (response.get("isSuccess") and response.get("isPersisted")):
        return
    changed_roots = response.get("dataPatch") or response.get("spaceDataPatch") or {}
    removed_roots = response.get("dataRemovedRoots") or response.get("removedRoots") or ()
    if not changed_roots and not removed_roots:
        # ``db`` record changes live in the in-memory store; they do not belong
        # in the JSON document and must not trigger a full-document write.
        return
    data = dict(space.data)
    data.update(response.get("dataPatch") or response.get("spaceDataPatch") or {})
    for key in response.get("dataRemovedRoots") or response.get("removedRoots") or ():
        data.pop(str(key), None)
    host.spaces.write_data(space, data, int(response.get("dataVersion") or 1))


class ReferenceHost:
    def __init__(self, spaces_root: str, token: str = "", capabilities: Any = None) -> None:
        self.spaces = ReferenceSpaces(spaces_root)
        capability_runtime = capabilities if capabilities is not None else CapabilityRuntime.from_env(
            {**dict(os.environ), "MCL_CAP_BASE_DIR": str(self.spaces.root)},
            spaces_root=str(self.spaces.root),
        )
        self.runtime = ReferenceRuntime(capabilities=capability_runtime)
        # The reference host has no in-process agent runtime. Forward
        # trigger_agent_session to a loopback agent gateway; without one, keep
        # the explicit unavailable error.
        self.runtime.executor.agent_session_executor = self._agent_session_executor
        self.runtime.executor.agent_session_state_executor = self.agent_session_state
        self.token = token.strip()
        self.schedules: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def _agent_session_executor(self, request: Any, context: Dict[str, Any]) -> Dict[str, Any]:
        state_dir = os.path.expanduser(os.environ.get("MCL_AGENT_GATEWAY_DIR", "~/.mcl/state"))
        gateway_path = os.path.join(state_dir, "agent-gateway.json")
        try:
            with open(gateway_path, "r", encoding="utf-8") as handle:
                gateway = json.load(handle)
        except (OSError, ValueError):
            return agent_session_result(
                success=False,
                mode=getattr(request, "mode", "return_content"),
                error_code="agent_unavailable",
                error_message="Agent session gateway is not configured",
            )
        url = str(gateway.get("url") or "").rstrip("/")
        token = str(gateway.get("token") or "")
        if not url or not token:
            return agent_session_result(
                success=False,
                mode=getattr(request, "mode", "return_content"),
                error_code="agent_unavailable",
                error_message="Agent session gateway is not configured",
            )
        payload: Dict[str, Any] = {
            "user_prompt": getattr(request, "user_prompt", ""),
            "session_id": getattr(request, "session_id", ""),
            "model_id": getattr(request, "model_id", ""),
            "mode": getattr(request, "mode", "return_content"),
            "cwd": "",
            # A gateway can use this to start the session in the workspace
            # of the host session that triggered the MCS call.
            "initiator_session_id": str((context or {}).get("initiator_session_id") or ""),
        }
        space_id = str((context or {}).get("space_id") or "")
        space = self.spaces.get(space_id) if space_id else None
        if space is not None:
            payload["cwd"] = str(space.root)
        body = json.dumps(payload).encode("utf-8")
        http_request = urllib.request.Request(
            url + "/agent-session",
            data=body,
            method="POST",
            headers={"content-type": "application/json", "authorization": "Bearer " + token},
        )
        try:
            # The gateway answers as soon as the turn is queued, so this budget
            # only has to cover the queue round trip. It stays generous because
            # an un-upgraded gateway (one that still waits for the whole turn)
            # must keep working instead of failing at a short deadline; the
            # reply is read back through ``agent_session_state`` either way.
            with urllib.request.urlopen(http_request, timeout=300) as response:
                result = json.loads(response.read().decode("utf-8") or "{}")
        except Exception as exc:  # noqa: BLE001 - surface the gateway failure verbatim
            return agent_session_result(
                success=False,
                mode=payload["mode"],
                error_code="agent_gateway_error",
                error_message=str(exc),
            )
        if not isinstance(result, dict):
            return agent_session_result(
                success=False,
                mode=payload["mode"],
                error_code="agent_gateway_error",
                error_message="Agent gateway returned an invalid payload",
            )
        public = agent_session_result(
            success=bool(result.get("success")),
            mode=str(result.get("mode") or payload["mode"]),
            session_id=str(result.get("session_id") or ""),
            model_id=str(result.get("model_id") or ""),
            is_new_session=bool(result.get("is_new_session")),
            assistant_message=str(result.get("assistant_message") or ""),
            error_code=str(result.get("error_code") or ""),
            error_message=str(result.get("error_message") or ""),
        )
        if bool(result.get("running")):
            # Tells the executor this turn is still in flight so the Space can
            # poll instead of reporting an empty reply.
            public["_agent_session_detached"] = True
        return public

    def agent_session_state(self, session_id: str) -> Dict[str, Any]:
        """Read one live Agent session's state from the local gateway.

        This is the polling half of ``trigger_agent_session``: the gateway
        answers immediately, the Space page calls this until ``status`` leaves
        ``running``, and only then takes ``assistant_message``.
        """
        state_dir = os.path.expanduser(os.environ.get("MCL_AGENT_GATEWAY_DIR", "~/.mcl/state"))
        try:
            with open(os.path.join(state_dir, "agent-gateway.json"), "r", encoding="utf-8") as handle:
                gateway = json.load(handle)
        except (OSError, ValueError):
            return _agent_session_state_error(
                session_id, "agent_unavailable", "Agent session gateway is not configured"
            )
        url = str(gateway.get("url") or "").rstrip("/")
        token = str(gateway.get("token") or "")
        if not url or not token:
            return _agent_session_state_error(
                session_id, "agent_unavailable", "Agent session gateway is not configured"
            )
        query = urllib.parse.urlencode({"session_id": session_id})
        http_request = urllib.request.Request(
            f"{url}/agent-session?{query}",
            method="GET",
            headers={"authorization": "Bearer " + token},
        )
        try:
            with urllib.request.urlopen(http_request, timeout=10) as response:
                payload = json.loads(response.read().decode("utf-8") or "{}")
        except Exception as exc:  # noqa: BLE001 - surface the gateway failure verbatim
            return _agent_session_state_error(session_id, "agent_gateway_error", str(exc))
        if not isinstance(payload, dict):
            return _agent_session_state_error(
                session_id, "agent_gateway_error", "Agent gateway returned an invalid payload"
            )
        return {
            "success": bool(payload.get("success")),
            "session_id": str(payload.get("session_id") or session_id),
            "status": str(payload.get("status") or "unknown"),
            "assistant_message": str(payload.get("assistant_message") or ""),
            "error_code": str(payload.get("error_code") or ""),
            "error_message": str(payload.get("error_message") or ""),
        }

    def schedule_list(self, space_id: str) -> list:
        return list(self.schedules.get(space_id, {}).values())

    def handle_schedule(self, body: Dict[str, Any]) -> Dict[str, Any]:
        space_id = str(body.get("workspaceId") or "")
        if not space_id:
            return _envelope(ok=False, error="SPACE_REQUIRED", content="workspaceId is required.")
        action = str(body.get("action") or "list")
        tasks = self.schedules.setdefault(space_id, {})
        if action == "list":
            return _envelope(ok=True, tasks=self.schedule_list(space_id), content=f"{len(tasks)} schedule task(s).")
        if action == "create":
            task_id = str(body.get("taskId") or f"task-{uuid.uuid4().hex[:10]}")
            task = {
                "task_id": task_id,
                "task_name": str(body.get("taskName") or task_id),
                "space_id": space_id,
                "method_name": str(body.get("methodName") or ""),
                "snapshot_id": str(body.get("snapshotId") or ""),
                "status": "active",
                "cron_expression": str(body.get("cronExpression") or ""),
                "interval_seconds": int(body.get("intervalSeconds") or 0),
                "run_at": str(body.get("runAt") or ""),
                "args": dict(body.get("args") or {}),
            }
            tasks[task_id] = task
            return _envelope(ok=True, tasks=self.schedule_list(space_id), content=f"Created schedule {task_id}.")
        task_id = str(body.get("taskId") or "")
        task = tasks.get(task_id)
        if task is None:
            return _envelope(ok=False, error="SCHEDULE_NOT_FOUND", content=f"Schedule {task_id} not found.")
        if action in {"pause", "resume"}:
            task["status"] = "paused" if action == "pause" else "active"
            return _envelope(ok=True, tasks=self.schedule_list(space_id), content=f"{action}d {task_id}.")
        if action == "delete":
            del tasks[task_id]
            return _envelope(ok=True, tasks=self.schedule_list(space_id), content=f"Deleted {task_id}.")
        return _envelope(ok=False, error="SCHEDULE_ACTION_UNSUPPORTED", content=f"Unsupported action {action}.")

    def handle_compile(self, body: Dict[str, Any]) -> Dict[str, Any]:
        space = self.spaces.get(str(body.get("workspaceId") or ""))
        if space is None:
            return _envelope(ok=False, error="SPACE_NOT_FOUND", content="Space not found.")
        contract_error = _contract_version_error(body)
        if contract_error:
            return _envelope(ok=False, error="CONTRACT_VERSION_UNSUPPORTED", content=contract_error)
        language = str(body.get("language") or "").upper()
        source = str(body.get("source") or "")
        path = str(body.get("path") or "").strip()
        explicit_source = bool(str(body.get("source") or "").strip())
        if not source and path:
            try:
                source = self.spaces.sources.read_source(space.ref, path)
            except Exception as exc:
                return _envelope(ok=False, error="SOURCE_NOT_FOUND", content=str(exc))
        if not source:
            return _envelope(ok=False, error="SOURCE_REQUIRED", content="source or path is required.")
        if language == "MCL" and path and not explicit_source and path.replace("\\", "/").lstrip("/") != "main.mcl":
            # Compiling a sub-page must not replace the Space entry page.
            from ..domain.contract.pages import PageRouteError, route_for_source_path

            try:
                route = route_for_source_path(path)
            except PageRouteError as exc:
                return _envelope(ok=False, error=exc.code, content=exc.message)
            payload = self.runtime.page_artifact(space, route)
            if not payload.get("found"):
                return _envelope(
                    ok=False,
                    error=payload.get("error") or "PAGE_NOT_FOUND",
                    content=payload.get("message") or "Page not found.",
                )
            diagnostics = _dump(payload.get("diagnostics") or [])
            failed = any(str(item.get("severity", "")).lower() == "error" for item in diagnostics if isinstance(item, dict))
            artifact = payload.get("artifact") or {}
            return _envelope(
                ok=not failed,
                snapshot_id="",
                diagnostics=diagnostics,
                error="" if not failed else "PAGE_COMPILE_FAILED",
                content=f"Compiled page {route} (source {str(artifact.get('source_hash', ''))[:8]}).",
            )
        if language == "MCL":
            space = ReferenceSpace(
                ref=space.ref, root=space.root, mcl_source=source, mcs_source=space.mcs_source,
                data=space.data, data_version=space.data_version,
                pages=space.pages, page_index=space.page_index,
                runtime_mode=space.runtime_mode,
            )
        elif language == "MCS":
            space = ReferenceSpace(
                ref=space.ref, root=space.root, mcl_source=space.mcl_source, mcs_source=source,
                data=space.data, data_version=space.data_version,
                pages=space.pages, page_index=space.page_index,
                runtime_mode=space.runtime_mode,
            )
        else:
            return _envelope(ok=False, error="LANGUAGE_UNSUPPORTED", content="language must be MCL or MCS.")
        payload = self.runtime.compile(space)
        diagnostics = payload.get("diagnostics") or []
        return _envelope(
            ok=not payload.get("error"),
            snapshot_id=payload.get("snapshot_id", ""),
            diagnostics=diagnostics,
            error=payload.get("error", ""),
            content=payload.get("error") or f"Compiled to snapshot {payload.get('snapshot_id', '')}.",
        )

    def handle_invoke(self, body: Dict[str, Any]) -> Dict[str, Any]:
        space = self.spaces.get(str(body.get("workspaceId") or ""))
        if space is None:
            return _envelope(ok=False, error="SPACE_NOT_FOUND", content="Space not found.")
        contract_error = _contract_version_error(body)
        if contract_error:
            return _envelope(ok=False, error="CONTRACT_VERSION_UNSUPPORTED", content=contract_error)
        invoke_type = str(body.get("type") or body.get("invokeType") or "CALL_MCS").strip().upper()
        method_name = str(body.get("methodName") or body.get("methodOrEvent") or body.get("method_or_event") or "").strip()
        args = dict(body.get("args") or body.get("inputParameters") or {})
        route = str(body.get("route") or body.get("pagePath") or "/")
        route_query = dict(body.get("pageQuery") or {})
        component_context_map = dict(body.get("componentContextMap") or body.get("component_context_map") or {})
        element_id = str(body.get("elementId") or body.get("element_id") or "")
        event = str(body.get("event") or "click")
        is_action = invoke_type in {"TRIGGER_ACTION", "TRIGGER_INTERACTION"}
        is_page_method = is_action or invoke_type == "CALL_MCL_SCRIPT"
        if invoke_type not in {"CALL_MCS", "CALL_MCL_SCRIPT", "TRIGGER_ACTION", "TRIGGER_INTERACTION"}:
            return _envelope(ok=False, error="INVOKE_TYPE_UNSUPPORTED", content=f"Unsupported invoke type: {invoke_type}")
        if is_action:
            artifact_payload = self.runtime.page_artifact(space, route)
            if not artifact_payload.get("found"):
                return _envelope(
                    ok=False,
                    error=str(artifact_payload.get("error") or "PAGE_NOT_FOUND"),
                    content=str(artifact_payload.get("message") or "Page not found."),
                )
            method_name, action_error = _resolve_action_handler(
                artifact_payload.get("artifact") or {},
                element_id,
                event,
                method_name,
                bool(args),
            )
            if action_error is not None:
                return _envelope(ok=False, error=str(action_error["code"]), content=str(action_error["message"]))
        elif not method_name:
            return _envelope(ok=False, error="METHOD_REQUIRED", content="methodOrEvent is required.")
        response = self.runtime.execute(
            space,
            method_name=method_name,
            args=args,
            snapshot_id=str(body.get("snapshotId") or body.get("currentSnapshotId") or ""),
            component_context_map=component_context_map,
            route=route,
            route_query=route_query,
            namespace="page" if is_page_method else "service",
            initiator_session_id=str(body.get("initiatorSessionId") or body.get("initiator_session_id") or ""),
        )
        _persist_space_response(self, space, response)
        try:
            normalized_route = normalize_route(route)
        except PageRouteError:
            normalized_route = "/"
        snapshot_id = (
            self.runtime.route_snapshots.get((space.ref.path, normalized_route))
            or self.runtime.latest_snapshot.get(space.ref.path, "")
        )
        ok = bool(response.get("isSuccess"))
        error_obj = response.get("structuredError") or {}
        error_code = "" if ok else str(error_obj.get("code") or "INVOKE_FAILED")
        error_message = "" if ok else str(error_obj.get("message") or "Method failed.")
        envelope = _envelope(
            ok=ok,
            snapshot_id=snapshot_id,
            return_data=response.get("methodReturnData") if ok else None,
            error=error_code,
            content=(
                ("Action executed." if is_action else "Method executed.")
                if ok
                else f"{error_code}: {error_message}"
            ),
        )
        envelope["statePatch"] = response.get("statePatch") or {}
        envelope["stateRemovedKeys"] = list(response.get("stateRemovedKeys") or [])
        envelope["stateVersion"] = int(response.get("stateVersion") or 0)
        envelope["dataPatch"] = response.get("dataPatch") or {}
        envelope["clientActionList"] = list(response.get("clientActionList") or [])
        for key in ("route", "page", "invocation", "runtimeContract", "stale"):
            if key in response:
                envelope[key] = response[key]
        return envelope

    def handle_inspect(self, body: Dict[str, Any]) -> Dict[str, Any]:
        space = self.spaces.get(str(body.get("workspaceId") or ""))
        if space is None:
            return _envelope(ok=False, error="SPACE_NOT_FOUND", content="Space not found.")
        raw_targets = body.get("targets") or ["data"]
        if not isinstance(raw_targets, list) or not raw_targets:
            return _envelope(ok=False, error="TARGETS_REQUIRED", content="targets must be a non-empty array.")
        targets = [str(target).strip().lower() for target in raw_targets if str(target).strip()]
        allowed = {"mcl", "mcs", "data", "schedule", "skill"}
        unknown = [target for target in targets if target not in allowed]
        if unknown:
            return _envelope(ok=False, error="TARGET_UNSUPPORTED", content=f"Unsupported target(s): {', '.join(unknown)}")
        mode = str(body.get("mode") or "ACCESS").strip().upper()
        if mode in {"USAGE", "DEVELOPER"}:
            mode = {"USAGE": "ACCESS", "DEVELOPER": "DEVELOPMENT"}[mode]
        if mode not in {"ACCESS", "DEVELOPMENT"}:
            return _envelope(ok=False, error="INVALID_MODE", content="mode must be ACCESS or DEVELOPMENT.")
        data_options = body.get("dataOptions") or body.get("data_options") or {}
        page_options = body.get("pageOptions") or body.get("page_options") or {}
        schedule_options = body.get("scheduleOptions") or body.get("schedule_options") or {}
        if not isinstance(data_options, dict) or not isinstance(page_options, dict) or not isinstance(schedule_options, dict):
            return _envelope(ok=False, error="OPTIONS_INVALID", content="dataOptions/pageOptions/scheduleOptions must be objects.")
        result = self.runtime.inspect(
            space,
            targets=targets,
            mode=mode,
            data_options=data_options,
            page_options=page_options,
        )
        if "schedule" in targets:
            tasks = self.schedule_list(space.ref.path)
            status = str(schedule_options.get("status") or "").strip().lower()
            if status:
                tasks = [task for task in tasks if str(task.get("status") or "").lower() == status]
            result["schedule"] = {"tasks": tasks, "count": len(tasks)}
        if "skill" in targets:
            result["skill"] = {
                "skills": [],
                "note": "The standalone reference host has no skill store.",
            }
        return _envelope(
            ok=True,
            snapshot_id=self.runtime.latest_snapshot.get(space.ref.path, ""),
            return_data=result,
            content=f"Inspected {', '.join(targets)} for Space {space.ref.path} ({mode}).",
        )

    def handle_diagnostics(self, body: Dict[str, Any]) -> Dict[str, Any]:
        space = self.spaces.get(str(body.get("workspaceId") or ""))
        if space is None:
            return _envelope(ok=False, error="SPACE_NOT_FOUND", content="Space not found.")
        report = self.runtime.diagnostics(space)
        return _envelope(
            ok=bool(report.get("found")),
            snapshot_id=report.get("snapshot_id", ""),
            diagnostics=report.get("diagnostics") or [],
            error=report.get("error", ""),
            content=f"{len(report.get('diagnostics') or [])} diagnostic(s).",
        )


def make_handler(host: ReferenceHost):
    class Handler(BaseHTTPRequestHandler):
        server_version = "MCLSpaceReference/0.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
            return

        def _send(self, status: int, payload: Any) -> None:
            data = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.send_header("content-length", str(len(data)))
            self.send_header("access-control-allow-origin", "*")
            self.send_header("access-control-allow-headers", "content-type,x-mcl-host-token")
            self.send_header("access-control-allow-methods", "GET,POST,PUT,PATCH,DELETE,OPTIONS")
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> Dict[str, Any]:
            length = int(self.headers.get("content-length") or 0)
            if length <= 0:
                return {}
            if length > MAX_BODY_BYTES:
                raise ValueError("request body too large")
            raw = self.rfile.read(length)
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("request body must be a JSON object")
            return parsed

        def _authorized(self) -> bool:
            if not host.token:
                return True
            return self.headers.get("x-mcl-host-token", "") == host.token

        def do_OPTIONS(self) -> None:  # noqa: N802 - stdlib
            self.send_response(204)
            self.send_header("access-control-allow-origin", "*")
            self.send_header("access-control-allow-headers", "content-type,x-mcl-host-token")
            self.send_header("access-control-allow-methods", "GET,POST,PUT,PATCH,DELETE,OPTIONS")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802 - stdlib
            if not self._authorized():
                self._send(401, {"code": "UNAUTHORIZED", "message": "Invalid host token."})
                return
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
            if path == "/health":
                self._send(200, {"ok": True, "spaces": len(host.spaces.list())})
                return
            if path == "/api/space/spaces":
                self._send(200, {"spaces": _spaces_payload(host)})
                return
            if path == "/api/space/agent-session":
                # Local polling endpoint: the Space page reads a triggered
                # Agent turn back here instead of holding an invoke open.
                self._send(200, host.agent_session_state(str(query.get("session_id") or "")))
                return
            if path == "/api/internal/mcl/capabilities":
                runtime = host.runtime
                payload = {
                    "ok": True,
                    "compat_imports": bool(getattr(runtime, "compat_imports", False)),
                    "engine": str(getattr(runtime.executor, "engine", "tree") or "tree"),
                }
                if runtime.capabilities is not None:
                    payload.update(runtime.capabilities.status())
                self._send(200, payload)
                return
            parts = path.split("/")
            # /api/space/spaces/{id}/context|runtime/start
            if len(parts) >= 6 and parts[1:4] == ["api", "space", "spaces"]:
                space_id = unquote(parts[4])
                space = host.spaces.get(space_id)
                if space is None:
                    self._send(404, {"code": "SPACE_NOT_FOUND", "message": "Space not found."})
                    return
                if parts[5:] == ["context"]:
                    self._send(200, {"space_id": space_id, "content": host.spaces.context(space_id)})
                    return
                if parts[5:] == ["runtime", "start"]:
                    route = query.get("route") or "/"
                    self._send(200, host.runtime.compile(space, route))
                    return
                if parts[5:] == ["pages"]:
                    self._send(200, host.runtime.pages(space))
                    return
                if parts[5:] == ["runtime", "page"]:
                    payload = host.runtime.page_artifact(space, query.get("route") or "/")
                    self._send(200 if payload.get("found") else 404, payload)
                    return
            self._send(404, {"code": "NOT_FOUND", "message": f"No route for {path}."})

        def do_POST(self) -> None:  # noqa: N802 - stdlib
            if not self._authorized():
                self._send(401, {"code": "UNAUTHORIZED", "message": "Invalid host token."})
                return
            path = urlparse(self.path).path.rstrip("/") or "/"
            try:
                body = self._body()
            except Exception as exc:
                self._send(400, {"code": "INVALID_BODY", "message": str(exc)})
                return
            parts = path.split("/")
            if len(parts) >= 6 and parts[1:4] == ["api", "space", "spaces"]:
                space_id = unquote(parts[4])
                space = host.spaces.get(space_id)
                if space is None:
                    self._send(404, {"code": "SPACE_NOT_FOUND", "message": "Space not found."})
                    return
                action = "/".join(parts[5:])
                if action == "runtime/invoke":
                    contract_error = _contract_version_error(body)
                    if contract_error:
                        self._send(400, {"code": "CONTRACT_VERSION_UNSUPPORTED", "message": contract_error})
                        return
                    response = host.runtime.execute(
                        space,
                        method_name=str(body.get("methodName") or ""),
                        args=dict(body.get("inputParameters") or {}),
                        snapshot_id=str(body.get("currentSnapshotId") or ""),
                        component_context_map=dict(body.get("componentContextMap") or {}),
                        route=str(body.get("route") or body.get("pagePath") or "/"),
                        route_query=dict(body.get("pageQuery") or {}),
                        # The renderer channel carries page actions and direct
                        # service calls; `auto` resolves page first, then
                        # service, without falling back across the route.
                        namespace="auto",
                        initiator_session_id=str(body.get("initiatorSessionId") or body.get("initiator_session_id") or ""),
                    )
                    # Read-only methods never rewrite data.json; dirty methods
                    # persist only their patch.
                    persist_started = time.perf_counter()
                    _persist_space_response(host, space, response)
                    if str(os.getenv("MCL_PROFILE", "")).strip().lower() in {"1", "true", "yes", "on"}:
                        timings = dict(response.get("timings") or {})
                        timings["persist_ms"] = round((time.perf_counter() - persist_started) * 1000.0, 3)
                        timings["response_bytes"] = len(json.dumps(response, ensure_ascii=False, default=str).encode("utf-8"))
                        response["timings"] = timings
                    self._send(200, response)
                    return
                if action == "runtime/invoke/stream":
                    self.send_response(200)
                    self.send_header("content-type", "text/event-stream; charset=utf-8")
                    self.send_header("cache-control", "no-cache")
                    self.send_header("access-control-allow-origin", "*")
                    self.end_headers()
                    events: list = []

                    def on_state(root_key: str, value: Any, deleted: bool) -> None:
                        events.append({"rootKey": root_key, "value": value, "deleted": deleted})

                    response = host.runtime.execute(
                        space,
                        method_name=str(body.get("methodName") or ""),
                        args=dict(body.get("inputParameters") or {}),
                        snapshot_id=str(body.get("currentSnapshotId") or ""),
                        state_callback=on_state,
                        component_context_map=dict(body.get("componentContextMap") or {}),
                        route=str(body.get("route") or body.get("pagePath") or "/"),
                        route_query=dict(body.get("pageQuery") or {}),
                        namespace="auto",
                        initiator_session_id=str(body.get("initiatorSessionId") or body.get("initiator_session_id") or ""),
                    )
                    _persist_space_response(host, space, response)
                    for index, event in enumerate(events, start=1):
                        frame = {"requestId": str(body.get("requestId") or ""), "eventSequence": index, "snapshotId": host.runtime.latest_snapshot.get(space.ref.path, ""), **event}
                        self.wfile.write(f"event: state\ndata: {json.dumps(frame, ensure_ascii=False, default=str)}\n\n".encode("utf-8"))
                    name = "complete" if response.get("isSuccess") else "error"
                    self.wfile.write(f"event: {name}\ndata: {json.dumps({'response': response}, ensure_ascii=False, default=str)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    return
            if path == "/api/internal/mcl/compile":
                self._send(200, host.handle_compile(body))
                return
            if path == "/api/internal/mcl/diagnostics":
                self._send(200, host.handle_diagnostics(body))
                return
            if path == "/api/internal/mcl/invoke":
                self._send(200, host.handle_invoke(body))
                return
            if path == "/api/internal/mcl/inspect":
                self._send(200, host.handle_inspect(body))
                return
            if path == "/api/internal/mcl/schedule":
                self._send(200, host.handle_schedule(body))
                return
            self._send(404, {"code": "NOT_FOUND", "message": f"No route for {path}."})

        def do_PATCH(self) -> None:  # noqa: N802 - stdlib
            if not self._authorized():
                self._send(401, {"code": "UNAUTHORIZED", "message": "Invalid host token."})
                return
            path = urlparse(self.path).path.rstrip("/") or "/"
            parts = path.split("/")
            if len(parts) == 5 and parts[1:4] == ["api", "space", "spaces"]:
                space_id = unquote(parts[4])
                try:
                    body = self._body()
                except Exception as exc:
                    self._send(400, {"code": "INVALID_BODY", "message": str(exc)})
                    return
                try:
                    space = host.spaces.rename(space_id, body.get("name"))
                except FileSpaceError as exc:
                    status = 400 if exc.code.startswith("SPACE_NAME") else 500
                    self._send(status, {"code": exc.code, "message": exc.message})
                    return
                if space is None:
                    self._send(404, {"code": "SPACE_NOT_FOUND", "message": "Space not found."})
                    return
                self._send(200, {"space": _space_summary(space.ref), "spaces": _spaces_payload(host)})
                return
            self._send(404, {"code": "NOT_FOUND", "message": f"No route for {path}."})

        def do_DELETE(self) -> None:  # noqa: N802 - stdlib
            if not self._authorized():
                self._send(401, {"code": "UNAUTHORIZED", "message": "Invalid host token."})
                return
            path = urlparse(self.path).path.rstrip("/") or "/"
            parts = path.split("/")
            if len(parts) == 5 and parts[1:4] == ["api", "space", "spaces"]:
                try:
                    deleted = host.spaces.delete(unquote(parts[4]))
                except FileSpaceError as exc:
                    self._send(500, {"code": exc.code, "message": exc.message})
                    return
                if deleted is None:
                    self._send(404, {"code": "SPACE_NOT_FOUND", "message": "Space not found."})
                    return
                self._send(200, {"deleted": deleted.id, "spaces": _spaces_payload(host)})
                return
            self._send(404, {"code": "NOT_FOUND", "message": f"No route for {path}."})

    return Handler


def serve(spaces_root: str, host: str = "127.0.0.1", port: int = 8765, token: str = "") -> None:
    backend = ReferenceHost(spaces_root, token=token)
    server = _LoopbackHTTPServer((host, port), make_handler(backend))
    print(f"MCL Space reference host listening on http://{host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
