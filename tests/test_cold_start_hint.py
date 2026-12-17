"""#446: a cold DynamicDash tells an agent, in-protocol, to call set_form."""

import pytest

from fast_dash import DynamicDash, FastDash, Markdown
from fast_dash.mcp import MCP_TOKEN_ENV


@pytest.fixture(autouse=True)
def _no_env_token(monkeypatch):
    monkeypatch.delenv(MCP_TOKEN_ENV, raising=False)


def f(x: int = 1) -> str:
    return str(x)


def _client(**kw):
    return DynamicDash(callback_fn=f, output_components=[Markdown],
                       mcp_server=True, **kw).mcp_test_client()


def test_cold_start_says_call_set_form():
    c = _client()
    d = c.describe_app()
    assert d["inputs"] == []
    assert "set_form" in d["next_step"] and "list_component_types" in d["next_step"]
    assert "placeholder" not in d


def test_placeholder_reaches_the_agent():
    d = _client(placeholder="Ask the agent to build a form.").describe_app()
    assert d["placeholder"] == "Ask the agent to build a form."
    assert "set_form" in d["next_step"]


def test_hint_goes_once_a_form_exists():
    c = _client(placeholder="hint")
    assert c.set_form(specs=[{"name": "x", "type": "Slider"}])["ok"]
    d = c.describe_app()
    assert [i["id"] for i in d["inputs"]] == ["x"]
    assert "next_step" not in d and "placeholder" not in d


def test_display_only_form_still_needs_inputs():
    c = _client()
    assert c.set_form(specs=[{"name": "note", "type": "Markdown",
                              "value": "Pick a dataset first."}])["ok"]
    d = c.describe_app()
    assert d["inputs"] == [] and "set_form" in d["next_step"]
    assert d["placeholder"] == "Pick a dataset first."


def test_initial_specs_app_has_no_hint():
    d = _client(initial_specs=[{"name": "x", "type": "Slider"}]).describe_app()
    assert "next_step" not in d


def test_static_app_unchanged():
    d = FastDash(callback_fn=f, mcp_server=True).mcp_test_client().describe_app()
    assert "next_step" not in d and "placeholder" not in d
