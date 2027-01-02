#!/usr/bin/env python
"""``DynamicDash(functions=[...])``: an agent builds a screen from type hints.

The agent sends a function signature as text (``set_screen``). These tests cover
what that text can and can't do, over the app's real ``/mcp`` route, and how a
page follows along without losing what a person typed.
"""
import datetime
import enum
from typing import Annotated, Literal, Optional

import pandas as pd
import plotly.graph_objects as go
import pytest

from fast_dash import Download, DynamicDash, FastDash, PasswordInput, Upload, depends_on
from fast_dash.screens import SignatureError, default_layout, parse_signature, read_layout


class Unit(enum.Enum):
    CELSIUS = "celsius"
    FAHRENHEIT = "fahrenheit"


def forecast(
    city: Literal["Oslo", "Lima", "Pune"],
    days: Annotated[int, range(1, 31)] = 7,
    unit: Unit = Unit.CELSIUS,
    start: datetime.date = datetime.date(2027, 1, 5),
    note: Optional[str] = None,
) -> tuple[go.Figure, pd.DataFrame, str]:
    """Forecast a city.

    Args:
        days: How far ahead to look.
    """
    chart = go.Figure(go.Scatter(y=list(range(days))))
    table = pd.DataFrame({"day": range(days)})
    summary = f"{city} {days} {unit.name} {start.year} {note}"
    return chart, table, summary


def convert(amount: float, rate: float = 1.5) -> str:
    """Convert an amount."""
    return f"{amount * rate}"


def collect(**fields) -> str:
    """Show whatever was filled in."""
    return repr(fields)


@pytest.fixture
def app():
    return DynamicDash(functions=[forecast, convert, collect], mcp_server=True, title="Weather")


@pytest.fixture
def agent(app):
    with app.mcp_test_client() as client:
        yield client


def _inputs(agent):
    return {i["id"]: i for i in agent.describe_app()["inputs"]}


def _summary(agent, **inputs):
    run = agent.invoke(inputs=inputs or None)
    assert run["ok"], run
    return run["outputs"]["output_summary"]


# --- starting point ----------------------------------------------------------


def test_the_first_function_shows_with_its_own_hints(agent):
    contract = agent.describe_app()
    assert contract["title"] == "Forecast"
    assert contract["screen"]["function"] == "forecast"
    assert contract["screen"]["layout"] == "A\nB\nC"
    assert [i["id"] for i in contract["inputs"]] == ["city", "days", "unit", "start", "note"]
    assert [(o["slot"], o["tag"]) for o in contract["outputs"]] == [
        ("A", "Graph"), ("B", "Table"), ("C", "Text")]
    assert [f["name"] for f in contract["functions"]] == ["forecast", "convert", "collect"]


def test_an_agent_gets_set_screen_instead_of_set_form(agent):
    assert "set_screen" in agent.tools
    assert "set_form" not in agent.tools and "list_component_types" not in agent.tools


def test_other_apps_do_not_get_set_screen():
    with DynamicDash(callback_fn=collect, mcp_server=True).mcp_test_client() as client:
        assert "set_screen" not in client.tools and "set_form" in client.tools
        assert "functions" not in client.describe_app()


@pytest.mark.parametrize("name", ["forecast", "convert"])
def test_a_listed_signature_can_be_sent_straight_back(agent, name):
    listed = {f["name"]: f["signature"] for f in agent.describe_app()["functions"]}[name]
    reply = agent.set_screen(function=name, signature=listed)
    assert reply["ok"], reply
    assert reply["signature"] == listed


def test_every_kind_of_hint_lists_and_comes_back():
    def f(a: Annotated[float, [0.1, 0.5]] = 0.5, b: Optional[Literal["x", "y"]] = None,
          c: list = [1, 2, 3], d=3, e: dict = {"k": 1}, g: pd.DataFrame = None,
          h: datetime.datetime = datetime.datetime(2027, 1, 1, 9), j: Literal[1, 2] = 2,
          k: float = range(0, 10), m: str = "a\nb", n: int | None = 4,
          o: datetime.time = datetime.time(9, 30), q: Annotated[int, "doc"] = 2,
          u: Unit = Unit.FAHRENHEIT) -> str:
        return repr((a, b, c, d, e, g, h, j, k, m, n, o, q, u))

    with DynamicDash(functions=[f], mcp_server=True).mcp_test_client() as agent:
        listed = agent.describe_app()["functions"][0]["signature"]
        assert "a: Literal[0.1, 0.5] = 0.5" in listed and "j: Literal[1, 2] = 2" in listed
        before = agent.invoke()["outputs"]
        reply = agent.set_screen(signature=listed)
        assert reply["ok"] and reply["signature"] == listed, reply
        assert agent.invoke()["outputs"] == before
        # Hidden or kept by name alone, each input still gives the same value.
        for signature in ("(a)", "(b, c, e, g, h)", "(j, k, m, n, o, q, u)", "()"):
            assert agent.set_screen(signature=signature)["ok"], signature
            assert agent.invoke()["outputs"] == before, signature


