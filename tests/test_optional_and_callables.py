"""Optional inputs start empty, `T | None` unwraps, odd callables work (#487, #488, #468)."""
import datetime
import enum
import functools
from typing import Annotated, Literal, Optional

import pytest

from fast_dash import FastDash
from fast_dash.utils import _plain_callable, _transform_inputs


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


def _inputs(fn):
    return {c.id: c for c in FastDash(fn).inputs_with_ids}


# --- #487: Optional dropdowns and dates with a None default start empty ---- #

def test_optional_literal_enum_date_start_empty():
    def f(status: Optional[Literal["open", "closed"]] = None, c: Optional[Color] = None,
          d: Optional[datetime.date] = None) -> str:
        return "x"
    comps = _inputs(f)
    assert comps["status"].value is None and comps["status"].clearable
    assert comps["c"].value is None and comps["c"].clearable
    assert comps["d"].date is None and comps["d"].clearable


def test_non_optional_and_set_defaults_keep_their_start():
    def f(status: Literal["open", "closed"] = "open", c: Optional[Color] = Color.BLUE,
          picked: Optional[Literal["a", "b"]] = "b", d: datetime.date = None) -> str:
        return "x"
    comps = _inputs(f)
    assert comps["status"].value == "open"
    assert comps["c"].value == "blue"
    assert comps["picked"].value == "b"
    assert comps["d"].date == datetime.date.today()


def test_untouched_optional_run_passes_none_over_mcp():
    def orders(status: Optional[Literal["open", "closed"]] = None) -> str:
        return "all" if status is None else status
    with FastDash(orders, mcp_server=True).mcp_test_client() as c:
        assert c.invoke(inputs={})["outputs"] == {"output_output_1": "all"}
        assert c.invoke(inputs={"status": "closed"})["outputs"] == {"output_output_1": "closed"}
        bogus = c.invoke(inputs={"status": "bogus"})
        assert bogus["ok"] is False
        (entry,) = c.describe_app()["inputs"]
        assert entry["options"] == ["open", "closed"]


def test_optional_enum_options_in_contract():
    from fast_dash.mcp import _annotation_options
    assert _annotation_options(Optional[Color]) == ["red", "blue"]
    assert _annotation_options(Color | None) == ["red", "blue"]
    assert _annotation_options(Literal["a", "b"] | None) == ["a", "b"]
    assert _annotation_options(Optional[int]) is None


# --- #488: `T | None` matches Optional[T] -------------------------------- #

@pytest.mark.parametrize("hint", [Optional[int], int | None])
def test_pipe_none_gives_the_same_number_input(hint):
    import dash_mantine_components as dmc

    def double(n: hint = None) -> str:
        return repr(n)
    (comp,) = FastDash(double).inputs_with_ids
    assert comp.__doc__ == dmc.NumberInput().__doc__


def test_pipe_none_int_is_a_number_input_not_text(recwarn):
    import dash_mantine_components as dmc

    def double(n: int | None = None) -> str:
        return repr(n)
    (comp,) = FastDash(double).inputs_with_ids
    assert comp.__doc__ == dmc.NumberInput().__doc__
    assert not [w for w in recwarn if "Unknown or unsupported hint" in str(w.message)]


# --- #468: Annotated option lists hand back the option itself ------------ #

def test_annotated_float_options_come_back_as_floats():
    def f(rate: Annotated[float, [0.1, 0.2]] = 0.1) -> str:
        return repr(rate)
    (comp,) = FastDash(f).inputs_with_ids
    assert _transform_inputs(["0.2"], [comp.tag], [comp]) == [0.2]
    with FastDash(f, mcp_server=True).mcp_test_client() as c:
        assert c.invoke(inputs={})["outputs"] == {"output_output_1": "0.1"}
        assert c.invoke(inputs={"rate": 0.2})["outputs"] == {"output_output_1": "0.2"}


# --- #468: partials, callable objects, *args / **kwargs ------------------- #

def multiply(n: int = 2, k: int = 1) -> int:
    """Multiply n by k."""
    return n * k


class Tenfold:
    """Times ten."""
    def __call__(self, n: int = 3) -> int:
        return n * 10


def test_partial_builds_an_app_named_after_its_function():
    app = FastDash(functools.partial(multiply, k=5), mcp_server=True)
    assert app.title == "Multiply"
    assert [c.id for c in app.inputs_with_ids] == ["n", "k"]
    with app.mcp_test_client() as c:
        assert c.invoke(inputs={})["outputs"] == {"output_output_1": 10}
        assert c.invoke(inputs={"n": 3, "k": 2})["outputs"] == {"output_output_1": 6}


def test_callable_instance_builds_an_app():
    app = FastDash(Tenfold(), mcp_server=True)
    assert app.title == "Tenfold"
    with app.mcp_test_client() as c:
        assert c.invoke(inputs={"n": 4})["outputs"] == {"output_output_1": 40}


def test_var_args_and_kwargs_get_no_inputs(recwarn):
    def h(n: int = 2, *args, kw: int = 7, **kwargs) -> int:
        return n + kw + len(args) + len(kwargs)
    app = FastDash(h, mcp_server=True)
    assert [c.id for c in app.inputs_with_ids] == ["n", "kw"]
    assert not [w for w in recwarn if "Unknown or unsupported hint" in str(w.message)]
    with app.mcp_test_client() as c:
        # kw must arrive by keyword, not slip into *args
        assert c.invoke(inputs={"n": 1, "kw": 3})["outputs"] == {"output_output_1": 4}


def test_plain_functions_and_agents_are_left_alone():
    def plain(n: int = 1) -> int:
        return n
    assert _plain_callable(plain) is plain

    class Agentish:
        def __call__(self, q):
            return q
        def invoke(self, q):
            return q
    a = Agentish()
    assert _plain_callable(a) is a


def test_wrapper_keeps_doc_and_hints():
    import typing
    w = _plain_callable(functools.partial(multiply, k=5))
    assert w.__name__ == "multiply" and w.__doc__ == "Multiply n by k."
    assert typing.get_type_hints(w) == {"n": int, "k": int, "return": int}
    assert w(4) == 20 and w(4, k=1) == 4


def test_explicit_inputs_still_feed_var_kwargs():
    from fast_dash import Text

    def kw(**fields) -> str:
        return "x"
    assert _plain_callable(kw, keep_varargs=True) is kw
    app = FastDash(kw, inputs=[Text, Text])
    assert app.callback_fn is kw
