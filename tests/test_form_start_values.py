"""A DynamicDash form starts with the same values for a person and an agent (#529).

A slider sent without a value used to open at the exported component's 10,
whatever its range, while an agent's run of the same untouched form passed
``None``.
"""
import json

import pytest

from fast_dash import DynamicDash, Markdown
from fast_dash.dynamic import _spec_to_component, spec_start_value


def _score(**fields):
    return repr(fields)


def _mcp(app):
    pytest.importorskip("dash.mcp")
    client = app.app.server.test_client()

    def rpc(method, params=None):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        return client.post("/mcp", data=json.dumps(body),
                           headers={"Content-Type": "application/json"}).get_json()

    rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "t", "version": "0"}})

    def call(name, args=None):
        res = rpc("tools/call", {"name": name, "arguments": args or {}})["result"]
        return res["structuredContent"]["result"]
    return call


@pytest.mark.parametrize("spec, expected", [
    ({"name": "a", "type": "Slider", "props": {"min": 0, "max": 10}}, 0),
    ({"name": "a", "type": "Slider", "props": {"min": 50, "max": 200}}, 50),
    ({"name": "a", "type": "Slider"}, 0),
    ({"name": "a", "type": "Slider", "props": {"min": 50, "max": 200}, "value": 75}, 75),
    ({"name": "a", "type": "Slider", "props": {"min": 50, "max": 200, "value": 60}}, 60),
    ({"name": "a", "type": "Slider", "props": {"min": 1, "max": 9}, "value": 0}, 0),
    ({"name": "a", "type": "NumberInput"}, None),
    ({"name": "a", "type": "Text"}, None),
    ({"name": "a", "type": "ColorInput"}, "#1c7ed6"),
    ({"name": "a", "type": "Nope"}, None),
])
def test_the_start_value_of_a_spec(spec, expected):
    assert spec_start_value(spec) == expected


@pytest.mark.parametrize("spec", [
    {"name": "a", "type": "Slider", "props": {"min": 0, "max": 10}},
    {"name": "a", "type": "Slider", "props": {"min": 50, "max": 200}},
    {"name": "a", "type": "Slider", "props": {"min": 50, "max": 200}, "value": 75},
    {"name": "a", "type": "ColorInput"},
    {"name": "a", "type": "NumberInput"},
])
def test_the_page_widget_opens_at_the_start_value(spec):
    comp = _spec_to_component(spec)

    assert getattr(comp, comp.component_property, None) == spec_start_value(spec)


def test_an_untouched_form_runs_with_what_the_page_shows():
    app = DynamicDash(callback_fn=_score, output_components=[Markdown],
                      mcp_server=True)
    call = _mcp(app)
    call("set_form", {"specs": [
        {"name": "rating", "type": "Slider", "props": {"min": 0, "max": 10}},
        {"name": "budget", "type": "Slider", "props": {"min": 50, "max": 200}},
        {"name": "tint", "type": "ColorInput"},
        {"name": "count", "type": "NumberInput"},
    ]})

    described = {i["id"]: i for i in call("describe_app")["inputs"]}
    assert described["rating"]["current_value"] == 0
    assert described["budget"]["current_value"] == 50
    assert described["budget"]["default"] == 50
    assert described["tint"]["current_value"] == "#1c7ed6"
    assert described["count"]["current_value"] is None

    out = call("invoke")
    assert out["ok"] is True
    assert out["outputs"]["dyn-output-0"] == repr(
        {"rating": 0, "budget": 50, "tint": "#1c7ed6", "count": None})
