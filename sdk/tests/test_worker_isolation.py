"""Worker isolation prototype: result round-trip, timeout and cancellation."""

from __future__ import annotations

import threading
import time

import pytest

from mcl_sdk.application.runtime.worker import run_flow_in_worker
from mcl_sdk.domain.parser.flow_ir import compile_flow


def _ir(code: str):
    result = compile_flow(code, inputs={})
    assert result.supported, result.reasons
    return result.ir


def test_worker_returns_a_plain_result():
    result = run_flow_in_worker(_ir("total = 0\nfor i in range(5):\n    total += i\nreturn total"), {})
    assert result.ok is True, result
    assert result.value == 10
    assert result.steps > 0


def test_worker_timeout_kills_the_child():
    result = run_flow_in_worker(
        _ir("index = 0\nwhile True:\n    index += 1\nreturn index"),
        {},
        max_steps=10_000_000,
        deadline_ms=10_000,
        timeout_ms=100,
    )
    assert result.ok is False
    assert result.error_code == "EXECUTION_TIMEOUT"
    assert result.killed is True


def test_worker_cancellation_kills_the_child():
    cancel = threading.Event()

    def trigger():
        time.sleep(0.05)
        cancel.set()

    threading.Thread(target=trigger, daemon=True).start()
    result = run_flow_in_worker(
        _ir("index = 0\nwhile True:\n    index += 1\nreturn index"),
        {},
        max_steps=10_000_000,
        deadline_ms=10_000,
        timeout_ms=2_000,
        cancel_event=cancel,
    )
    assert result.ok is False
    assert result.error_code == "EXECUTION_CANCELLED"
    assert result.killed is True


def test_worker_budget_error_is_reported():
    result = run_flow_in_worker(
        _ir("index = 0\nwhile index < 1000:\n    index += 1\nreturn index"),
        {},
        max_steps=20,
        deadline_ms=10_000,
        timeout_ms=2_000,
    )
    assert result.ok is False
    assert result.error_code == "EXECUTION_BUDGET_EXCEEDED"
