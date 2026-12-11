"""#427: mcp_auth= guards the /mcp route with a bearer token (or a custom check).

The client half already existed (connect(headers=), doctor --bearer-env); this
is the server half. A refused request must get 401 before any tool runs, on
both backends, and the web UI must stay open.
"""

import asyncio
import json
import threading
import warnings

import pytest
from werkzeug.serving import make_server

from fast_dash import DynamicDash, FastDash, connect
from fast_dash.mcp import (
    MCP_TOKEN_ENV,
    MCPError,
    _bearer_ok,
    check_mcp_auth,
)

INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "t", "version": "0"}}}


def _invoke(rid=2, progress=False):
    params = {"name": "invoke", "arguments": {"inputs": {"text": "x"}}}
    if progress:
        params["_meta"] = {"progressToken": "p1"}
    return {"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": params}


@pytest.fixture(autouse=True)
def _no_env_token(monkeypatch):
    monkeypatch.delenv(MCP_TOKEN_ENV, raising=False)


def _app(calls=None, **kw):
    calls = calls if calls is not None else []

    def echo(text: str = "hi") -> str:
        """Echo."""
        calls.append(text)
        return text
    return FastDash(callback_fn=echo, mcp_server=True, **kw)


def _post(app, body=INIT, headers=None, addr="127.0.0.1"):
    h = {"Accept": "application/json, text/event-stream"}
    h.update(headers or {})
    return app.server.test_client().post(
        "/mcp", data=json.dumps(body), content_type="application/json",
        headers=h, environ_base={"REMOTE_ADDR": addr})


def _exposure(fn):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fn()
    return [str(w.message) for w in caught if "no authentication" in str(w.message)]


# ----- the argument ------------------------------------------------------- #

def test_check_mcp_auth_normal_forms(monkeypatch):
    assert check_mcp_auth(None) is None
    assert check_mcp_auth(False) is None
    assert check_mcp_auth("s3cr3t") == ("s3cr3t",)
    assert check_mcp_auth(["a", "b"]) == ("a", "b")
    fn = lambda request: True  # noqa: E731
    assert check_mcp_auth(fn) is fn
    monkeypatch.setenv(MCP_TOKEN_ENV, " from-env ")
    assert check_mcp_auth(None) == ("from-env",)
    assert check_mcp_auth(False) is None
    monkeypatch.setenv(MCP_TOKEN_ENV, "  ")
    assert check_mcp_auth(None) is None


@pytest.mark.parametrize("bad", ["", "   ", [], ["ok", ""], [1], 42, True])
def test_bad_values_fail_at_construction(bad):
    with pytest.raises(ValueError, match="mcp_auth"):
        _app(mcp_auth=bad)


def test_mcp_auth_without_mcp_server_warns():
    def f(x: int) -> int:
        return x
    with pytest.warns(UserWarning, match="no effect without mcp_server"):
        app = FastDash(callback_fn=f, mcp_auth="t")
    assert app._mcp_auth is None


@pytest.mark.parametrize("header,ok", [
    ("Bearer tok", True),
    ("bearer tok", True),
    ("Bearer  tok ", True),
    ("Bearer other", False),
    ("Bearer tok2", False),
    ("Bearer ", False),
    ("Basic tok", False),
    ("tok", False),
    ("", False),
    (None, False),
])
def test_bearer_header_parsing(header, ok):
    assert _bearer_ok(header, ("tok",)) is ok


# ----- Flask ------------------------------------------------------------- #

def test_flask_refuses_without_token_and_runs_nothing():
    calls = []
    app = _app(calls, mcp_auth="s3cr3t")
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "s3cr3t"}):
        r = _post(app, INIT, headers)
        assert r.status_code == 401, r.data[:200]
        assert r.headers["WWW-Authenticate"].startswith("Bearer")
        assert "Authorization: Bearer" in r.get_json()["error"]["message"]
        r = _post(app, _invoke(), headers)
        assert r.status_code == 401
    # A progress-streamed invoke is answered by an earlier hook: still refused.
    r = _post(app, _invoke(progress=True), {})
    assert r.status_code == 401
    assert calls == []


def test_flask_accepts_each_token_and_web_ui_stays_open():
    app = _app(mcp_auth=["tok-a", "tok-b"])
    for tok in ("tok-a", "tok-b"):
        r = _post(app, INIT, {"Authorization": f"Bearer {tok}"})
        assert r.status_code == 200, r.data[:200]
    assert app.server.test_client().get("/").status_code == 200


def test_get_and_delete_on_mcp_are_guarded_too():
    app = _app(mcp_auth="s3cr3t")
    c = app.server.test_client()
    assert c.get("/mcp", headers={"Accept": "text/event-stream"}).status_code == 401
    assert c.delete("/mcp").status_code == 401


def test_env_token_is_the_default(monkeypatch):
    monkeypatch.setenv(MCP_TOKEN_ENV, "env-tok")
    app = _app()
    assert _post(app).status_code == 401
    assert _post(app, headers={"Authorization": "Bearer env-tok"}).status_code == 200


def test_false_turns_auth_off_even_with_env(monkeypatch):
    monkeypatch.setenv(MCP_TOKEN_ENV, "env-tok")
    app = _app(mcp_auth=False)
    assert _post(app).status_code == 200


