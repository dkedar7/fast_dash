"""Regression tests for streaming (0.7.0 batch 3) and async callbacks (#489).

#212 a ``yield`` callback no longer 500s a UI Run: each value streams, the last
     one is the result (and it just drains when ``stream=False``).
#207 MCP ``invoke`` returns the drained value, not a generator repr.
#233 ``update()`` takes the bare name or the ``output_``-prefixed id, and a bad
     name gets an error listing the valid ones.
#489 ``async def`` and async generator callbacks execute across UI, multi-fn,
     steps, DynamicDash, chat sidecar, and MCP modes.
"""
import asyncio
import concurrent.futures
import contextvars
import json
import threading
import warnings
from types import SimpleNamespace

import pytest

import fast_dash.fast_dash as fdm
from fast_dash import DynamicDash, FastDash, Text, update
from fast_dash.chat import run_turn
from fast_dash.utils import _drain_generator, _find_stream_output

warnings.filterwarnings("ignore")


def _ui_run(app, sock="SID1"):
    """POST a genuine Run click; return (status, response, socket.io pushes)."""
    emitted = []
    orig = fdm.emit
    fdm.emit = lambda cid, payload, **kw: emitted.append((cid, payload["value"]))
    try:
        first = app.outputs_with_ids[0].id
        key = next(k for k, v in app.app.callback_map.items()
                   if "callback" in v and f"{first}." in k
                   and any(i["id"] == "submit_inputs" for i in v["inputs"]))
        cb = app.app.callback_map[key]
        vals = {c.id: getattr(c, c.component_property, None) for c in app.inputs_with_ids}

        def spec(d, value):
            return {"id": d["id"], "property": d["property"], "value": value}
        inputs = [spec(d, 1 if d["id"] == "submit_inputs" else vals.get(d["id"]))
                  for d in cb["inputs"]]
        state = [spec(d, sock if d["property"] == "socketId" else None)
                 for d in cb.get("state", [])]
        outs = [{"id": o.split(".")[0], "property": o.split(".")[1].split("@")[0]}
                for o in key.strip(".").split("...")]
        client = app.app.server.test_client()
        client.get("/")
        r = client.post("/_dash-update-component", json={
            "output": key, "outputs": outs, "inputs": inputs, "state": state,
            "changedPropIds": ["submit_inputs.n_clicks"]})
        return r.status_code, json.dumps(r.get_json()), [v for _, v in emitted]
    finally:
        fdm.emit = orig


def slow_count(n: int = 3) -> str:
    out = ""
    for i in range(1, n + 1):
        out += f"tick {i}\n"
        yield out


FINAL = "tick 1\ntick 2\ntick 3\n"


# --- #212 ------------------------------------------------------------------ #

def test_generator_streams_each_value_and_ends_on_the_last():
    code, resp, pushes = _ui_run(FastDash(callback_fn=slow_count, stream=True))
    assert code == 200
    assert pushes == ["tick 1\n", "tick 1\ntick 2\n", FINAL]
    assert json.dumps(FINAL)[1:-1] in resp
    assert "went wrong" not in resp


def test_generator_without_stream_just_drains():
    code, resp, pushes = _ui_run(FastDash(callback_fn=slow_count))
    assert code == 200 and pushes == []
    assert json.dumps(FINAL)[1:-1] in resp


def test_yielded_tuple_streams_to_each_output():
    def two(n: int = 2):
        for i in range(n):
            yield f"a{i}", f"b{i}"
    fd = FastDash(callback_fn=two, outputs=["Text", "Text"], stream=True)
    code, resp, pushes = _ui_run(fd)
    assert code == 200
    assert pushes == ["a0", "b0", "a1", "b1"]


def test_drain_generator_passthrough_for_plain_values():
    assert _drain_generator(5) == 5
    assert _drain_generator(x for x in []) is None


# --- #207 ------------------------------------------------------------------ #

def test_mcp_invoke_drains_generator():
    pytest.importorskip("dash.mcp")
    app = FastDash(callback_fn=slow_count, stream=True, mcp_server=True)
    client = app.app.server.test_client()

    def rpc(method, params=None):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return client.post("/mcp", data=json.dumps(body),
                           headers={"Content-Type": "application/json"}).get_json()
    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "t", "version": "0"}})
    res = rpc("tools/call", {"name": "invoke", "arguments": {"inputs": {"n": 3}}})
    assert res["result"]["structuredContent"]["result"]["outputs"] == {
        "output_output_1": FINAL}


