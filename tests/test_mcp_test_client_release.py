"""#457: closing an app's last mcp_test_client() releases its MCP surface, so
each pytest test can build its own MCP-enabled app."""

import pytest

from fast_dash import DynamicDash, FastDash
import fast_dash.mcp as fd_mcp
from fast_dash.mcp import MCPError


def plot_bars(n: int = 5, color: str = "#1c7ed6") -> int:
    return n


def _app(**kw):
    return FastDash(callback_fn=plot_bars, mcp_server=True, **kw)


def test_close_lets_the_next_app_mount():
    client = _app().mcp_test_client()
    assert client.invoke(inputs={"n": 3})["ok"] is True
    client.close()
    client.close()  # safe twice

    client = _app().mcp_test_client()
    assert list(client.invoke(inputs={"n": 12})["outputs"].values()) == [12]
    client.close()


def test_with_block_releases():
    with _app().mcp_test_client() as client:
        assert [i["id"] for i in client.describe_app()["inputs"]] == ["n", "color"]
    with _app().mcp_test_client() as client:
        assert client.invoke(inputs={"n": 7})["ok"] is True


def test_open_client_still_blocks_a_second_app():
    client = _app().mcp_test_client()
    with pytest.raises(RuntimeError, match="already enabled.*mcp_test_client"):
        _app()
    client.close()


def test_last_open_client_releases_not_the_first():
    app = _app()
    a, b = app.mcp_test_client(), app.mcp_test_client()
    a.close()
    assert b.invoke(inputs={"n": 2})["ok"] is True
    with pytest.raises(RuntimeError, match="already enabled"):
        _app()
    b.close()
    _app().mcp_test_client().close()


def test_released_app_refuses_a_new_client():
    app = _app()
    app.mcp_test_client().close()
    with pytest.raises(RuntimeError, match="released"):
        app.mcp_test_client()


def test_refused_client_does_not_release_the_app():
    app = _app(mcp_auth="tok")
    with pytest.raises(MCPError):
        app.mcp_test_client(headers={"Authorization": "Bearer wrong"})
    with app.mcp_test_client() as client:
        assert client.invoke(inputs={"n": 4})["ok"] is True


def test_release_removes_only_this_apps_tools():
    from dash.mcp import mcp_enabled
    from dash.mcp._decorator import MCP_DECORATED_FUNCTIONS as registry

    @mcp_enabled(name="user_tool_457")
    def user_tool_457() -> int:
        return 1

    client = _app().mcp_test_client()
    assert "invoke" in registry
    client.close()
    assert "invoke" not in registry and "set_input" not in registry
    assert "user_tool_457" in registry
    assert fd_mcp._mcp_owner is None
    registry.pop("user_tool_457", None)


def test_dynamic_dash_releases_too():
    with DynamicDash(callback_fn=plot_bars, mcp_server=True).mcp_test_client() as c:
        assert c.describe_app().get("ok") is not False
    _app().mcp_test_client().close()
