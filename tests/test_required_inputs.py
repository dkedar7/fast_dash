"""#463: an empty required input is named before the callback runs.

A parameter with no default (and a hint that doesn't allow None) used to reach
the callback as None once a browser had opened the page -- MCP ``invoke``
stopped refusing it, and the UI's Run showed an error from inside the user's
code ("'NoneType' object has no attribute 'copy'") or a wrong result
("Hello, None!"). Both surfaces now say which input is required.
"""
from __future__ import annotations

import json
from typing import Optional, Union

import pandas as pd
import pytest

from fast_dash import FastDash
from fast_dash.utils import MissingInputError, _check_required_inputs


# --- the shared check -------------------------------------------------------- #

def test_names_each_empty_required_input():
    def f(first_name: str, age: int, k: int = 2):
        pass
    with pytest.raises(MissingInputError, match=r"^First Name is required\.$"):
        _check_required_inputs(f, [None, 3, None])
    with pytest.raises(MissingInputError, match=r"^First Name and Age are required\.$"):
        _check_required_inputs(f, [None, None, 2])


def test_three_missing_use_a_list():
    def f(a: int, b: int, c: int):
        pass
    with pytest.raises(MissingInputError, match=r"^A, B and C are required\.$"):
        _check_required_inputs(f, [None, None, None])


def test_none_allowed_by_hint_default_or_varargs():
    # `from __future__ import annotations` makes these strings: still resolved.
    def f(a: Optional[int], b: int | None, c: Union[str, None], d: int = None, *rest):
        pass
    _check_required_inputs(f, [None, None, None, None, None])


def test_zero_and_empty_string_are_values():
    def f(a: int, b: str):
        pass
    _check_required_inputs(f, [0, ""])


def test_label_comes_from_the_component_without_its_prefix():
    class Comp:
        label_ = None
        id = "func1_user_name"

    def f(user_name: str):
        pass
    with pytest.raises(MissingInputError, match=r"^User Name is required\.$"):
        _check_required_inputs(f, [None], [Comp()], prefix="func1_")


# --- UI Run ------------------------------------------------------------------ #

