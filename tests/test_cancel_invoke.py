"""Cancelling an in-flight invoke (#420).

An agent that cancels a call, or disconnects, used to leave the callback
running to the end. A ``yield``-ing callback now stops at its next yield
when a ``notifications/cancelled`` names its request, or when the progress
stream's client goes away.
"""
import json
import threading

import pytest

pytest.importorskip("dash.mcp")

from fast_dash import FastDash
from fast_dash import mcp as fmcp


def _cancel_all_inflight():
    for rid in list(fmcp._INFLIGHT):
        fmcp._handle_cancel_notification(
            {"method": "notifications/cancelled", "params": {"requestId": rid}})


def test_drain_stops_at_the_yield_and_closes_the_generator():
    seen, closed = [], []

    def gen():
        try:
            for i in range(10):
                yield i
        finally:
            closed.append(True)

    cancel = threading.Event()

    def push(frame):
        seen.append(frame)
        if frame == 2:
            cancel.set()

    assert fmcp._drain_cancellable(gen(), push, cancel) is fmcp._CANCELLED
    assert seen == [0, 1, 2] and closed == [True]


def test_drain_without_cancel_returns_the_last_frame():
    assert fmcp._drain_cancellable(iter_gen(3), None, threading.Event()) == 2


def iter_gen(n):
    yield from range(n)


def test_cancel_sets_only_the_named_run():
    a, b = fmcp._register_run("r-a"), fmcp._register_run("r-b")
    try:
        assert fmcp._handle_cancel_notification(
            {"method": "notifications/cancelled", "params": {"requestId": "r-a"}})
        assert a.is_set() and not b.is_set()
    finally:
        fmcp._unregister_run("r-a", a)
        fmcp._unregister_run("r-b", b)
    assert "r-a" not in fmcp._INFLIGHT and "r-b" not in fmcp._INFLIGHT


def test_an_ambiguous_id_cancels_nothing():
    a, b = fmcp._register_run(5), fmcp._register_run(5)
    try:
        fmcp._handle_cancel_notification(
            {"method": "notifications/cancelled", "params": {"requestId": 5}})
        assert not a.is_set() and not b.is_set()
    finally:
        fmcp._unregister_run(5, a)
        fmcp._unregister_run(5, b)


def test_other_messages_are_not_cancels():
    assert not fmcp._handle_cancel_notification({"method": "tools/call", "id": 1})
    assert not fmcp._handle_cancel_notification(None)


def _app():
    ticks, closed = [], []

    def long_job(n: int = 20) -> str:
        try:
            for i in range(1, n + 1):
                ticks.append(i)
                if i == 3:
                    _cancel_all_inflight()      # the agent cancels mid-run
                yield f"tick {i}"
            yield "done"
        finally:
            closed.append(True)

    app = FastDash(callback_fn=long_job, mcp_server=True)
    return app, ticks, closed


@pytest.mark.parametrize("progress", [False, True])
def test_invoke_stops_when_cancelled(progress):
    app, ticks, closed = _app()
    client = app.mcp_test_client()
    kw = {"on_progress": lambda m: None} if progress else {}
    r = client.invoke(inputs={"n": 20}, **kw)
    assert r["ok"] is False and r["cancelled"] is True
    assert ticks == [1, 2, 3] and closed == [True]
    assert fmcp._INFLIGHT == {}
    # The next run is not affected by the earlier cancel.
    ticks.clear()
    r2 = client.invoke(inputs={"n": 2})
    assert r2["ok"] is True and ticks == [1, 2]


def test_plain_callback_is_unaffected():
    def add(a: int = 1, b: int = 2) -> int:
        return a + b

    r = FastDash(callback_fn=add, mcp_server=True).mcp_test_client().invoke()
    assert r["ok"] is True and fmcp._INFLIGHT == {}


def test_connect_timeout_asks_the_server_to_cancel():
    client = object.__new__(fmcp.MCPClient)
    client.url, client.timeout, client._next_id = "http://x/mcp", 1.5, 0
    client._schemas = {"invoke": ["inputs"]}
    sent = []

    def fake_request(method, body=None, on_line=None):
        msg = json.loads(body)
        sent.append(msg)
        if msg.get("method") == "tools/call":
            raise fmcp._RequestTimeout()
        return 202, "", b""

    client._request = fake_request
    with pytest.raises(fmcp.MCPError, match="did not answer within 1.5s"):
        client.invoke(inputs={})
    assert sent[-1]["method"] == "notifications/cancelled"
    assert sent[-1]["params"]["requestId"] == sent[0]["id"]
