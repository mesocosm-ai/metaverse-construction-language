"""``tasks`` capability: declarative, argv-only subprocess execution.

A task is named in the host configuration; Space code cannot build an arbitrary
command line.  There is no shell, the working directory and timeout come from
the registry, output is capped, and the shared execution budget can cancel or
kill the child.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .base import CapabilityPort
from .config import TaskSpec
from .models import (
    CAPABILITY_INVALID_REQUEST,
    CAPABILITY_UNAVAILABLE,
    CapabilityError,
    CapabilityFailure,
    CapabilityResult,
)

_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class TasksCapability(CapabilityPort):
    name = "tasks"

    @property
    def enabled(self) -> bool:
        return self.config.tasks_enabled

    def _resolve_task(self, name: str) -> TaskSpec:
        task = self.config.tasks.get(name)
        if task is None:
            raise CapabilityError(
                CapabilityFailure(CAPABILITY_UNAVAILABLE, f"任务 {name} 未在宿主配置中声明")
            )
        return task

    def _format_argv(self, task: TaskSpec, args: Dict[str, Any]) -> List[str]:
        argv: List[str] = []
        for item in task.argv:
            def replace(match: Any) -> str:
                key = match.group(1)
                if key not in args:
                    raise CapabilityError(
                        CapabilityFailure(CAPABILITY_INVALID_REQUEST, f"任务参数缺少 {key}")
                    )
                return str(args[key])

            argv.append(_PLACEHOLDER.sub(replace, str(item)))
        return argv

    def run(
        self,
        name: Any,
        *,
        args: Optional[Dict[str, Any]] = None,
        timeout_ms: Optional[int] = None,
    ) -> CapabilityResult:
        task_name = str(name or "").strip()
        payload = dict(args or {})
        if not isinstance(payload, dict):
            payload = {}
        target = task_name
        configured = self.config.tasks.get(task_name) if task_name else None

        def run_task(_timeout: int) -> Tuple[Any, Dict[str, Any]]:
            if not task_name:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_INVALID_REQUEST, "任务名不能为空")
                )
            task = self._resolve_task(task_name)
            argv = self._format_argv(task, payload)
            cwd = self.config.base_dir / task.cwd if task.cwd else self.config.base_dir
            try:
                cwd = Path(cwd).expanduser().resolve()
            except OSError as exc:
                raise CapabilityError(
                    CapabilityFailure(CAPABILITY_INVALID_REQUEST, f"任务工作目录不可用: {exc}")
                ) from exc
            env = {
                "PATH": os.environ.get("PATH", ""),
                "HOME": os.environ.get("HOME", ""),
                "LANG": os.environ.get("LANG", "C.UTF-8"),
            }
            env.update({str(key): str(value) for key, value in task.env.items()})
            limit = int(self.config.tasks_max_output_bytes)
            timeout_seconds = max(0.001, _timeout / 1000.0)
            process = subprocess.Popen(
                argv,
                cwd=str(cwd),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                shell=False,
                start_new_session=True,
            )
            outputs: Dict[str, List[bytes]] = {"stdout": [], "stderr": []}
            sizes: Dict[str, int] = {"stdout": 0, "stderr": 0}
            truncated = {"value": False}

            def reader(stream: Any, key: str) -> None:
                try:
                    while True:
                        chunk = stream.read(4096)
                        if not chunk:
                            break
                        if sizes[key] < limit:
                            room = limit - sizes[key]
                            outputs[key].append(chunk[:room])
                            sizes[key] += len(chunk[:room])
                            if len(chunk) > room:
                                truncated["value"] = True
                        else:
                            truncated["value"] = True
                finally:
                    try:
                        stream.close()
                    except Exception:  # pragma: no cover - defensive
                        pass

            threads = [
                threading.Thread(target=reader, args=(process.stdout, "stdout"), daemon=True),
                threading.Thread(target=reader, args=(process.stderr, "stderr"), daemon=True),
            ]
            for thread in threads:
                thread.start()
            deadline = time.monotonic() + timeout_seconds
            try:
                while True:
                    code = process.poll()
                    if code is not None:
                        break
                    if self._cancelled():
                        process.kill()
                        raise CapabilityError(
                            CapabilityFailure("CAPABILITY_CANCELLED", "任务已取消")
                        )
                    if time.monotonic() > deadline:
                        process.kill()
                        raise CapabilityError(
                            CapabilityFailure("CAPABILITY_TIMEOUT", f"任务超时 {_timeout}ms", retryable=True)
                        )
                    time.sleep(0.02)
            finally:
                try:
                    process.wait(timeout=2)
                except Exception:  # pragma: no cover - defensive
                    process.kill()
                for thread in threads:
                    thread.join(timeout=1)
            stdout = b"".join(outputs["stdout"]).decode("utf-8", errors="replace")
            stderr = b"".join(outputs["stderr"]).decode("utf-8", errors="replace")
            return (
                {
                    "returncode": int(code or 0),
                    "stdout": stdout,
                    "stderr": stderr,
                    "truncated": bool(truncated["value"]),
                },
                {"bytes": sizes["stdout"] + sizes["stderr"]},
            )

        return self.call(
            "run",
            run_task,
            target=target,
            timeout_ms=timeout_ms,
            default_timeout_ms=configured.timeout_ms if configured is not None else 60_000,
        )