# --- #233 ------------------------------------------------------------------ #

@pytest.mark.parametrize("uid", ["output", "output_output"])
def test_update_accepts_bare_name_and_advertised_id(uid):
    def stream_text(input_text: str = "hi") -> str:
        output = ""
        for ch in "abc":
            output += ch
            update(uid, output)
        return output
    code, resp, pushes = _ui_run(FastDash(callback_fn=stream_text, stream=True))
    assert code == 200 and "went wrong" not in resp
    assert pushes == ["a", "ab", "abc"]


def test_update_bad_name_lists_valid_names():
    def stream_text(input_text: str = "hi") -> str:
        output = "x"
        update("nope", output)
        return output
    code, resp, pushes = _ui_run(FastDash(callback_fn=stream_text, stream=True))
    assert "no output named 'nope'" in resp and "'output'" in resp


def test_find_stream_output_with_function_prefix():
    outs = [SimpleNamespace(id="add_output_total")]
    for name in ("total", "output_total", "add_output_total"):
        assert _find_stream_output(outs, name, prefix="add_").id == "add_output_total"
    with pytest.raises(ValueError, match="one of: 'total'"):
        _find_stream_output(outs, "nope", prefix="add_")


# --- #333 ------------------------------------------------------------------ #

def _ui_run_real_emit(app, sock):
    """Like _ui_run, but with flask-socketio's real emit (no patch)."""
    orig = fdm.emit
    try:
        fdm.emit = orig
        first = app.outputs_with_ids[0].id
        key = next(k for k, v in app.app.callback_map.items()
                   if "callback" in v and f"{first}." in k
                   and any(i["id"] == "submit_inputs" for i in v["inputs"]))
        cb = app.app.callback_map[key]
        vals = {c.id: getattr(c, c.component_property, None) for c in app.inputs_with_ids}

        def spec(d, value):
            return {"id": d["id"], "property": d["property"], "value": value}
        inputs = [spec(d, 1 if d["id"] == "submit_inputs" else vals.get(d["id"]))
                  for d in cb["inputs"]]
        state = [spec(d, sock if d["property"] == "socketId" else None)
                 for d in cb.get("state", [])]
        outs = [{"id": o.split(".")[0], "property": o.split(".")[1].split("@")[0]}
                for o in key.strip(".").split("...")]
        client = app.app.server.test_client()
        client.get("/")
        r = client.post("/_dash-update-component", json={
            "output": key, "outputs": outs, "inputs": inputs, "state": state,
            "changedPropIds": ["submit_inputs.n_clicks"]})
        return r.status_code, json.dumps(r.get_json())
    finally:
        fdm.emit = orig


def test_stream_without_a_socket_returns_the_final_output(monkeypatch):
    # A plain sync-worker `gunicorn app:server` never connects socket.io, so
    # the Run arrives with socketId None. Emitting then read flask.request.sid
    # and raised AttributeError, and the page showed nothing (#333).
    import fast_dash.utils as fdu
    monkeypatch.setattr(fdu, "_warned_no_socket", False)
    app = FastDash(callback_fn=slow_count, stream=True)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        status, body = _ui_run_real_emit(app, sock=None)
        _ui_run_real_emit(app, sock=None)                 # warns only once
    assert status == 200
    assert json.dumps(FINAL)[1:-1] in body
    found = [x for x in w if "no socket.io connection" in str(x.message)]
    assert len(found) == 1
    msg = str(found[0].message)
    assert "backend='fastapi'" in msg and "uvicorn app:server" in msg
    assert msg.isascii()


def test_stream_with_a_socket_still_pushes():
    app = FastDash(callback_fn=slow_count, stream=True)
    status, body, pushes = _ui_run(app, sock="SID1")
    assert status == 200 and pushes and pushes[-1] == FINAL


