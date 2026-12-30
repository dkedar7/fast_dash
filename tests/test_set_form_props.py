"""set_form rejects prop names the widget doesn't have (#405)."""

import json
import warnings

import pytest
from dash import no_update

from fast_dash import DynamicDash, Markdown, render_spec
from fast_dash.dynamic import COMPONENT_REGISTRY, _spec_to_component

pytest.importorskip("dash.mcp")


def _mcp(app):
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


@pytest.fixture
def call():
    def score(**kw):
        return "ok"
    return _mcp(DynamicDash(callback_fn=score, output_components=[Markdown], mcp_server=True))


def test_misspelled_prop_is_rejected_with_a_hint(call):
    res = call("set_form", {"specs": [{"name": "rating", "type": "Slider",
                                       "props": {"minimum": 0, "maximum": 10}}]})
    assert res["ok"] is False
    err = res["error"]
    assert "Unknown prop(s) ['minimum', 'maximum']" in err
    assert "'Slider' on field 'rating'" in err
    assert "did you mean 'min'?" in err and "did you mean 'max'?" in err
    assert "Allowed: [" in err and "'step'" in err


def test_a_rejected_form_changes_nothing(call):
    assert call("set_form", {"specs": [{"name": "ok", "type": "Slider",
                                        "props": {"min": 0, "max": 10}}]})["ok"]
    res = call("set_form", {"specs": [
        {"name": "fine", "type": "NumberInput"},
        {"name": "rating", "type": "Slider", "props": {"minimum": 0}},
    ]})
    assert res["ok"] is False
    ids = [i["id"] for i in call("describe_app")["inputs"]]
    assert ids == ["ok"]                                  # the old form stands
    assert call("set_input", {"component_id": "ok", "value": 9999})["ok"] is False


def test_real_props_still_work_and_enforce_bounds(call):
    res = call("set_form", {"specs": [
        {"name": "rating", "type": "Slider", "props": {"min": 0, "max": 10, "step": 1}},
        {"name": "pick", "type": "Select", "props": {"data": ["a", "b"], "data-test": "x"}},
        {"name": "note", "type": "Markdown", "props": {"children": "hi"}},
    ]})
    assert res == {"ok": True, "count": 2, "display_only": 1}
    out = call("set_input", {"component_id": "rating", "value": 9999})
    assert out["ok"] is False and "maximum 10" in out["error"]


@pytest.mark.parametrize("props, needle", [
    ({"id": "x"}, "'id' is set by Fast Dash"),
    ({"component_property": "min"}, "Unknown prop(s) ['component_property']"),
    ({"aria-label": "x"}, "Unknown prop(s) ['aria-label']"),   # dcc.Slider takes no wildcards
])
def test_reserved_and_non_props_are_rejected(props, needle):
    with pytest.raises(ValueError) as e:
        _spec_to_component({"name": "s", "type": "Slider", "props": props})
    assert needle in str(e.value)


def test_props_must_be_an_object():
    with pytest.raises(TypeError, match="must be an object"):
        _spec_to_component({"name": "s", "type": "Slider", "props": [["min", 0]]})


def test_every_registered_type_has_a_prop_vocabulary():
    for type_, factory in COMPONENT_REGISTRY.items():
        assert getattr(factory, "_prop_names", None), type_
        prop = factory.component_property
        _spec_to_component({"name": "x", "type": type_, "props": {prop: None}})


def test_resolver_form_with_a_bad_prop_warns_instead_of_failing_silently():
    with pytest.raises(ValueError, match="minimum"):
        render_spec([{"name": "s", "type": "Slider", "props": {"minimum": 0}}])

    app = DynamicDash(
        callback_fn=lambda **kw: "ok", output_components=[Markdown],
        parent_control={"name": "k", "type": "Select", "props": {"data": ["a"]}},
        spec_resolver=lambda v: [{"name": "s", "type": "Slider", "props": {"minimum": 0}}],
    )
    cb = next(v for k, v in app.app.callback_map.items() if "dyn-form.children" in k
              and "parent" in json.dumps(v.get("inputs", [])))
    fn = cb["callback"].__wrapped__
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        assert fn("a") is no_update                     # the current form stands
    assert any("can't be built" in str(x.message) and "minimum" in str(x.message) for x in w)


# --- #411: list_component_types says how to use each type ------------------ #

def test_list_component_types_gives_common_props(call):
    out = call("list_component_types")
    assert "Slider" in out["types"] and out["display_only"] == ["Markdown"]   # unchanged
    assert out["common_props"]["Slider"] == ["min", "max", "step", "marks"]
    assert "data" in out["common_props"]["Select"]
    assert set(out["common_props"]) == set(out["types"])


def test_one_type_in_full(call):
    out = call("list_component_types", {"component_type": "Slider"})
    assert out["type"] == "Slider" and out["value_prop"] == "value"
    assert out["enforced_props"] == ["min", "max"] and out["display_only"] is False
    assert {"min", "max", "step", "marks"} <= set(out["allowed_props"])
    assert "id" not in out["allowed_props"]
    assert call("list_component_types", {"component_type": "Select"})["enforced_props"] == ["data"]
    assert call("list_component_types", {"component_type": "Markdown"})["display_only"] is True
    bad = call("list_component_types", {"component_type": "Slidr"})
    assert bad["ok"] is False and "Allowed:" in bad["error"]


def test_a_spec_built_from_the_advertised_props_is_accepted(call):
    lct = call("list_component_types")
    specs = []
    for t in lct["types"]:
        info = call("list_component_types", {"component_type": t})
        assert set(info["common_props"]) <= set(info["allowed_props"]), t
        # Every allowed prop name passes set_form's check (values aside).
        _spec_to_component({"name": "x", "type": t,
                            "props": {p: None for p in info["allowed_props"] if "*" not in p}})
        specs.append({"name": f"f_{t}", "type": t})
    specs[[s["type"] for s in specs].index("Slider")]["props"] = {"min": 0, "max": 10}
    assert call("set_form", {"specs": specs})["ok"] is True
