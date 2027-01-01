"""#479: a ``depends_on`` resolver gets a ``pd.DataFrame`` parent parsed.

The callback got the uploaded CSV as a DataFrame (0.7.48), but the resolver
still got the raw ``data:text/csv;base64,...`` string, so ``df.columns``
raised, the error was swallowed, and the dropdown stayed empty -- in the
browser and over MCP. A resolver that raises now logs why.
"""
import json
import logging

import dash
import pandas as pd
import pytest

from fast_dash import FastDash, depends_on
from fast_dash.utils import _df_to_csv_uri

CSV = _df_to_csv_uri(pd.DataFrame({"city": ["A", "B"], "sales": [1, 2]}))
seen = []


def columns(df):
    seen.append(type(df).__name__)
    return list(df.columns)


def pick(df: pd.DataFrame, col: str = depends_on("df", columns)) -> str:
    return str(col)


def _cascade(app):
    key, cb = next((k, cb) for k, cb in app.app.callback_map.items()
                   if "col.data" in k)
    return key, cb


def test_ui_cascade_offers_the_uploaded_columns():
    app = FastDash(callback_fn=pick)
    key, cb = _cascade(app)
    client = app.app.server.test_client()
    outs = cb["output"] if isinstance(cb["output"], list) else [cb["output"]]
    payload = {
        "output": key,
        "outputs": [{"id": o.component_id, "property": o.component_property} for o in outs],
        "inputs": [{"id": "df", "property": cb["inputs"][0]["property"], "value": CSV}],
        "changedPropIds": [f"df.{cb['inputs'][0]['property']}"],
    }
    r = client.post("/_dash-update-component", data=json.dumps(payload),
                    headers={"Content-Type": "application/json"})
    resp = r.get_json()["response"]["col"]
    assert resp["data"] == ["city", "sales"] and resp["value"] == "city"


def test_resolver_sees_a_dataframe():
    seen.clear()
    parent = next(c for c in FastDash(callback_fn=pick).inputs_with_ids if c.id == "df")
    data, value = FastDash._apply_dependency_resolver(columns, CSV, parent)
    assert data == ["city", "sales"] and seen == ["DataFrame"]


def test_other_parents_are_passed_through_unchanged():
    data, value = FastDash._apply_dependency_resolver(lambda c: [c, c + "!"], "USA")
    assert data == ["USA", "USA!"]


def test_a_failing_resolver_logs_why(caplog):
    def broken(x):
        raise KeyError("nope")

    with caplog.at_level(logging.WARNING, logger="fast_dash"):
        out = FastDash._apply_dependency_resolver(broken, "x")
    assert out == (dash.no_update, dash.no_update)
    assert "depends_on resolver broken raised KeyError" in caplog.text


def test_mcp_contract_and_invoke_use_the_uploaded_columns():
    pytest.importorskip("dash.mcp")
    from tests.test_mcp_contract_accuracy import _inputs, _mcp

    call = _mcp(FastDash(callback_fn=pick, mcp_server=True))
    assert call("set_input", {"component_id": "df", "value": CSV})["ok"] is True
    assert _inputs(call)["col"]["options"] == ["city", "sales"]
    out = call("invoke")
    assert out["ok"] is True and out["outputs"] == {"output_output_1": "city"}


def test_dropdowns_start_with_an_options_list():
    # With `data` missing, the page never drew an upload box next to the
    # dropdown, so there was no way to choose the file it depends on.
    def report(file: pd.DataFrame, column: str = depends_on("file", lambda df: list(df.columns)),
               tags: list = None) -> str:
        return column

    app = FastDash(callback_fn=report)
    assert app.inputs_with_ids[1].data == []
    assert app.inputs_with_ids[2].data == []