@pytest.mark.parametrize("sidecar", [False, True])
def test_chat_without_a_socket_says_why(sidecar):
    # Flask chat streams each turn over socket.io only; without a connection
    # the reply never lands, so the turn answers with the fix instead (#333).
    def agent(query, ctx=None):
        yield "hello"
    app = (FastDash(callback_fn=lambda a=1: str(a), chat=agent) if sidecar
           else FastDash(callback_fn=lambda query: "hi", chat=True))
    key, cb = next((k, v) for k, v in app.app.callback_map.items()
                   if "callback" in v and any(i["id"] == "chat-submit-store"
                                              for i in v["inputs"]))
    outs = [{"id": o.split(".")[0], "property": o.split(".")[1].split("@")[0]}
            for o in key.strip(".").split("...")]
    state = [{"id": d["id"], "property": d["property"], "value": None}
             for d in cb.get("state", [])]
    client = app.app.server.test_client()
    client.get("/")
    r = client.post("/_dash-update-component", json={
        "output": key, "outputs": outs,
        "inputs": [{"id": "chat-submit-store", "property": "data",
                    "value": {"q": "hi", "n": 1}}],
        "state": state, "changedPropIds": ["chat-submit-store.data"]})
    assert r.status_code == 200
    body = json.dumps(r.get_json())
    assert "no socket.io connection" in body and "backend='fastapi'" in body


# --- #489 ------------------------------------------------------------------ #


def test_async_def_callback_runs_on_ui():
    async def greet(name: str = "world") -> str:
        await asyncio.sleep(0)
        return f"hello {name}"

    code, resp, pushes = _ui_run(FastDash(callback_fn=greet))
    assert code == 200 and pushes == []
    assert "hello world" in resp and "went wrong" not in resp


def test_async_def_multi_output_callback_runs_on_ui():
    async def pair(x: int = 3):
        await asyncio.sleep(0)
        return f"v={x}", x * 10

    code, resp, _pushes = _ui_run(
        FastDash(callback_fn=pair, outputs=["Text", "Text"])
    )
    assert code == 200 and "v=3" in resp and "30" in resp


def test_async_generator_streams_and_drains_on_ui():
    async def async_count(n: int = 3) -> str:
        out = ""
        for i in range(1, n + 1):
            await asyncio.sleep(0)
            out += f"tick {i}\n"
            yield out

    code, resp, pushes = _ui_run(FastDash(callback_fn=async_count, stream=True))
    assert code == 200
    assert pushes == ["tick 1\n", "tick 1\ntick 2\n", FINAL]
    assert json.dumps(FINAL)[1:-1] in resp

    code2, resp2, pushes2 = _ui_run(FastDash(callback_fn=async_count, stream=False))
    assert code2 == 200 and pushes2 == []
    assert json.dumps(FINAL)[1:-1] in resp2


def test_empty_async_generator_drains_to_none():
    async def empty():
        if False:
            yield "never"

    pushed = []
    assert _drain_generator(empty(), push=pushed.append) is None
    assert pushed == []


def test_drain_generator_preserves_contextvars_inside_running_event_loop():
    tag = contextvars.ContextVar("tag", default="unset")
    seen = []

    async def inner():
        await asyncio.sleep(0)
        seen.append(tag.get())
        return tag.get()

    async def outer():
        tok = tag.set("caller-ctx")
        try:
            return _drain_generator(inner())
        finally:
            tag.reset(tok)

    assert asyncio.run(outer()) == "caller-ctx"
    assert seen == ["caller-ctx"]


def test_async_def_and_async_gen_in_mcp_invoke():
    pytest.importorskip("dash.mcp")

    async def async_double(n: int = 2) -> int:
        await asyncio.sleep(0)
        return n * 2

    with FastDash(callback_fn=async_double, mcp_server=True).mcp_test_client() as app:
        res = app.invoke(inputs={"n": 4})
        assert res["ok"] is True and res["outputs"] == {"output_output_1": 8}

    async def async_steps(n: int = 3) -> str:
        out = ""
        for i in range(1, n + 1):
            await asyncio.sleep(0)
            out += f"tick {i}\n"
            yield out

    with FastDash(
        callback_fn=async_steps, stream=True, mcp_server=True
    ).mcp_test_client() as app:
        progress = []
        res = app.invoke(inputs={"n": 3}, on_progress=progress.append)
        assert progress == ["tick 1\n", "tick 1\ntick 2\n", FINAL]
        assert res["ok"] is True and res["outputs"] == {"output_output_1": FINAL}
        assert app.invoke(inputs={"n": 2})["outputs"] == {
            "output_output_1": "tick 1\ntick 2\n"
        }