def test_a_narrowed_dropdown_without_its_default_starts_on_its_first_option():
    def f(b: Optional[Literal["x", "y"]] = None, j: Literal[1, 2, 3] = 2) -> str:
        return repr((b, j))

    with DynamicDash(functions=[f], mcp_server=True).mcp_test_client() as agent:
        reply = agent.set_screen(signature="(b: Literal['y'], j: Literal[3, 1])")
        assert reply["signature"].startswith("(b: Literal['y'], j: Literal[3, 1] = 3)")
        assert agent.invoke()["outputs"] == {"output_output_1": "('y', 3)"}


@pytest.mark.parametrize("backend", [None, "fastapi"])
def test_both_backends(backend):
    if backend:
        pytest.importorskip("fastapi")
    app = DynamicDash(functions=[convert], mcp_server=True, backend=backend)
    with app.mcp_test_client() as agent:
        assert agent.set_screen(signature="(amount: float = 2)")["ok"]
        assert agent.invoke()["outputs"] == {"output_output_1": "3.0"}


# --- building a screen -------------------------------------------------------


def test_type_hints_become_inputs_and_the_function_runs_on_them(agent):
    reply = agent.set_screen(
        function="forecast",
        signature="(days: Annotated[int, range(1, 15)] = 5, city: Literal['Lima', 'Oslo'] = 'Lima', "
                  "unit: Literal['fahrenheit'])",
        layout="AB\nCC",
    )
    assert reply["ok"], reply
    assert reply["inputs"] == ["days", "city", "unit"]
    assert reply["outputs"] == {"A": "output_chart", "B": "output_table", "C": "output_summary"}
    inputs = _inputs(agent)
    assert inputs["days"]["props"] == {"min": 1, "max": 14, "step": 1}
    assert inputs["city"]["options"] == ["Lima", "Oslo"]
    # The function still gets what its own hints promise: an int, an Enum
    # member, and its own default for the inputs left out.
    assert _summary(agent) == "Lima 5 FAHRENHEIT 2027 None"


def test_the_new_hints_are_enforced(agent):
    agent.set_screen(signature="(city: Literal['Lima'], days: Annotated[int, range(1, 15)] = 5)")
    assert agent.set_input("city", "Oslo")["ok"] is False
    assert agent.set_input("days", 20)["ok"] is False
    assert agent.set_input("unit", "celsius")["ok"] is False        # not on this screen
    assert agent.invoke(inputs={"days": 14})["ok"] is True


def test_a_def_line_picks_the_function(agent):
    reply = agent.set_screen(signature="def convert(amount: float = 2) -> Text:")
    assert reply["ok"] and reply["function"] == "convert"
    assert agent.invoke()["outputs"] == {"output_output_1": "3.0"}


def test_a_function_with_fields_takes_new_inputs(agent):
    reply = agent.set_screen(
        function="collect",
        signature="(name: str, level: Annotated[int, range(0, 10)] = 3, when: date = '2027-02-03', "
                  "done: bool = True, size: Literal[1, 2] | None = None, **fields)")
    assert reply["ok"], reply
    out = agent.invoke(inputs={"name": "tea", "size": "2"})["outputs"]["output_output_1"]
    assert eval(out, {"datetime": datetime}) == {
        "name": "tea", "level": 3, "when": datetime.date(2027, 2, 3), "done": True, "size": 2}


@pytest.mark.parametrize("hint, default, value", [
    ("TextArea", "'a'", "b"), ("Literal['a', 'b']", "'b'", "a"), ("ColorInput", "'#1c7ed6'", "red"),
])
def test_a_text_input_can_change_widget(agent, hint, default, value):
    assert agent.set_screen(signature=f"(city, note: {hint} = {default})")["ok"]
    assert _summary(agent).endswith(default.strip("'"))
    assert _summary(agent, note=value).endswith(value)


