"""A table with repeated column names keeps every column (#468).

``to_dict(orient="records")`` keeps only the last copy of a repeated name, so
``pd.concat([a, b], axis=1)`` on two frames that both have ``id``/``v`` showed
two columns and silently dropped the other two.
"""

import warnings

import pandas as pd

from fast_dash.utils import _as_child_component, _df_records, _with_index


def _two_frames():
    left = pd.DataFrame({"id": [1, 2], "v": [10, 20]})
    right = pd.DataFrame({"id": [3, 4], "v": [30, 40]})
    return pd.concat([left, right], axis=1)


def test_every_column_reaches_the_records():
    records = _df_records(_two_frames())

    assert list(records[0]) == ["id", "v", "id.1", "v.1"]
    assert records[0] == {"id": 1, "v": 10, "id.1": 3, "v.1": 30}
    assert records[1] == {"id": 2, "v": 20, "id.1": 4, "v.1": 40}


def test_no_pandas_warning_reaches_the_server_log():
    with warnings.catch_warnings():
        warnings.simplefilter("error")

        _df_records(_two_frames())


def test_the_table_columns_match_its_records():
    table = _as_child_component(_two_frames())

    ids = [column["id"] for column in table.columns]
    assert ids == ["id", "v", "id.1", "v.1"]
    assert list(table.data[0]) == ids


def test_unique_columns_keep_their_names():
    # Only repeats are renamed. Number names reach the page as text (#512).
    df = pd.DataFrame({2024: [1], 2025: [2]})

    assert list(_with_index(df).columns) == ["2024", "2025"]
    assert list(df.columns) == [2024, 2025]
    assert _df_records(df) == [{"2024": 1, "2025": 2}]


def test_headers_that_only_match_as_text_are_kept():
    df = pd.DataFrame([[1, 2]], columns=[1, "1"])
    assert _df_records(df) == [{"1": 1, "1.1": 2}]
