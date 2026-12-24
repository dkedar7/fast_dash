"""Required input validation after the browser initializes its fields (#463)."""
import json
from typing import Optional

import pytest

from fast_dash import FastDash


def _post_callback(app, key, values, changed=()):
    callback = app.app.callback_map[key]
    outputs = callback["output"]
    if isinstance(outputs, (list, tuple)):
        outputs = [{"id": o.component_id, "property": o.component_property}
                   for o in outputs]
    else:
        outputs = {"id": outputs.component_id, "property": outputs.component_property}

    def fields(kind):
        return [{**field, "value": values.get(field["id"])}
                for field in callback.get(kind, [])]

    response = app.app.server.test_client().post("/_dash-update-component", json={
        "output": key,
        "outputs": outputs,
        "inputs": fields("inputs"),
        "state": fields("state"),
        "changedPropIds": list(changed),
    })
    assert response.status_code == 200, response.data
    return response.get_json()["response"]


def _run(app, **values):
    key = next(k for k, cb in app.app.callback_map.items()
               if {"submit_inputs", "reset_inputs"} <=
               {i["id"] for i in cb.get("inputs", [])})
    return _post_callback(app, key, {"submit_inputs": 1, **values},
                          ["submit_inputs.n_clicks"])


def test_mcp_run_rejects_missing_input_after_browser_mirror():
    pytest.importorskip("dash.mcp")
    calls = []

    def f(req: int, scale: int = 2) -> str:
        calls.append(req)
        return str(req)

    app = FastDash(callback_fn=f, mcp_server=True)
    client = app.mcp_test_client()
    assert client.invoke()["missing"] == ["req"]

    # An initial browser callback stores an explicit None, not a missing key.
    _post_callback(app, "_mcp_mirror_store.data", {"req": None, "scale": 2})
    assert app._mcp_state.inputs["req"] is None
    result = client.invoke(inputs={"scale": 3})
    assert result["ok"] is False
    assert result["missing"] == ["req"]
    assert calls == []

    result = client.invoke(inputs={"req": 0})
    assert result["ok"] is True
    assert calls == [0]


def test_ui_run_rejects_blank_required_input():
    calls = []

    def f(req: int, scale: int = 2) -> str:
        calls.append(req)
        return str(req)

    app = FastDash(callback_fn=f)
    result = _run(app, req=None, scale=2)
    assert "Missing required input(s): req" in json.dumps(result)
    assert calls == []

    result = _run(app, req=0, scale=2)
    assert result["output_output_1"]["children"] == "0"
    assert calls == [0]


@pytest.mark.parametrize("annotation", [Optional[int], int | None])
def test_explicit_nullable_input_accepts_none(annotation):
    pytest.importorskip("dash.mcp")
    calls = []

    def f(req: annotation) -> str:
        calls.append(req)
        return str(req)

    app = FastDash(callback_fn=f, mcp_server=True)
    client = app.mcp_test_client()
    assert client.invoke()["missing"] == ["req"]
    _post_callback(app, "_mcp_mirror_store.data", {"req": None})
    assert client.invoke()["ok"] is True
    _run(app, req=None)
    assert calls == [None, None]


def test_falsy_values_and_defaulted_parameters_remain_valid():
    pytest.importorskip("dash.mcp")
    calls = []

    def f(count: int, flag: bool, text: str, opt: Optional[int] = None) -> str:
        calls.append((count, flag, text, opt))
        return "ok"

    app = FastDash(callback_fn=f, mcp_server=True)
    client = app.mcp_test_client()
    _post_callback(app, "_mcp_mirror_store.data", {"count": None, "flag": False,
                                                   "text": None, "opt": None})
    assert client.invoke()["missing"] == ["count", "text"]
    assert calls == []

    values = {"count": 0, "flag": False, "text": ""}
    assert client.invoke(inputs=values)["ok"] is True
    _run(app, **values)
    assert calls == [(0, False, "", None), (0, False, "", None)]


def test_clearing_required_input_refuses_run_but_not_set_input():
    pytest.importorskip("dash.mcp")
    calls = []

    def f(req: int) -> str:
        calls.append(req)
        return str(req)

    app = FastDash(callback_fn=f, mcp_server=True)
    client = app.mcp_test_client()
    assert client.invoke(inputs={"req": 3})["ok"] is True
    assert client.set_input(component_id="req", value=None)["ok"] is True
    assert client.invoke()["missing"] == ["req"]
    assert client.invoke(inputs={"req": None})["missing"] == ["req"]
    assert calls == [3]