def test_a_hidden_range_or_list_default_passes_its_starting_value():
    def pick(a: int, n: int = range(5, 50, 5), kind: str = ["x", "y"]) -> str:
        return f"{a} {n} {kind}"

    with DynamicDash(functions=[pick], mcp_server=True).mcp_test_client() as agent:
        assert agent.set_screen(signature="(a: int = 1)")["ok"]
        assert agent.invoke()["outputs"] == {"output_output_1": "1 5 x"}


# --- refreshing it -----------------------------------------------------------


def test_leaving_an_argument_out_keeps_that_part(agent):
    agent.set_screen(signature="(city, days: Annotated[int, range(1, 10)] = 4)", title="Trip",
                     labels={"days": "Nights", "output_chart": "Curve"})
    before = agent.describe_app()["screen"]
    reply = agent.set_screen(layout="AC")
    assert reply["ok"] and reply["signature"] == before["signature"]
    assert reply["layout"] == "AC"
    assert agent.describe_app()["title"] == "Trip"
    # Another function starts afresh.
    assert agent.set_screen(function="convert")["layout"] == "A"
    assert agent.describe_app()["title"] == "Convert"


def test_a_chosen_value_survives_a_refresh_only_while_it_is_allowed(agent):
    agent.set_inputs({"days": 12, "city": "Pune"})
    reply = agent.set_screen(signature="(city, days: Annotated[int, range(1, 20)] = 3)")
    assert reply["kept_values"] == ["city", "days"]
    assert _summary(agent).startswith("Pune 12")
    reply = agent.set_screen(signature="(city: Literal['Oslo'], days: Annotated[int, range(1, 10)] = 3)")
    assert "kept_values" not in reply
    assert _summary(agent).startswith("Oslo 3")


def test_an_untouched_value_takes_the_new_default(agent):
    agent.set_screen(signature="(city, days: int = 9)")
    assert _inputs(agent)["days"]["current_value"] == 9
    # Without a new default, what the page shows stays.
    agent.set_screen(signature="(city, days)")
    assert _inputs(agent)["days"]["current_value"] == 9


def test_a_rejected_request_changes_nothing(agent):
    agent.set_inputs({"days": 12})
    before = agent.describe_app()
    for bad in ({"function": "nope"}, {"signature": "(city, days: int = 99)"}, {"layout": "AZ"},
                {"labels": {"zzz": "x"}}, {"title": "x" * 500}, {"signature": "(days)"},
                {"function": "convert", "signature": "def forecast(city)"}):
        reply = agent.set_screen(**bad)
        assert reply["ok"] is False and reply["error"], bad
    assert agent.describe_app() == before


def test_python_code_can_change_the_screen_without_mcp():
    app = DynamicDash(functions=[forecast, convert])
    assert app.set_screen(function="convert")["ok"]
    assert app._screens.current.offered.name == "convert"
    with pytest.raises(RuntimeError, match="functions="):
        DynamicDash(callback_fn=collect).set_screen(layout="A")


# --- narrowing, never widening -----------------------------------------------


@pytest.mark.parametrize("signature, reason", [
    ("(city: Literal['Rome'])", "own options"),
    ("(city, days: Annotated[int, range(1, 99)])", "outside the app's own range"),
    ("(city, days: float)", "doesn't fit"),
    ("(city, days: str)", "doesn't fit"),
    ("(city: int)", "doesn't fit"),
    ("(city, days: int | None)", "can't be Optional"),
    ("(city, days: int = None)", "Optional"),
    ("(city, days: int = '7')", "expected an integer"),
    ("(city, start: date = 'soon')", "YYYY-MM-DD"),
    ("(city, other: int = 1)", "no input"),
    ("(days: int = 3)", "needs \\['city'\\]"),
    ("(city) -> Graph", "outputs are the function's own"),
    ("(city, city)", "named twice"),
    ("(city, **more)", "no \\*\\*fields"),
])
def test_an_agent_cannot_widen_a_hint(agent, signature, reason):
    reply = agent.set_screen(function="forecast", signature=signature)
    assert reply["ok"] is False
    import re
    assert re.search(reason, reply["error"]), reply["error"]


