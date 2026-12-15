"""#439: set_form's spec shape is discoverable in-protocol."""

import jsonschema
import pytest

from fast_dash import DynamicDash, Graph, Markdown
from fast_dash.dynamic import COMPONENT_REGISTRY
from fast_dash.mcp import _SPEC_KEYS, _SPEC_KEYS_INFO, MCP_TOKEN_ENV


@pytest.fixture(autouse=True)
def _no_env_token(monkeypatch):
    monkeypatch.delenv(MCP_TOKEN_ENV, raising=False)


def score(value: int = 5, label: str = "x") -> str:
    return f"{label}: {value * 2}"


@pytest.fixture
def client():
    app = DynamicDash(callback_fn=score, output_components=[Graph, Markdown],
                      mcp_server=True)
    return app.mcp_test_client()


def _set_form_tool(client):
    tools = client._rpc("tools/list")["tools"]
    return next(t for t in tools if t["name"] == "set_form")


def test_input_schema_describes_spec_items(client):
    schema = _set_form_tool(client)["inputSchema"]
    items = schema["properties"]["specs"]["items"]
    assert items["required"] == ["name", "type"]
    assert set(items["properties"]) == _SPEC_KEYS | {"default"}
    assert items["additionalProperties"] is False
    assert items["properties"]["type"]["enum"] == sorted(COMPONENT_REGISTRY)
    # Inline: no $ref that would have to resolve against a nested $defs.
    assert "$ref" not in str(schema) and "$defs" not in str(schema)
    jsonschema.Draft202012Validator.check_schema(schema)


def test_schema_accepts_what_set_form_accepts(client):
    schema = _set_form_tool(client)["inputSchema"]
    good = {"specs": [{"name": "level", "type": "Slider",
                       "props": {"min": 0, "max": 10}}]}
    jsonschema.validate(good, schema)
    assert client.call("set_form", **good)["ok"]

    # The issue's first-try guess: rejected by the schema and by the tool alike.
    bad = {"specs": [{"id": "c", "component_type": "Slider"}]}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)
    assert not client.call("set_form", **bad)["ok"]


def test_description_names_the_keys(client):
    desc = _set_form_tool(client)["description"]
    assert '"name"' in desc and '"type"' in desc and '"props"' in desc


def test_list_component_types_reports_spec_keys(client):
    keys = client.call("list_component_types")["spec_keys"]
    assert keys == _SPEC_KEYS_INFO
    assert set(keys["required"]) | set(keys["optional"]) == _SPEC_KEYS
    # Its example is a spec set_form takes as-is.
    assert client.call("set_form", specs=[keys["example"]])["ok"]


def test_specs_still_a_plain_list_at_runtime(client):
    out = client.call("set_form", specs="not a list")
    assert out == {"ok": False, "error": "specs must be a list of dicts"}