def test_async_generator_mcp_cancel_closes_generator():
    pytest.importorskip("dash.mcp")
    from fast_dash import mcp as fmcp

    ticks, closed = [], []

    async def long_async_job(n: int = 10) -> str:
        try:
            for i in range(1, n + 1):
                ticks.append(i)
                if i == 3:
                    for rid in list(fmcp._INFLIGHT):
                        fmcp._handle_cancel_notification(
                            {"method": "notifications/cancelled", "params": {"requestId": rid}}
                        )
                await asyncio.sleep(0)
                yield f"tick {i}"
        finally:
            closed.append(True)

    with FastDash(callback_fn=long_async_job, mcp_server=True).mcp_test_client() as app:
        res = app.invoke(inputs={"n": 10}, on_progress=lambda _m: None)
        assert res["ok"] is False and res["cancelled"] is True
        assert ticks == [1, 2, 3] and closed == [True]
        assert fmcp._INFLIGHT == {}

    seen = []
    cancel = threading.Event()

    async def direct_agen():
        try:
            for i in range(10):
                yield i
        finally:
            closed.append("direct")

    def push(frame):
        seen.append(frame)
        if frame == 1:
            cancel.set()

    assert fmcp._drain_cancellable(direct_agen(), push, cancel) is fmcp._CANCELLED
    assert seen == [0, 1] and "direct" in closed


def test_async_def_works_with_chat_run_turn_and_sidecar_run_app():
    async def bot(query):
        await asyncio.sleep(0)
        return f"reply:{query}"

    emitted = []
    out = run_turn(bot, "ping", emit=emitted.append)
    assert out["content"] == "reply:ping"
    assert [f["type"] for f in emitted] == ["content", "complete"]

    async def async_calc(a: int = 1) -> str:
        await asyncio.sleep(0)
        return f"sidecar:{a * 3}"

    sidecar_app = FastDash(
        callback_fn=async_calc, chat=lambda query, ctx=None: (yield "ok")
    )
    assert sidecar_app._sidecar_run_app({"a": 4}) == ["sidecar:12"]


def test_async_def_works_with_dynamic_dash_multi_function_and_steps():
    async def dyn_echo(text: str = "hi") -> str:
        await asyncio.sleep(0)
        return f"dyn:{text}"

    dyn_app = DynamicDash(callback_fn=dyn_echo, output_components=[Text])
    dyn_cb = next(
        cb
        for cb in dyn_app.app.callback_map.values()
        if any(i.get("id") == "dyn-run" for i in cb.get("inputs", []))
    )
    assert dyn_cb["callback"].__wrapped__(
        1,
        ["hi"],
        [],
        [],
        [{"role": "dyn-input", "name": "text", "prop": "value"}],
        [],
        [],
    ) == ["dyn:hi"]

    async def fn_a(x: str = "abc") -> str:
        await asyncio.sleep(0)
        return x.upper()

    def fn_b(n: int = 2) -> int:
        return n + 1

    multi_app = FastDash(callback_fn=[fn_a, fn_b])
    client = multi_app.app.server.test_client()
    key, cb = next(
        (k, cb)
        for k, cb in multi_app.app.callback_map.items()
        if any(i.get("id") == "func0_submit_inputs" for i in cb.get("inputs", []))
        and cb.get("output")
        and "sendNotifications" in k
    )
    outs = cb["output"] if isinstance(cb["output"], (list, tuple)) else [cb["output"]]
    r = client.post(
        "/_dash-update-component",
        json={
            "output": key,
            "outputs": [{"id": o.component_id, "property": o.component_property} for o in outs],
            "inputs": [
                {
                    "id": i["id"],
                    "property": i["property"],
                    "value": 1 if i["id"] == "func0_submit_inputs" else "abc",
                }
                for i in cb["inputs"]
            ],
            "state": [
                {"id": s["id"], "property": s["property"], "value": None}
                for s in cb.get("state", [])
            ],
            "changedPropIds": ["func0_submit_inputs.n_clicks"],
        },
    )
    assert r.status_code == 200 and "ABC" in json.dumps(r.get_json())

    async def step1(word: str = "ok") -> str:
        await asyncio.sleep(0)
        return f"step1:{word}"

    def step2(n: int = 1) -> int:
        return n + 10

    steps_app = FastDash(callback_fn=step1, steps=[step1, step2])
    s_client = steps_app.app.server.test_client()
    s_key, s_cb = next(
        (k, cb)
        for k, cb in steps_app.app.callback_map.items()
        if any(i.get("id") == "step-run-btn" for i in cb.get("inputs", []))
    )
    s_outs = (
        s_cb["output"]
        if isinstance(s_cb["output"], (list, tuple))
        else [s_cb["output"]]
    )
    s_state_vals = {
        "step-current-idx": 0,
        "step-session-id": "sess-async-1",
        "step-completed-set": [],
        "step0_word": "ready",
    }
    sr = s_client.post(
        "/_dash-update-component",
        json={
            "output": s_key,
            "outputs": [
                {"id": o.component_id, "property": o.component_property} for o in s_outs
            ],
            "inputs": [
                {"id": i["id"], "property": i["property"], "value": 1}
                for i in s_cb["inputs"]
            ],
            "state": [
                {
                    "id": s["id"],
                    "property": s["property"],
                    "value": s_state_vals.get(s["id"]),
                }
                for s in s_cb.get("state", [])
            ],
            "changedPropIds": ["step-run-btn.n_clicks"],
        },
    )
    assert sr.status_code == 200 and "step1:ready" in json.dumps(sr.get_json())


