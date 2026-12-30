"""#436: connect() / mcp_test_client() read the native dash:// resources."""

import threading

import pytest
from werkzeug.serving import make_server

from fast_dash import DynamicDash, FastDash, connect
from fast_dash.mcp import MCP_TOKEN_ENV, MCPError


@pytest.fixture(autouse=True)
def _no_env_token(monkeypatch):
    monkeypatch.delenv(MCP_TOKEN_ENV, raising=False)


def bars(n: int = 3, color: str = "#ff0000") -> int:
    """Double n."""
    return n * 2


def _check_surface(app):
    assert app.resources == ["dash://layout", "dash://components"]

    comps = app.components()
    assert isinstance(comps, list)
    by_id = {c["id"]: c["type"] for c in comps}
    assert "n" in by_id and "color" in by_id
    assert comps == app.read_resource("dash://components")

    tree = app.layout()
    assert isinstance(tree, dict) and "props" in tree
    assert tree == app.read_resource("dash://layout")

    with pytest.raises(MCPError, match=r"no resource 'dash://nope'.*dash://layout"):
        app.read_resource("dash://nope")
    # The tool surface is unchanged next to it.
    assert app.invoke(inputs={"n": 4})["outputs"] == {"output_output_1": 8}


def test_mcp_test_client_reads_resources():
    _check_surface(FastDash(callback_fn=bars, mcp_server=True).mcp_test_client())


def test_connect_reads_resources_over_http():
    app = FastDash(callback_fn=bars, mcp_server=True, mcp_auth="tok")
    srv = make_server("127.0.0.1", 0, app.app.server, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_port}/mcp"
        with connect(url, headers={"Authorization": "Bearer tok"}) as client:
            _check_surface(client)
    finally:
        srv.shutdown()


def test_resources_are_listed_once():
    client = FastDash(callback_fn=bars, mcp_server=True).mcp_test_client()
    calls = []
    real = client._rpc
    client._rpc = lambda method, *a, **k: (calls.append(method), real(method, *a, **k))[1]
    client.resources
    client.resources
    assert calls.count("resources/list") == 1


def test_fastapi_backend():
    pytest.importorskip("fastapi")
    _check_surface(FastDash(callback_fn=bars, mcp_server=True, backend="fastapi")
                   .mcp_test_client())


def test_dynamic_dash_components_follow_the_form():
    app = DynamicDash(callback_fn=lambda **kw: "ok", mcp_server=True)
    client = app.mcp_test_client()
    assert isinstance(client.components(), list)
    assert "dash://layout" in client.resources


def test_non_json_and_binary_parts():
    client = FastDash(callback_fn=bars, mcp_server=True).mcp_test_client()
    client._rpc = lambda method, params=None, **k: {"contents": [
        {"uri": "x://a", "mimeType": "text/plain", "text": "hello"},
        {"uri": "x://a", "mimeType": "image/png", "blob": "iVBORw=="},
    ]}
    text, blob = client.read_resource("x://a")
    assert text == "hello" and blob.startswith(b"\x89PNG")
    client._rpc = lambda method, params=None, **k: {"contents": []}
    with pytest.raises(MCPError, match="empty"):
        client.read_resource("x://a")