def test_steps_are_kept():
    def pick(n: Annotated[int, range(0, 101, 10)] = 50) -> str:
        return str(n)

    app = DynamicDash(functions=[pick])
    assert app.set_screen(signature="(n: Annotated[int, range(20, 61, 20)] = 40)")["ok"]
    assert "steps of 10" in app.set_screen(signature="(n: Annotated[int, range(20, 60, 5)])")["error"]
    assert "steps of 10" in app.set_screen(signature="(n: Literal[15])")["error"]


def test_a_password_stays_masked():
    def login(user: str = "me", key: PasswordInput = "hunter2") -> str:
        """Echo."""
        return f"{user}:{key}"

    with DynamicDash(functions=[login], mcp_server=True).mcp_test_client() as agent:
        assert "hunter2" not in repr(agent.describe_app())
        for bad in ("(key: TextArea)", "(key: Literal['a'])", "(key = 'x')"):
            assert agent.set_screen(signature=bad)["ok"] is False, bad
        assert agent.set_screen(signature="(key)")["ok"]
        run = agent.invoke()
        assert run["outputs"] == {"output_output_1": "me:********"}
        # A typed secret doesn't come back either, on this screen or the next.
        agent.set_input("key", "s3cret!")
        assert agent.set_screen(signature="(user, key)")["kept_values"] == ["key"]
        assert "s3cret!" not in repr(agent.describe_app()) + repr(agent.invoke())


# --- the signature is read, never run ----------------------------------------


CODE = [
    "(city=__import__('os').system('touch /tmp/fd-pwned'))",
    "(city: __import__('os').system('touch /tmp/fd-pwned'))",
    "(city: Annotated[str, __import__('os').system('touch /tmp/fd-pwned')])",
    "(city: Literal[open('/tmp/fd-pwned', 'w')])",
    "(city): pass\nopen('/tmp/fd-pwned', 'w')\ndef g()",
    "(city: str): open('/tmp/fd-pwned', 'w')\ndef g()",
    "@open('/tmp/fd-pwned', 'w')\ndef forecast(city)",
    "(city=[open('/tmp/fd-pwned', 'w') for _ in 'a'])",
    "(city=(lambda: open('/tmp/fd-pwned', 'w'))())",
    "(city: 'open(\"/tmp/fd-pwned\", \"w\")')",
    "(city=f'{open(\"/tmp/fd-pwned\", \"w\")}')",
    "(city: os.environ)",
    "(city: str.__class__)",
]


@pytest.mark.parametrize("signature", CODE)
def test_code_in_a_signature_is_refused_and_not_run(agent, signature, tmp_path, monkeypatch):
    import builtins
    import os
    from unittest import mock

    with mock.patch.object(os, "system", side_effect=AssertionError("ran")), \
            mock.patch.object(builtins, "eval", side_effect=AssertionError("eval")), \
            mock.patch.object(builtins, "exec", side_effect=AssertionError("exec")):
        reply = agent.set_screen(signature=signature)
    assert reply["ok"] is False
    assert "AssertionError" not in reply["error"]
    assert not os.path.exists("/tmp/fd-pwned")


@pytest.mark.parametrize("signature", [
    "(" * 9000, "(a=" + "-" * 9000 + "1)", "(a: " + "int | " * 1600 + "int)",
    "(a: " + "Optional[" * 900 + "int" + "]" * 900 + ")", "(" + "a, " * 3000 + "a)",
    "(a: Annotated[int, range(0, 9007199254740991)])", "(a: int = 1e999)",
    "(a: int = 99999999999999999999)", "(a: Annotated[int, range(10 ** 30)])",
    "(" + ", ".join(f"a{i}" for i in range(500)) + ")", "x" * 20_000, "", "(a", None, 3,
])
def test_a_hostile_signature_is_refused_quickly(signature):
    import time

    app = DynamicDash(functions=[collect])
    start = time.time()
    if signature is None:
        with pytest.raises(SignatureError):
            parse_signature(signature)
        return
    reply = app.set_screen(signature=signature)
    assert reply["ok"] is False and len(reply["error"]) < 600
    assert time.time() - start < 2


def test_labels_and_titles_are_text_not_markup(app, agent):
    assert agent.set_screen(title="<b>x</b>", labels={"city": "<img src=x>"})["ok"]
    assert agent.set_screen(labels={"city": {"props": {}}})["ok"] is False


