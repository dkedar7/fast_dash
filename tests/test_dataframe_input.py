"""#466: a pd.DataFrame input is a CSV upload; the callback gets a DataFrame."""

import base64
import warnings
from typing import Optional

import pandas as pd
import pytest

from fast_dash import FastDash
from fast_dash.Components import _get_component_from_input
from fast_dash.utils import _csv_uri_to_df, _df_to_csv_uri, _transform_inputs


def _uri(text: bytes) -> str:
    return "data:text/csv;base64," + base64.b64encode(text).decode()


def total(df: pd.DataFrame) -> str:
    return f"{type(df).__name__} {df.shape[0]} {int(df['a'].sum())}"


def test_hint_renders_a_csv_upload():
    comp = _get_component_from_input(pd.DataFrame)
    assert type(comp).__mro__[1].__name__ == "Upload"
    assert comp.component_property == "contents"
    assert comp.tag == "DataFrame"
    assert "csv" in comp.accept


def test_optional_future_and_default_forms():
    assert _get_component_from_input(Optional[pd.DataFrame]).tag == "DataFrame"
    from tests._df_future_app import rows
    assert FastDash(callback_fn=rows).inputs[0].tag == "DataFrame"
    df = pd.DataFrame({"a": [1, 2]})
    comp = _get_component_from_input(None, df)
    assert comp.tag == "DataFrame"
    pd.testing.assert_frame_equal(_csv_uri_to_df(comp.contents), df)


def test_transform_parses_and_names_the_input_on_error():
    comp = _get_component_from_input(pd.DataFrame)
    comp.id = "df"
    [df] = _transform_inputs([_uri(b"a,b\n1,2\n")], ["DataFrame"], [comp])
    assert list(df.columns) == ["a", "b"]
    with pytest.raises(ValueError, match="Input 'df': expected an uploaded CSV"):
        _transform_inputs(["hello"], ["DataFrame"], [comp])
    with pytest.raises(ValueError, match="Input 'df': could not read the file as CSV"):
        _transform_inputs([_uri(b'a,b\n"1,2\n')], ["DataFrame"], [comp])
    assert _transform_inputs([None], ["DataFrame"], [comp]) == [None]


def test_round_trip_helpers():
    df = pd.DataFrame({"x": [1, 2], "y": ["p", "q"]})
    pd.testing.assert_frame_equal(_csv_uri_to_df(_df_to_csv_uri(df)), df)


def test_mcp_contract_and_invoke():
    with FastDash(callback_fn=total, mcp_server=True).mcp_test_client() as c:
        [entry] = c.describe_app()["inputs"]
        assert entry["tag"] == "Upload" and entry["type"] == "string"
        assert entry["accepts"] == "text/csv" and entry["parsed_as"] == "DataFrame"
        out = c.invoke(inputs={"df": _uri(b"a,b\n1,2\n3,4\n")})
        assert out["ok"] is True
        assert list(out["outputs"].values()) == ["DataFrame 2 4"]


def test_mcp_rejects_non_csv_before_the_callback():
    calls = []

    def f(df: pd.DataFrame) -> str:
        calls.append(df)
        return "ran"

    with FastDash(callback_fn=f, mcp_server=True).mcp_test_client() as c:
        bad = c.invoke(inputs={"df": "hello"})
        assert bad["ok"] is False and "data URI" in bad["errors"]["df"]
        bad = c.invoke(inputs={"df": _uri(b'a,b\n"1,2\n')})
        assert bad["ok"] is False and "doesn't parse as CSV" in bad["errors"]["df"]
    assert calls == []


def test_unknown_hint_warning_names_parameter_and_type():
    class Weird:
        pass

    def g(thing: Weird) -> str:
        return "x"

    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        FastDash(callback_fn=g)
    msgs = [str(x.message) for x in w if "Unknown or unsupported hint" in str(x.message)]
    assert msgs and "'thing'" in msgs[0] and "Weird" in msgs[0]
    assert "pd.DataFrame" in msgs[0]