def test_drain_generator_reuses_single_background_event_loop_across_runs():
    seen_loops = []
    client_state = {"loop": None}

    async def fetch(step: int) -> str:
        loop = asyncio.get_running_loop()
        seen_loops.append(loop)
        if client_state["loop"] is None:
            client_state["loop"] = loop
        elif client_state["loop"] is not loop or client_state["loop"].is_closed():
            raise RuntimeError("Event loop changed or closed between runs")
        await asyncio.sleep(0)
        return f"ok:{step}"

    assert [_drain_generator(fetch(i)) for i in range(3)] == ["ok:0", "ok:1", "ok:2"]
    assert len({id(lp) for lp in seen_loops}) == 1
    assert not seen_loops[0].is_closed()

    async def call_inside_running_loop():
        return _drain_generator(fetch(3))

    assert asyncio.run(call_inside_running_loop()) == "ok:3"
    assert len({id(lp) for lp in seen_loops}) == 1


def test_drain_generator_reuses_httpx_async_client_across_runs():
    httpx = pytest.importorskip("httpx")
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, text=f"reply-{calls}")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def fetch() -> str:
        return (await client.get("https://example.test/ping")).text

    try:
        assert [_drain_generator(fetch()) for _ in range(3)] == [
            "reply-1",
            "reply-2",
            "reply-3",
        ]
    finally:
        _drain_generator(client.aclose())


def _finishes(fn, seconds=20):
    """Run ``fn`` in a thread so a deadlock fails the test instead of hanging it."""
    out = []

    def target():
        try:
            out.append(fn())
        except BaseException as exc:  # noqa: BLE001 - the outcome is the result
            out.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(seconds)
    assert out, "the call never finished"
    return out[0]


async def _ok() -> str:
    await asyncio.sleep(0)
    return "ok"


def test_sys_exit_in_an_async_callback_reaches_the_caller():
    async def quits():
        raise SystemExit(3)

    assert isinstance(_finishes(lambda: _drain_generator(quits())), SystemExit)
    assert _finishes(lambda: _drain_generator(_ok())) == "ok"


def test_an_async_callback_can_run_another_one():
    async def outer():
        return _drain_generator(_ok())

    assert _finishes(lambda: _drain_generator(outer())) == "ok"


def test_concurrent_first_runs_share_one_event_loop(monkeypatch):
    from fast_dash import utils

    monkeypatch.setattr(utils, "_ASYNC_LOOP", None)
    monkeypatch.setattr(utils, "_ASYNC_LOOP_THREAD", None)

    async def which():
        return id(asyncio.get_running_loop())

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        loops = set(pool.map(lambda _: _drain_generator(which()), range(16)))
    assert len(loops) == 1