# --- layout ------------------------------------------------------------------


@pytest.mark.parametrize("text, rows", [
    ("AB\nCC", "AB\nCC"), ("A;B;C", "A\nB\nC"), ("AB\\nCC", "AB\nCC"), ("CA", "CA"),
])
def test_read_layout(text, rows):
    assert read_layout(text, 3) == rows


@pytest.mark.parametrize("text", ["", "AD", "AB\nC", "AB\nBA", "ab", "A B", "A" * 500, 3, None,
                                  'A"; } body { display: none'])
def test_a_bad_layout_says_why(text):
    with pytest.raises(SignatureError):
        read_layout(text, 3)


def test_short_outputs_share_a_row_by_default():
    def report() -> tuple[int, int, go.Figure, str, pd.DataFrame]:
        """Report."""

    app = DynamicDash(functions=[report])
    assert app._screens.current.layout == "AB\nCC\nDD\nEE"
    assert default_layout([]) == ""


# --- what the page does ------------------------------------------------------


def _callback(app, name):
    for entry in app.app.callback_map.values():
        fn = entry.get("callback")
        fn = getattr(fn, "__wrapped__", fn)
        if getattr(fn, "__name__", "") == name:
            return fn
    raise LookupError(name)


PROPS = ["checked", "contents", "date", "value"]


def _columns(app, revision, **typed):
    """A tab's form as the browser sends it: values, then ids, by property."""
    screen = app._screens._past[revision]
    values, ids = {p: [] for p in PROPS}, {p: [] for p in PROPS}
    for c in screen.inputs_with_ids:
        p = c.component_property
        values[p].append(typed.get(c.id, getattr(c, p, None)))
        ids[p].append({"role": "dyn-input", "name": c.id, "prop": p})
    return [values[p] for p in PROPS] + [ids[p] for p in PROPS]


SLOTS = [{"role": "dyn-slot", "slot": s} for s in "ABC"]


def _find(component, **props):
    for c in [component, *component._traverse()]:
        if all(getattr(c, k, None) == v for k, v in props.items()):
            return c
    return None


def _field(form, name):
    for group in form:
        for c in group._traverse():
            if isinstance(getattr(c, "id", None), dict) and c.id.get("name") == name:
                return c
    return None


def test_a_page_keeps_what_was_typed_and_its_results(app, agent):
    import dash

    agent.set_screen(signature="(city, days: Annotated[int, range(1, 20)] = 3)", layout="AB\nCC")
    out = _callback(app, "refresh")(
        2, {"revision": 1}, 0, SLOTS, *_columns(app, 1, days=12, note="hello"))
    heading, form, outputs, grid, styles, titles, message, shown, last, seen = out
    assert _field(form, "days").value == 12 and _field(form, "note") is None
    assert outputs is dash.no_update                      # the results stay where they are
    assert grid["gridTemplateAreas"] == '"A B" "C C"'
    assert styles[0]["gridArea"] == "A"
    assert shown == {"revision": 2} and last["days"] == 12


def test_a_layout_change_leaves_the_form_alone(app, agent):
    import dash

    agent.set_screen(layout="CA")
    out = _callback(app, "refresh")(2, {"revision": 1}, 0, SLOTS, *_columns(app, 1, days=12))
    assert out[1] is dash.no_update and out[2] is dash.no_update
    assert [s.get("display") for s in out[4]] == [None, "none", None]


def test_an_edit_reaches_the_agent_but_a_redraw_does_not(app, agent):
    import dash

    mirror = _callback(app, "mirror")
    start = app._screens.current.start
    assert mirror(*_columns(app, 1), {"revision": 1}, start) is dash.no_update
    assert mirror(*_columns(app, 1, days=21), {"revision": 1}, start)["days"] == 21
    assert _inputs(agent)["days"]["current_value"] == 21
    # A tab nobody typed in, redrawn for the new screen, reports nothing.
    agent.set_screen(signature="(city, days)")
    mirror(*_columns(app, 2), {"revision": 2}, app._screens.current.start)
    assert _inputs(agent)["days"]["current_value"] == 21


