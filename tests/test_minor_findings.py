"""Small fixes from the rolling "Minor findings" issue (#468)."""

import datetime
from pathlib import Path
from typing import Optional

import pytest

import fast_dash
from fast_dash import DateInput, DateRange, DateTimeInput, Download, FastDash
from fast_dash.utils import (
    MissingInputError, _check_required_inputs, _make_download_children, _transform_inputs,
)


def _passes(hint, value):
    """What a one-input callback gets for the widget's ``value``."""
    def f(x) -> str:
        return str(x)
    f.__annotations__["x"] = hint
    app = FastDash(callback_fn=f)
    return _transform_inputs([value], app.input_tags, app.inputs_with_ids)[0]


def test_datetime_input_keeps_the_time():
    assert _passes(DateTimeInput, "2026-12-10 14:30:00") == datetime.datetime(2026, 12, 10, 14, 30)
    assert _passes(DateInput, "2026-12-10") == datetime.date(2026, 12, 10)
    assert _passes(DateRange, ["2026-12-10", "2026-12-13"]) == ["2026-12-10", "2026-12-13"]


def test_half_a_date_range_is_named_before_the_callback_runs():
    def book(stay: DateRange) -> str:
        return stay[1]

    def maybe(stay: Optional[DateRange] = None) -> str:
        return str(stay)

    comps = FastDash(callback_fn=book).inputs_with_ids
    with pytest.raises(MissingInputError, match="^Stay needs both a start and an end date"):
        _check_required_inputs(book, [["2026-12-10", None]], comps)
    _check_required_inputs(book, [["2026-12-10", "2026-12-13"]], comps)
    _check_required_inputs(maybe, [["2026-12-10", None]], comps)


def test_a_finished_download_hides_the_placeholder():
    css = (Path(fast_dash.__file__).parent / "assets" / "fast_dash.css").read_text(encoding="utf-8")
    assert ".fd-output-content .fd-download) .fd-output-placeholder" in css
    for value in (None, dict(content="a", filename="r.csv")):
        assert _make_download_children(value, "out").className == "fd-download"


def test_describe_app_reports_a_download():
    def export(rows: int = 3) -> Download:
        report = dict(content="a" * rows, filename="r.csv")
        return report

    app = FastDash(callback_fn=export, mcp_server=True)
    with app.mcp_test_client() as client:
        (out,) = client.describe_app()["outputs"]
        assert (out["tag"], out["type"]) == ("Download", "object")


def test_a_rejected_value_in_a_long_dropdown_gets_the_closest_options():
    def pick(x: str = [f"Option {i}" for i in range(4000)], y: str = ["a", "b"]) -> str:
        return x + y

    app = FastDash(callback_fn=pick, mcp_server=True)
    with app.mcp_test_client() as client:
        error = client.set_input("x", "Option 39999")["error"]
        assert "Option 3999" in error and "all 4000" in error and len(error) < 400
        assert "for example" in client.set_input("x", "~~~~")["error"]
        assert len(client.set_input("x", ["Option 1"])["error"]) < 400
        assert "['a', 'b']" in client.set_input("y", "c")["error"]     # short: all of them