def _run(app, submit_id, values=None, trigger="n_clicks"):
    """POST the Run callback with every input/state None except ``values``."""
    values = values or {}
    client = app.app.server.test_client()
    key, cb = next(
        (k, cb) for k, cb in app.app.callback_map.items()
        if any(i.get("id") == submit_id for i in cb.get("inputs", []))
        and cb.get("output") and "sendNotifications" in k
    )
    outs = cb["output"] if isinstance(cb["output"], (list, tuple)) else [cb["output"]]

    def val(i):
        if i["id"] == submit_id:
            return 1
        return values.get(i["id"])

    payload = {
        "output": key,
        "outputs": [{"id": o.component_id, "property": o.component_property} for o in outs],
        "inputs": [{"id": i["id"], "property": i["property"], "value": val(i)}
                   for i in cb["inputs"]],
        "state": [{"id": s["id"], "property": s["property"], "value": val(s)}
                  for s in cb.get("state", [])],
        "changedPropIds": [f"{submit_id}.{trigger}"],
    }
    r = client.post("/_dash-update-component", data=json.dumps(payload),
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 200, r.data
    return json.dumps((r.get_json() or {}).get("response", {}))


def test_ui_run_names_the_missing_input_and_skips_the_callback():
    calls = []

    def doubler(req: int, k: int = 2) -> str:
        calls.append(req)
        return f"{req * k}"

    rendered = _run(FastDash(callback_fn=doubler), "submit_inputs", {"k": 2})
    assert "Req is required." in rendered and "Missing input" in rendered
    assert "NoneType" not in rendered and calls == []


def test_ui_run_with_a_value_still_runs():
    def doubler(req: int, k: int = 2) -> str:
        return f"{req * k}"
    rendered = _run(FastDash(callback_fn=doubler), "submit_inputs", {"req": 4, "k": 2})
    assert "8" in rendered and "required" not in rendered


def test_ui_run_lets_optional_inputs_through():
    def f(note: Optional[str]) -> str:
        return f"note={note}"
    rendered = _run(FastDash(callback_fn=f), "submit_inputs")
    assert "note=None" in rendered and "required" not in rendered


def test_ui_run_dataframe_input_without_a_file():
    def spending(statement: pd.DataFrame) -> str:
        return str(len(statement.copy()))

    app = FastDash(callback_fn=spending)
    assert app.input_tags == ["DataFrame"]
    rendered = _run(app, "submit_inputs")
    assert "Statement is required." in rendered
    assert "has no attribute" not in rendered


def test_tabbed_app_no_longer_greets_none():
    def greet(name: str) -> str:
        return f"Hello, {name}!"

    def add(a: int, b: int) -> int:
        return a + b

    app = FastDash(callback_fn=[greet, add])
    rendered = _run(app, "func0_submit_inputs")
    assert "Name is required." in rendered and "Hello, None" not in rendered
    rendered = _run(app, "func1_submit_inputs", {"func1_a": 1})
    assert "B is required." in rendered


def test_steps_app_names_the_missing_input():
    def load(rows: int) -> int:
        return rows

    def double(n: int = 1) -> int:
        return n * 2

    app = FastDash(steps=[load, double])
    rendered = _run(app, "step-run-btn",
                    {"step-current-idx": 0, "step-session-id": "s1",
                     "step-completed-set": []})
    assert "Rows is required." in rendered and "Missing input" in rendered


# --- MCP invoke -------------------------------------------------------------- #

def test_invoke_refuses_none_like_a_missing_key():
    pytest.importorskip("dash.mcp")
    from tests.test_mcp_contract_accuracy import _mcp

    def f(req: int, k: int = 2) -> str:
        return f"{req * k}"

    call = _mcp(FastDash(callback_fn=f, mcp_server=True))
    before = call("invoke", {"inputs": {"k": 3}})
    assert before["ok"] is False and before["missing"] == ["req"]
    # A browser that opened the page mirrors the empty field as None.
    after = call("invoke", {"inputs": {"req": None, "k": 3}})
    assert after["ok"] is False and after["missing"] == ["req"]
    assert call("invoke", {"inputs": {"req": 2}})["outputs"] == {
        "output_output_1": "6"}


def test_invoke_passes_none_to_an_optional_hint():
    pytest.importorskip("dash.mcp")
    from tests.test_mcp_contract_accuracy import _mcp

    def f(note: Optional[str]) -> str:
        return f"note={note}"

    call = _mcp(FastDash(callback_fn=f, mcp_server=True))
    out = call("invoke", {"inputs": {"note": None}})
    assert out["ok"] is True and out["outputs"] == {"output_output_1": "note=None"}


# --- update_live: one visitor's result is not shown to the next (#510) ------- #

def _post_live(app, changed_id, values):
    client = app.app.server.test_client()
    key, cb = next(
        (k, cb) for k, cb in app.app.callback_map.items()
        if any(i.get("id") == changed_id for i in cb.get("inputs", []))
        and cb.get("output") and "sendNotifications" in k
    )
    outs = cb["output"] if isinstance(cb["output"], (list, tuple)) else [cb["output"]]
    payload = {
        "output": key,
        "outputs": [{"id": o.component_id, "property": o.component_property} for o in outs],
        "inputs": [{"id": i["id"], "property": i["property"], "value": values.get(i["id"], None if i["id"] == changed_id else 0)}
                   for i in cb["inputs"]],
        "state": [{"id": s["id"], "property": s["property"], "value": values.get(s["id"])}
                  for s in cb.get("state", [])],
        "changedPropIds": [f"{changed_id}.value"],
    }
    r = client.post("/_dash-update-component", data=json.dumps(payload),
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 200, r.data
    return json.dumps((r.get_json() or {}).get("response", {}))


def test_update_live_does_not_show_the_last_result_to_a_new_visitor():
    def lookup(email: str) -> str:
        return f"Private record for {email}"

    app = FastDash(callback_fn=lookup, update_live=True)
    first = _post_live(app, "email", {"email": "alice@example.com"})
    assert "alice@example.com" in first
    second = _post_live(app, "email", {"email": None})
    assert "alice@example.com" not in second


@pytest.mark.parametrize("tabbed", [False, True])
def test_shared_state_never_reaches_a_new_visitor(tabbed):
    def lookup(email: str) -> str:
        return f"Private record for {email}"

    def other(x: str = "a") -> str:
        return x

    app = FastDash([lookup, other], update_live=True) if tabbed else FastDash(
        callback_fn=lookup, update_live=True)
    store = app.func_data[0] if tabbed else app.__dict__
    shared = {k: store[k] for k in ("output_state", "output_state_default")}
    field = "func0_email" if tabbed else "email"
    assert "alice@example.com" in _post_live(app, field, {field: "alice@example.com"})
    assert "alice@example.com" not in _post_live(app, field, {field: None})
    assert store["output_state_default"] == shared["output_state_default"]
    # What a run stores is a copy: changing it can't reach the defaults.
    assert store["output_state"] is not store["output_state_default"]
