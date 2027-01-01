"""An unsupported hint still keeps the default the signature declares (#468).

"Assuming text" only says which widget to draw. The declared default has to
reach the field as well: it used to be dropped, so the box rendered empty and
a Run handed the callback ``None`` for a parameter whose default was set.
"""

import datetime
from decimal import Decimal

from fast_dash import FastDash


def _shown_value(app):
    component = app.inputs_with_ids[0]
    return getattr(component, component.component_property, "<missing>")


def test_the_fallback_keeps_the_shape_of_Text():
    # tests/test_fast_dash_autodetect.py::test_fdco012 pins this: the assumed
    # text box is the same widget as the shared Text.
    import dash_mantine_components as dmc

    def fn(t: datetime.time = datetime.time(9, 30)) -> str:
        """Echo."""
        return str(t)

    component = FastDash(callback_fn=fn).inputs_with_ids[0]
    assert component.__doc__ == dmc.Textarea().__doc__
    assert not hasattr(component, "type")


def test_time_hint_keeps_its_default():
    def fn(t: datetime.time = datetime.time(9, 30)) -> str:
        """Echo."""
        return str(t)

    assert _shown_value(FastDash(callback_fn=fn)) == "09:30:00"


def test_decimal_hint_keeps_its_default():
    def fn(amount: Decimal = Decimal("1.5")) -> str:
        """Echo."""
        return str(amount)

    assert _shown_value(FastDash(callback_fn=fn)) == "1.5"


def test_tuple_hint_keeps_its_default():
    def fn(pair: tuple = (1, 2)) -> str:
        """Echo."""
        return str(pair)

    assert _shown_value(FastDash(callback_fn=fn)) == "(1, 2)"


def test_text_hint_with_an_unsupported_default_keeps_it():
    # The hint is supported (text) but the default's type is not: same rule.
    def fn(when: str = datetime.time(9, 30)) -> str:
        """Echo."""
        return str(when)

    assert _shown_value(FastDash(callback_fn=fn)) == "09:30:00"


def test_an_unsupported_hint_with_no_default_stays_empty():
    def fn(t: datetime.time) -> str:
        """Echo."""
        return str(t)

    assert _shown_value(FastDash(callback_fn=fn)) in (None, "<missing>")


def _text_received(fn, value):
    from fast_dash.utils import _transform_inputs
    app = FastDash(callback_fn=fn)
    return _transform_inputs([value], app.input_tags, app.inputs_with_ids)[0]


def test_an_untouched_box_passes_the_declared_default():
    def fn(t: datetime.time = datetime.time(9, 30)) -> str:
        """Echo."""
        return str(t)

    assert _text_received(fn, "09:30:00") == datetime.time(9, 30)
    assert _text_received(fn, "10:00") == "10:00"      # edited: the text itself


def test_an_agent_gets_the_declared_default_too():
    def fn(t: datetime.time = datetime.time(9, 30)) -> str:
        """Echo."""
        return f"{type(t).__name__} {t}"

    with FastDash(callback_fn=fn, mcp_server=True).mcp_test_client() as client:
        out = client.call("invoke")
    assert out["outputs"]["output_output_1"] == "time 09:30:00"


def test_an_arbitrary_object_is_never_printed_on_the_page():
    class Settings:
        def __repr__(self):
            return "Settings(api_key='sk-secret')"

    def fn(cfg: Settings = Settings(), pair: tuple = (Settings(), 1)) -> str:
        """Echo."""
        return "ok"

    app = FastDash(callback_fn=fn)
    assert "sk-secret" not in str([c.to_plotly_json() for c in app.inputs_with_ids])