def test_an_agents_value_reaches_the_page_after_the_screen_does(app, agent):
    import dash

    drain = _callback(app, "drain_inputs")
    agent.set_screen(signature="(city, days)")
    agent.set_input("days", 9)
    ids = _columns(app, 2)[4:]
    behind = drain(1, {"revision": 1}, 0, {}, *ids)
    assert behind[-1] is dash.no_update                   # waits for the refresh
    *values, last, seen = drain(1, {"revision": 2}, 0, {}, *ids)
    assert values[PROPS.index("value")][1] == 9 and last["days"] == 9


def test_run_uses_the_screen_the_tab_shows(app, agent):
    run = _callback(app, "run")
    agent.set_screen(signature="(city: Literal['Lima'])")
    slots, message = run(1, {"revision": 1}, *_columns(app, 1, days=2, unit="fahrenheit"))
    assert message is None
    text = _find(slots[2], id={"role": "dyn-output", "name": "output_summary"})
    assert text.children == "Oslo 2 FAHRENHEIT 2027 None"


def test_run_says_what_is_missing_or_wrong(app, agent):
    import dash

    agent.set_screen(function="convert")
    run = _callback(app, "run")
    outputs, message = run(1, {"revision": 2}, *_columns(app, 2, amount=""))
    assert outputs is dash.no_update and message.children == "Amount is required."
    outputs, message = run(1, {"revision": 999}, *_columns(app, 2))
    assert "Reload" in message.children


def test_a_slow_run_does_not_land_on_another_functions_screen():
    def slow() -> str:
        """Slow."""
        app.set_screen(function="convert")
        return "late"

    app = DynamicDash(functions=[slow, convert], mcp_server=True)
    with app.mcp_test_client() as agent:
        run = agent.invoke()
        assert run["ok"] and run["shown"] is False
        assert "current_value" not in agent.describe_app()["outputs"][0]


def test_a_new_page_starts_from_the_current_screens_defaults(app, agent):
    agent.set_screen(signature="(city, days: int = 9)", labels={"days": "Nights"})
    agent.set_input("days", 11)
    page = app.app.server.test_client().get("/_dash-layout").get_data(as_text=True)
    assert "Nights" in page and '"value":9' in page and '"value":11' not in page


# --- mistakes an author can make ---------------------------------------------


def test_functions_stands_alone():
    with pytest.raises(ValueError, match="callback_fn"):
        DynamicDash(callback_fn=convert, functions=[forecast])
    with pytest.raises(ValueError, match="at least one"):
        DynamicDash(functions=[])
    with pytest.raises(ValueError, match="two functions named"):
        DynamicDash(functions=[convert, convert])
    with pytest.raises(TypeError, match="functions="):
        DynamicDash()


def test_what_is_not_supported_yet_is_refused_by_name():
    def cascade(a: str = ["x", "y"], b: str = depends_on("a", lambda a: [a])) -> str:
        return b

    def export() -> Download:
        return {"content": "a", "filename": "a.txt"}

    with pytest.raises(ValueError, match="depends_on"):
        DynamicDash(functions=[cascade])
    with pytest.raises(ValueError, match="Download"):
        DynamicDash(functions=[export])


def test_an_upload_can_be_shown_or_hidden_but_not_changed():
    def size(file: Upload = None, scale: int = 1) -> str:
        return f"{len(file or '')} {scale}"

    with DynamicDash(functions=[size], mcp_server=True).mcp_test_client() as agent:
        assert agent.set_screen(signature="(file, scale: int = 2)")["ok"]
        assert agent.invoke()["outputs"] == {"output_output_1": "0 2"}
        assert "can't be changed" in agent.set_screen(signature="(file: str)")["error"]
        assert agent.set_screen(signature="(scale)")["ok"]


def test_async_and_generator_functions_run():
    async def later(n: int = 1) -> str:
        return f"later {n}"

    def steps(n: int = 2):
        for i in range(n):
            yield f"step {i}"

    with DynamicDash(functions=[later, steps], mcp_server=True).mcp_test_client() as agent:
        assert agent.invoke()["outputs"] == {"output_output_1": "later 1"}
        agent.set_screen(function="steps")
        assert list(agent.invoke()["outputs"].values()) == ["step 1"]


def test_fastdash_is_unchanged():
    with FastDash(callback_fn=convert, mcp_server=True).mcp_test_client() as agent:
        assert "set_screen" not in agent.tools
        assert agent.invoke(inputs={"amount": 2})["ok"]