def test_callable_check_gets_the_request():
    seen = []

    def check(request):
        seen.append(request.path)
        return request.headers.get("X-Api-Key") == "k1"

    app = _app(mcp_auth=check)
    assert _post(app).status_code == 401
    assert _post(app, headers={"X-Api-Key": "k1"}).status_code == 200
    assert seen and seen[0] == "/mcp"


def test_callable_that_raises_refuses_and_warns():
    def check(request):
        raise RuntimeError("db down")

    app = _app(mcp_auth=check)
    with pytest.warns(UserWarning, match="db down"):
        r = _post(app)
    assert r.status_code == 401


def test_no_exposure_warnings_with_auth(monkeypatch):
    app = _app(mcp_auth="s3cr3t", run_kwargs={"host": "0.0.0.0"})
    monkeypatch.setattr(app.app, "run", lambda **kw: None)
    assert _exposure(app.run) == []
    assert _exposure(lambda: _post(
        app, headers={"Authorization": "Bearer s3cr3t"}, addr="203.0.113.7")) == []


def test_still_warns_without_auth(monkeypatch):
    app = _app(run_kwargs={"host": "0.0.0.0"})
    monkeypatch.setattr(app.app, "run", lambda **kw: None)
    assert len(_exposure(app.run)) == 1


def test_mcp_test_client_sends_the_token_and_takes_headers():
    calls = []
    app = _app(calls, mcp_auth=["tok-a", "tok-b"])
    client = app.mcp_test_client()
    assert client.invoke(inputs={"text": "yo"})["outputs"]
    assert calls == ["yo"]
    with pytest.raises(MCPError, match="401"):
        app.mcp_test_client(headers={"Authorization": "Bearer nope"})
    assert calls == ["yo"]


def test_connect_over_http_with_and_without_token():
    app = _app(mcp_auth="s3cr3t")
    srv = make_server("127.0.0.1", 0, app.app.server, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/mcp"
    try:
        with pytest.raises(MCPError, match="401"):
            connect(url)
        with connect(url, headers={"Authorization": "Bearer s3cr3t"}) as c:
            assert c.invoke(inputs={"text": "hey"})["ok"]
    finally:
        srv.shutdown()


def test_dynamic_dash():
    app = DynamicDash(callback_fn=lambda **kw: "ok", mcp_server=True, mcp_auth="t")
    c = app.app.server.test_client()
    r = c.post("/mcp", data=json.dumps(INIT), content_type="application/json",
               headers={"Accept": "application/json, text/event-stream"})
    assert r.status_code == 401
    assert app.mcp_test_client().describe_app() is not None


def test_chat_app():
    def bot(query):
        yield "hi"
    app = FastDash(callback_fn=bot, chat=True, mcp_server=True, mcp_auth="t")
    assert _post(app).status_code == 401
    assert _post(app, headers={"Authorization": "Bearer t"}).status_code == 200


# ----- FastAPI ------------------------------------------------------------ #

def _asgi(asgi_app, body=INIT, headers=()):
    payload = json.dumps(body).encode()
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": "/mcp", "raw_path": b"/mcp",
        "root_path": "", "query_string": b"",
        "headers": [(b"host", b"testserver"), (b"content-type", b"application/json"),
                    (b"accept", b"application/json, text/event-stream"),
                    (b"content-length", str(len(payload)).encode()),
                    *[(k.encode(), v.encode()) for k, v in headers]],
        "client": ("127.0.0.1", 50000), "server": ("testserver", 80),
    }
    sent, out = False, {"status": None, "headers": {}, "body": b""}

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": payload, "more_body": False}
        await asyncio.sleep(3600)

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]
            out["headers"] = {k.decode(): v.decode() for k, v in message["headers"]}
        elif message["type"] == "http.response.body":
            out["body"] += message.get("body", b"")

    asyncio.run(asyncio.wait_for(asgi_app(scope, receive, send), 30))
    return out


def test_fastapi_backend_refuses_and_accepts():
    pytest.importorskip("fastapi")
    calls = []
    app = _app(calls, backend="fastapi", mcp_auth="s3cr3t")
    r = _asgi(app.server)
    assert r["status"] == 401
    assert r["headers"]["www-authenticate"].startswith("Bearer")
    assert json.loads(r["body"])["error"]["code"] == -32001
    assert _asgi(app.server, _invoke(progress=True))["status"] == 401
    assert calls == []
    ok = _asgi(app.server, headers=[("authorization", "Bearer s3cr3t")])
    assert ok["status"] == 200


def test_fastapi_callable_gets_a_starlette_request():
    pytest.importorskip("fastapi")
    from starlette.requests import Request

    seen = []

    def check(request):
        seen.append(type(request))
        return request.headers.get("x-api-key") == "k1"

    app = _app(backend="fastapi", mcp_auth=check)
    assert _asgi(app.server)["status"] == 401
    assert _asgi(app.server, headers=[("x-api-key", "k1")])["status"] == 200
    assert seen and issubclass(seen[0], Request)


def test_fastapi_mcp_test_client_sends_the_token():
    pytest.importorskip("fastapi")
    app = _app(backend="fastapi", mcp_auth="s3cr3t")
    assert app.mcp_test_client().invoke(inputs={"text": "a"})["ok"]
