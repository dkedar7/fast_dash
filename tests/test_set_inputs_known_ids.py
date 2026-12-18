"""#449: set_inputs names the valid ids on an unknown one, like its siblings."""

import pytest

from fast_dash import FastDash
from fast_dash.mcp import MCP_TOKEN_ENV


@pytest.fixture(autouse=True)
def _no_env_token(monkeypatch):
    monkeypatch.delenv(MCP_TOKEN_ENV, raising=False)


def greet(name: str = "world", times: int = 1) -> str:
    return " ".join([f"Hello, {name}!"] * times)


@pytest.fixture
def client():
    return FastDash(callback_fn=greet, mcp_server=True).mcp_test_client()


def test_all_three_input_tools_name_known_ids(client):
    for out in (client.set_input("tims", 3),
                client.invoke(inputs={"tims": 3}),
                client.set_inputs({"tims": 3})):
        assert out["ok"] is False
        assert out["known_ids"] == ["name", "times"]


def test_set_inputs_shape_and_atomicity(client):
    out = client.set_inputs({"name": "Ada", "tims": 3})
    assert out == {"ok": False, "applied": {}, "errors": {"tims": "unknown id"},
                   "known_ids": ["name", "times"]}
    assert client.describe_app()["inputs"][0]["current_value"] == "world"


def test_no_known_ids_when_every_id_is_valid(client):
    assert "known_ids" not in client.set_inputs({"name": "Ada", "times": 2})
