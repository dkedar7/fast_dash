"""#480: what a ``Download`` output returns, and a useful error when it's wrong.

#468 note: the button fired once per Run, because the click callback handed
``dcc.Download`` the same stored object again.
"""
import base64
import json

import pandas as pd
import pytest
from dash import dcc

from fast_dash import Download, FastDash
from fast_dash.utils import _download_payload, _make_download_children


def _store(children):
    return children.children[0].data


def test_text_dict_passes_through():
    d = _store(_make_download_children({"content": "a,b\n1,2\n", "filename": "r.csv"}, "x"))
    assert d == {"content": "a,b\n1,2\n", "filename": "r.csv"}


def test_bytes_content_is_base64_encoded():
    d = _download_payload({"content": b"PK123", "filename": "x.xlsx"})
    assert d["base64"] is True and base64.b64decode(d["content"]) == b"PK123"
    json.dumps(d)          # used to fail: bytes is not JSON serializable


def test_dataframe_becomes_a_csv_with_its_labels():
    df = pd.DataFrame({"city": ["A", "A", "B"], "sales": [1, 2, 5]}).groupby("city").sum()
    d = _download_payload(df)
    assert d["filename"] == "data.csv"
    assert d["content"].splitlines() == ["city,sales", "A,3", "B,5"]


def test_dcc_send_helpers_work():
    df = pd.DataFrame({"a": [1]})
    assert _download_payload(dcc.send_data_frame(df.to_csv, "r.csv"))["filename"] == "r.csv"
    assert _download_payload(dcc.send_bytes(b"\x00\x01", "r.bin"))["base64"] is True


@pytest.mark.parametrize("bad", ["a,b\n1,2\n", 42, {"filename": "x.csv"},
                                 {"content": 3, "filename": "x"}])
def test_wrong_shapes_name_the_accepted_ones(bad):
    with pytest.raises(TypeError, match=r"A Download output takes dict\(content="):
        _download_payload(bad)


def test_none_still_shows_no_download():
    assert "No download available" in str(_make_download_children(None, "x"))


def test_ui_run_shows_the_shape_error():
    def export() -> Download:
        return "a,b\n1,2\n"

    from tests.test_required_inputs import _run
    rendered = _run(FastDash(callback_fn=export), "submit_inputs")
    assert "A Download output takes dict(content=" in rendered


def test_repeat_click_hands_download_a_new_object():
    def export() -> Download:
        return {"content": "a", "filename": "x.csv"}

    app = FastDash(callback_fn=export).app
    assert any("download_trigger" in k for k in app.callback_map)
    assert any("Object.assign({}, data)" in js for js in app._inline_scripts)
