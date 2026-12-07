"""Callback return arity vs. output count (#417).

A callback that returned more values than the app has outputs lost the extras
silently, and one that returned fewer left declared outputs unpopulated, with
``ok: true`` over MCP and no error in the UI. Both now fail loudly, and an
unannotated ``return a, b`` warns when the app is built.
"""
import json
import warnings

import pytest

from fast_dash import FastDash
from fast_dash.utils import _check_return_arity


def _built(fn, **kw):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        app = FastDash(callback_fn=fn, **kw)
    return app, [str(x.message) for x in w if "return annotation" in str(x.message)]


def test_matching_arity_passes():
    _check_return_arity(["a", 1], 2)
    _check_return_arity(["a"], 1)


def test_tuple_into_one_output_names_the_annotation_fix():
    with pytest.raises(ValueError, match=r"tuple of 2 values.*1 output.*-> \(str, int\)"):
        _check_return_arity(["a", 1], 1, "analyze")


@pytest.mark.parametrize("n", [1, 3])
def test_wrong_count_for_multi_output_raises(n):
    with pytest.raises(ValueError, match=rf"returned {n} value\(s\), but the app has 2 outputs"):
        _check_return_arity(list(range(n)), 2)


def test_unannotated_tuple_return_warns_at_construction():
    def analyze(text: str = "hello"):
        return text.upper(), len(text)

    _, msgs = _built(analyze)
    assert len(msgs) == 1 and "`analyze` returns 2 values" in msgs[0]


@pytest.mark.parametrize("src", ["annotated", "variable", "single", "outputs"])
def test_no_warning_without_a_literal_tuple_return(src):
    def annotated(text: str = "hi") -> (str, int):
        return text.upper(), len(text)

    def variable(text: str = "hi"):
        result = text.upper()
        return result

    def single(text: str = "hi"):
        return text.upper()

    fn = {"annotated": annotated, "variable": variable,
          "single": single, "outputs": annotated}[src]
    kw = {"outputs": ["Text", "Text"]} if src == "outputs" else {}
    _, msgs = _built(fn, **kw)
    assert msgs == []


def _invoke(fn):
    pytest.importorskip("dash.mcp")
    app, _ = _built(fn, mcp_server=True)
    return app.mcp_test_client().invoke(inputs={"text": "hi"})


def test_mcp_invoke_reports_surplus_values():
    def analyze(text: str = "hi"):
        return text.upper(), len(text)

    r = _invoke(analyze)
    assert r["ok"] is False and "tuple of 2 values" in r["error"]


def test_mcp_invoke_reports_missing_values():
    def too_few(text: str = "hi") -> (str, str):
        return text.upper()

    r = _invoke(too_few)
    assert r["ok"] is False and "returned 1 value(s), but the app has 2 outputs" in r["error"]


def test_mcp_invoke_matching_arity_still_works():
    def ok(text: str = "hi") -> (str, int):
        return text.upper(), len(text)

    r = _invoke(ok)
    assert r["ok"] is True
    assert r["outputs"] == {"output_output_1": "HI", "output_output_2": 2}


def test_a_list_is_still_one_value():
    def lst(text: str = "hi"):
        return [text, 1]

    r = _invoke(lst)
    assert r["ok"] is True and r["outputs"] == {"output_output_1": ["hi", 1]}


def test_ui_run_shows_the_error_instead_of_dropping_values():
    def dashboard() -> (str, str):
        """Parameterless, so the page load runs it."""
        return "only one"

    app, _ = _built(dashboard)
    client = app.app.server.test_client()
    key, proc = next(
        (k, cb) for k, cb in app.app.callback_map.items()
        if any(i.get("id") == "submit_inputs" for i in cb.get("inputs", []))
        and any(i.get("id") == "reset_inputs" for i in cb.get("inputs", []))
    )
    outs = proc["output"] if isinstance(proc["output"], (list, tuple)) else [proc["output"]]
    payload = {
        "output": key,
        "outputs": [{"id": o.component_id, "property": o.component_property} for o in outs],
        "inputs": [{"id": i["id"], "property": i["property"], "value": None}
                   for i in proc["inputs"]],
        "state": [{"id": s["id"], "property": s["property"], "value": None}
                  for s in proc.get("state", [])],
        "changedPropIds": [],
    }
    r = client.post("/_dash-update-component", data=json.dumps(payload),
                    headers={"Content-Type": "application/json"})
    rendered = json.dumps((r.get_json() or {}).get("response", {}))
    assert "returned 1 value(s), but the app has 2 outputs" in rendered
