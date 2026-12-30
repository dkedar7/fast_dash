"""#477: a DataFrame output keeps its row labels (the index).

``groupby``, ``pivot``, ``describe`` and ``value_counts`` put the labels in the
index, which ``to_dict(orient="records")`` dropped -- in the browser table and
in the MCP records alike.
"""
import json

import pandas as pd
import pytest

from fast_dash import FastDash
from fast_dash.utils import (
    _as_child_component, _df_records, _jsonify_for_mcp, _output_for_mcp,
    _with_index,
)


def _sales():
    df = pd.DataFrame({"city": ["A", "A", "B"], "sales": [1, 2, 5]})
    return df.groupby("city").sum()


def test_groupby_labels_become_the_first_column():
    assert _df_records(_sales()) == [{"city": "A", "sales": 3}, {"city": "B", "sales": 5}]


def test_describe_keeps_its_stat_names():
    out = _with_index(pd.DataFrame({"x": [1.0, 2.0, 3.0]}).describe())
    assert list(out.columns) == ["index", "x"]
    assert out["index"].tolist()[:3] == ["count", "mean", "std"]


def test_default_and_filtered_integer_indexes_stay_hidden():
    df = pd.DataFrame({"a": [3, 1, 2]})
    assert _with_index(df) is df
    sorted_df = df.sort_values("a")
    assert list(_with_index(sorted_df).columns) == ["a"]
    assert list(_with_index(df[df.a > 1]).columns) == ["a"]


def test_named_integer_index_is_shown():
    df = pd.DataFrame({"co2": [1.5, 2.5]}, index=pd.Index([1990, 1991], name="year"))
    assert _df_records(df) == [{"year": 1990, "co2": 1.5}, {"year": 1991, "co2": 2.5}]


def test_multiindex_and_name_clash():
    df = pd.DataFrame({"city": ["A", "B"], "v": [1, 2]},
                      index=pd.MultiIndex.from_tuples([("x", 1), ("y", 2)],
                                                      names=["city", None]))
    assert list(_with_index(df).columns) == ["city_index", "level_1", "city", "v"]


def test_unannotated_return_table_has_the_label_column():
    table = _as_child_component(_sales())
    assert [c["id"] for c in table.columns] == ["city", "sales"]
    assert table.data[0] == {"city": "A", "sales": 3}


def test_mcp_records_and_history_carry_the_labels():
    out = _jsonify_for_mcp(_sales())
    assert out["columns"] == ["city", "sales"]
    assert out["records"][1] == {"city": "B", "sales": 5}


def test_issue_repro_over_invoke_and_the_ui_transform():
    pytest.importorskip("dash.mcp")
    from tests.test_mcp_contract_accuracy import _mcp

    def sales_by_city() -> pd.DataFrame:
        return _sales()

    app = FastDash(callback_fn=sales_by_city, mcp_server=True)
    res = _mcp(app)("invoke")
    table = json.dumps(res["outputs"])
    assert '"city"' in table and '"A"' in table

    from fast_dash.utils import _transform_outputs
    rows = _transform_outputs([_sales()], app.output_tags, app.outputs_with_ids, 0)[0]
    assert rows[0] == {"city": "A", "sales": 3}


def _sales_series():
    df = pd.DataFrame({"city": ["A", "A", "B"], "sales": [1, 2, 5]})
    return df.groupby("city")["sales"].sum()


def test_a_series_reaches_the_table_as_its_frame():           # #490
    from fast_dash.utils import _get_transform_function

    series = _sales_series()
    transform = _get_transform_function(series, None, "out-1", 0, False, False, "data")
    assert transform(series) == [
        {"city": "A", "sales": 3},
        {"city": "B", "sales": 5},
    ]


def test_a_series_reaches_mcp_as_a_frame():                   # #490
    payload = _output_for_mcp(_sales_series())
    assert payload["type"] == "DataFrame"
    assert payload["columns"] == ["city", "sales"]
