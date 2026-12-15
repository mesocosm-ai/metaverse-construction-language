"""Harness for the Runtime V2 kanban proof-of-concept.

The PoC must run on **the same kanban business sources** in two runtime modes
with **the same isolated seed data**.  This module copies a live Space (sources
only — ``data.json`` is deliberately dropped so ``bootstrap`` writes the
deterministic seed), rewrites the ``runtime:`` frontmatter, boots an in-process
reference host and drives

    open task detail -> advance to the adjacent status -> board refresh -> reload

over the same HTTP endpoints the reference host exposes.  It is shared by
``sdk/tests/test_kanban_poc.py`` and ``sdk/bench/kanban_poc.py``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

from mcl_sdk.server.http import ReferenceHost, make_handler

DEFAULT_SOURCE_SPACE = (
    Path(os.environ["MCL_POC_SPACE"]).expanduser()
    if os.environ.get("MCL_POC_SPACE")
    else Path.home() / "mcl-spaces" / "kanban"
)
PLAN_ROUTE = "/sub_pages/plan"
#: Marks the task whose status the PoC advances.  It comes from the Space's own
#: seed payload, so the run never depends on records a user added later.
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")


def _rewrite_runtime(manifest: str, runtime: str) -> str:
    lines = manifest.splitlines()
    output = []
    replaced = False
    in_frontmatter = False
    for index, line in enumerate(lines):
        if index == 0 and line.strip() == "---":
            in_frontmatter = True
            output.append(line)
            continue
        if in_frontmatter and line.strip() == "---":
            if not replaced:
                output.append(f"runtime: {runtime}")
                replaced = True
            in_frontmatter = False
            output.append(line)
            continue
        if in_frontmatter and line.strip().startswith("runtime:"):
            output.append(f"runtime: {runtime}")
            replaced = True
            continue
        output.append(line)
    if not replaced:
        return f"---\nname: PoC\nruntime: {runtime}\n---\n" + manifest
    return "\n".join(output)


def prepare_space(
    source_space: Path,
    spaces_root: Path,
    *,
    runtime: str,
    name: str = "kanban-poc",
) -> Path:
    target = spaces_root / name
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    for item in source_space.iterdir():
        if item.name in {"data.json"}:
            continue
        if item.is_dir():
            shutil.copytree(item, target / item.name)
        else:
            shutil.copy2(item, target / item.name)
    manifest = (target / "SPACE.md").read_text(encoding="utf-8")
    (target / "SPACE.md").write_text(_rewrite_runtime(manifest, runtime), encoding="utf-8")
    return target


class ReferenceServer:
    def __init__(self, spaces_root: Path) -> None:
        self.root = spaces_root
        self.backend = ReferenceHost(str(spaces_root))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.backend))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self) -> "ReferenceServer":
        self.thread.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def get(self, path: str) -> Dict[str, Any]:
        with urllib.request.urlopen(self.base + path, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))

    def post(self, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"content-type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))


def normalize(value: Any) -> Any:
    """Drop timestamps so two runs can be compared byte for byte."""

    if isinstance(value, dict):
        return {key: normalize(item) for key, item in value.items() if key not in {"_version"}}
    if isinstance(value, list):
        return [normalize(item) for item in value]
    if isinstance(value, str) and TIMESTAMP_RE.match(value):
        return "<timestamp>"
    return value


def apply_patch(state: Dict[str, Any], patch: Dict[str, Any], removed: Any = None) -> Dict[str, Any]:
    merged = dict(state or {})
    merged.update(patch or {})
    for key in removed or []:
        merged.pop(key, None)
    return merged


class KanbanChain:
    """One end-to-end run of the kanban chain in one runtime mode."""

    def __init__(self, server: ReferenceServer, space_id: str, route: str = PLAN_ROUTE) -> None:
        self.server = server
        self.space_id = space_id
        self.route = route
        self.state: Dict[str, Any] = {}

    # -- transport -------------------------------------------------------
    def _start(self) -> Dict[str, Any]:
        return self.server.get(f"/api/space/spaces/{self.space_id}/runtime/start?route={self.route}")

    def _page(self) -> Dict[str, Any]:
        return self.server.get(f"/api/space/spaces/{self.space_id}/runtime/page?route={self.route}")

    def _invoke(self, method: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        response = self.server.post(
            f"/api/space/spaces/{self.space_id}/runtime/invoke",
            {
                "spaceId": self.space_id,
                "methodName": method,
                "inputParameters": dict(args or {}),
                "route": self.route,
            },
        )
        if not response.get("isSuccess"):
            raise AssertionError(f"{method} failed: {response.get('structuredError')}")
        self.state = apply_patch(
            self.state,
            response.get("statePatch") or {},
            response.get("stateRemovedKeys") or [],
        )
        return response

    # -- chain -----------------------------------------------------------
    def load(self) -> Dict[str, Any]:
        started = self._start()
        page = self._page()
        if not page.get("found"):
            raise AssertionError(f"page {self.route} missing: {page}")
        self.state = dict(page["artifact"].get("initial_state") or {})
        self.state.update(started.get("initial_state") or {})
        return {"start": started, "page": page, "runtime": page.get("runtime") or started.get("runtime") or {}}

    def pick_task(self) -> Dict[str, Any]:
        columns = list(self.state.get("columns") or [])
        for column in columns:
            if column.get("key") == "doing" and column.get("tasks"):
                return dict(column["tasks"][0])
        for column in columns:
            for task in column.get("tasks") or []:
                if task.get("next_status"):
                    return dict(task)
        raise AssertionError("seed board has no movable task")

    def run(self) -> Dict[str, Any]:
        context = self.load()
        init = self._invoke("init")
        task = self.pick_task()

        detail = self._invoke("open_task_detail", {"task_id": task["id"]})
        detail_patch = detail.get("statePatch") or {}
        assert detail_patch.get("modal") == "task_detail", detail_patch.get("modal")
        assert (detail_patch.get("task_detail") or {}).get("id") == task["id"]

        advance = self._invoke("advance_task", {"task_id": task["id"], "status": task["next_status"]})
        advance_patch = advance.get("statePatch") or {}
        assert (advance_patch.get("task_detail") or {}).get("status") == task["next_status"]

        # A board refresh is part of advance_task; assert the visible column moved.
        moved = False
        for column in self.state.get("columns") or []:
            for item in column.get("tasks") or []:
                if item.get("id") == task["id"] and column.get("key") == task["next_status"]:
                    moved = True
        assert moved, "board column did not refresh after advance"

        # Browser reload: state is rebuilt from data.json + the db snapshot.
        reloaded_context = self.load()
        reloaded_init = self._invoke("init")
        status_after_reload = None
        for column in self.state.get("columns") or []:
            for item in column.get("tasks") or []:
                if item.get("id") == task["id"]:
                    status_after_reload = item.get("status")
        assert status_after_reload == task["next_status"], status_after_reload

        # Failure path: a stale expected_version must report a conflict, never
        # a fake success.
        stale = self._invoke(
            "save_task",
            {
                "task_id": task["id"],
                "title": task.get("title") or "PoC",
                "content": task.get("content") or "",
                "iteration_id": "",
                "iteration_name": task.get("iteration_name") or "",
                "status": task["next_status"],
                "tags": ",".join(task.get("tags") or []),
                "expected_version": 1,
            },
        )
        assert (stale.get("methodReturnData") or {}).get("ok") is (not (stale.get("methodReturnData") or {}).get("conflict"))

        return {
            "runtime": context["runtime"],
            "task": {"id": task["id"], "from": task["status"], "to": task["next_status"]},
            "steps": {
                "init": _step(init),
                "open_task_detail": _step(detail),
                "advance_task": _step(advance),
                "reload_init": _step(reloaded_init),
            },
            "after_reload": status_after_reload,
            "conflict": {
                "ok": (stale.get("methodReturnData") or {}).get("ok"),
                "conflict": (stale.get("methodReturnData") or {}).get("conflict"),
            },
            "final_state": normalize(self.state),
        }


def _step(response: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "isSuccess": response.get("isSuccess"),
        "methodReturnData": normalize(response.get("methodReturnData")),
        "statePatch": normalize(response.get("statePatch")),
        "stateRemovedKeys": list(response.get("stateRemovedKeys") or []),
        "dataPatchKeys": sorted((response.get("dataPatch") or {}).keys()),
        "clientActionList": normalize(response.get("clientActionList")),
        "invocation": response.get("invocation"),
        "stateVersion": response.get("stateVersion"),
        "isPersisted": response.get("isPersisted"),
    }


def run_mode(
    source_space: Path,
    spaces_root: Path,
    *,
    runtime: str,
    space_id: str = "kanban-poc",
) -> Dict[str, Any]:
    prepare_space(source_space, spaces_root, runtime=runtime, name=space_id)
    with ReferenceServer(spaces_root) as server:
        return KanbanChain(server, space_id).run()
