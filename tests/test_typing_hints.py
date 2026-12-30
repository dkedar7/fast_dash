#!/usr/bin/env python
"""Tests for modern Python typing hints support in fast_dash."""

from typing import Optional, Literal, Annotated, Union, Tuple
from enum import Enum

from fast_dash import FastDash, dcc, dbc, dmc, html
from fast_dash.Components import Text


class Color(Enum):
    RED = "red"
    GREEN = "green"
    BLUE = "blue"


class Priority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


########### Literal type hints ###########


def test_literal_input():
    "Literal type hint should produce a Select dropdown"

    def func(choice: Literal["apple", "banana", "cherry"]) -> str:
        return choice

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.Select().__doc__, "Literal input should be a dmc.Select"
    assert comp.data == ["apple", "banana", "cherry"], "Literal options mismatch"
    assert comp.value == "apple", "Literal default should be first option"


def test_literal_with_numbers():
    "Literal with numeric values should stringify them"

    def func(level: Literal[1, 2, 3]) -> str:
        return str(level)

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.Select().__doc__, "Numeric Literal should be a dmc.Select"
    assert comp.data == ["1", "2", "3"], "Numeric Literal options should be strings"


def test_literal_output():
    "Literal return type should produce a text output, not a Select"

    def func(text: str) -> Literal["yes", "no"]:
        return "yes"

    app = FastDash(callback_fn=func)
    output_comp = app.outputs[0]
    assert output_comp.__doc__ == html.H1().__doc__, "Literal output should be text display"


########### Enum type hints ###########


def test_enum_input():
    "Enum type hint should produce a Select dropdown with member values"

    def func(color: Color) -> str:
        return color.value

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.Select().__doc__, "Enum input should be a dmc.Select"
    assert comp.data == ["red", "green", "blue"], "Enum options should be member values"


def test_enum_with_int_values():
    "Enum with integer values should stringify them"

    def func(priority: Priority) -> str:
        return priority.name

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.Select().__doc__, "Int Enum should be a dmc.Select"
    assert comp.data == ["1", "2", "3"], "Int Enum values should be strings"


def test_enum_output():
    "Enum return type should produce a text output"

    def func(text: str) -> Color:
        return Color.RED

    app = FastDash(callback_fn=func)
    output_comp = app.outputs[0]
    assert output_comp.__doc__ == html.H1().__doc__, "Enum output should be text display"


########### Optional type hints ###########


def test_optional_str_input():
    "Optional[str] should resolve to the same component as str"

    def func(text: Optional[str] = "hello") -> str:
        return text or ""

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.TextInput().__doc__, "Optional[str] should resolve to a TextInput"
    assert comp.value == "hello", "Optional[str] default value should be preserved"


def test_optional_int_input():
    "Optional[int] should resolve to the same component as int"

    def func(num: Optional[int] = 5) -> int:
        return num or 0

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.NumberInput().__doc__, "Optional[int] should resolve to a NumberInput"
    assert comp.value == 5, "Optional[int] default should be preserved"


def test_optional_output():
    "Optional[str] output should resolve the same as str"

    def func(text: str) -> Optional[str]:
        return text

    app = FastDash(callback_fn=func)
    output_comp = app.outputs[0]
    assert output_comp.__doc__ == html.H1().__doc__, "Optional[str] output should be text display"


########### Parameterized generic type hints ###########


def test_list_str_input():
    "list[str] should resolve to MultiSelect (same as list)"

    def func(items: list[str]) -> str:
        result = str(items)
        return result

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.MultiSelect().__doc__, "list[str] should be MultiSelect"


def test_list_str_with_default():
    "list[str] with a list default should populate options"

    def func(items: list[str] = ["a", "b", "c"]) -> str:
        result = str(items)
        return result

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.MultiSelect().__doc__, "list[str] with default should be MultiSelect"
    assert comp.data == ["a", "b", "c"], "list[str] default should populate data"


########### Annotated type hints ###########


def test_annotated_range_input():
    "Annotated[int, range(0, 100)] should produce a Slider"

    def func(value: Annotated[int, range(0, 100)]) -> int:
        return value

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.Slider().__doc__, "Annotated[int, range] should be a Slider"
    assert comp.min == 0, "Slider min should be 0"
    assert comp.max == 99, "Slider max is the last value range(0, 100) yields (#330)"


def test_annotated_range_with_step():
    "Annotated[int, range(0, 100, 5)] should produce a Slider with step"

    def func(value: Annotated[int, range(0, 100, 5)]) -> int:
        return value

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.Slider().__doc__, "Annotated range with step should be Slider"
    assert comp.step == 5, "Slider step should be 5"


def test_annotated_list_options_input():
    "Annotated[str, ['opt1', 'opt2']] should produce a Select"

    def func(choice: Annotated[str, ["opt1", "opt2", "opt3"]]) -> str:
        return choice

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.Select().__doc__, "Annotated[str, list] should be a Select"
    assert comp.data == ["opt1", "opt2", "opt3"], "Annotated list options mismatch"


########### Union type hints ###########


def test_union_str_int_input():
    "Union[str, int] should resolve to the first non-None type (str)"

    def func(value: Union[str, int]) -> str:
        return str(value)

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.TextInput().__doc__, \
        "Union[str, int] with no default should be a single-line text input (#284)"


########### Backward compatibility ###########


def test_plain_str_still_works():
    "Plain str hint should still work as before"

    def func(text: str = "hello") -> str:
        return text

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.TextInput().__doc__, "Plain str should produce a TextInput"
    assert comp.value == "hello", "Plain str default should be preserved"


def test_plain_int_still_works():
    "Plain int hint should still work as before"

    def func(num: int = 5) -> int:
        return num

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.NumberInput().__doc__, "Plain int should produce a NumberInput"
    assert comp.value == 5, "Plain int default should be preserved"


def test_plain_bool_still_works():
    "Plain bool hint should still work as before"

    def func(flag: bool = True) -> str:
        return str(flag)

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    assert comp.__doc__ == dmc.Switch().__doc__, "Plain bool should produce a Switch (#336)"
    assert comp.checked is True, "Plain bool default should be preserved"


def test_no_type_hint_still_works():
    "Functions without type hints should still work"

    def func(text="hello"):
        return text

    app = FastDash(callback_fn=func)
    comp = app.inputs_with_ids[0]
    # No hint with str default falls through to default-value inference,
    # which produces a single-line TextInput.
    assert comp.__doc__ == dmc.TextInput().__doc__, "No hint with str default should produce a TextInput"


########### Combined / complex scenarios ###########


def test_mixed_modern_hints():
    "Function with multiple modern type hints should work together"

    def func(
        model: Literal["gpt-4", "claude", "gemini"],
        temperature: Annotated[float, range(0, 100)],
        text: Optional[str] = "Hello",
    ) -> str:
        return f"{model}: {text} @ {temperature}"

    app = FastDash(callback_fn=func)

    assert app.inputs_with_ids[0].__doc__ == dmc.Select().__doc__, "First input should be Select"
    assert app.inputs_with_ids[0].data == ["gpt-4", "claude", "gemini"], "Literal options wrong"

    assert app.inputs_with_ids[1].__doc__ == dmc.Slider().__doc__, "Second input should be Slider"

    assert app.inputs_with_ids[2].__doc__ == dmc.TextInput().__doc__, "Third input should be a TextInput"
    assert app.inputs_with_ids[2].value == "Hello", "Optional[str] default should be preserved"


########### Tuple return hints (#156) ###########


def test_typing_tuple_return_hint_expands_to_multiple_outputs():
    """`-> Tuple[str, str]` must produce one output per element.

    A bare parenthesized `-> (str, str)` is a real tuple object, but the
    idiomatic PEP 484 spelling is a generic *alias* — `isinstance(ann, tuple)`
    is False for it — so it used to collapse to a single output and silently
    drop every return value after the first (#156).
    """
    from typing import Tuple

    def func(text: str = "hi") -> Tuple[str, str]:
        return text, text.upper()

    app = FastDash(callback_fn=func)
    assert len(app.outputs_with_ids) == 2


def test_pep585_tuple_return_hint_expands_to_multiple_outputs():
    "The builtin-generic spelling `-> tuple[str, str]` behaves the same (#156)."

    def func(text: str = "hi") -> tuple[str, str]:
        return text, text.upper()

    app = FastDash(callback_fn=func)
    assert len(app.outputs_with_ids) == 2


def test_bare_tuple_return_hint_still_single_output():
    "A variadic `tuple[str, ...]` has no fixed arity — infer one output (#156)."

    def func(text: str = "hi") -> tuple[str, ...]:
        return (text,)

    app = FastDash(callback_fn=func)
    assert len(app.outputs_with_ids) == 1


def test_mixed_tuple_return_hint_infers_each_component():
    "Each element of the tuple hint drives its own component (#156)."
    import plotly.graph_objects as go

    def func(n: int = 3) -> Tuple[go.Figure, str]:
        return go.Figure(), str(n)

    app = FastDash(callback_fn=func)
    assert len(app.outputs_with_ids) == 2
    assert app.outputs_with_ids[0].__doc__ == dcc.Graph().__doc__


def test_tuple_return_hint_under_future_annotations():
    "A stringified `Tuple[...]` hint must still expand to multiple outputs (#156)."
    from tests._tuple_hint_app import chart_and_caption

    app = FastDash(callback_fn=chart_and_caption)
    assert len(app.outputs_with_ids) == 2
    assert app.outputs_with_ids[0].__doc__ == dcc.Graph().__doc__


def test_module_named_return_annotation_keeps_by_name_fallback():
    "`-> Image` (a PIL *module*) must still render an image, not an H1 (#156)."
    from tests._pil_hint_app import make_thumb

    app = FastDash(callback_fn=make_thumb)
    assert len(app.outputs_with_ids) == 1
    assert app.outputs_with_ids[0].tag == "Image"
    assert app.outputs_with_ids[0].component_property == "src"


def test_bool_renders_the_switch_its_tag_names():
    # The README, the MCP tag, the Switch built-in and set_form("Switch") all
    # say Switch; a bool used to render a dmc.Checkbox instead (#336).
    from fast_dash import Switch

    def demo(flag: bool = True, off: bool = False) -> str:
        return str(flag)

    app = FastDash(callback_fn=demo, mcp_server=True)
    widgets = [type(c.component).__name__ for c in app.inputs]
    assert widgets == ["Switch", "Switch"]
    assert type(Switch.component).__name__ == "Switch"
    tags = [i["tag"] for i in app.mcp_test_client().describe_app()["inputs"]]
    assert tags == ["Switch", "Switch"]


def test_annotated_range_slider_shows_value_and_ends():
    """#468: an Annotated range slider reads without a hover, like `= range()`."""
    from typing import Annotated

    def f(a: Annotated[int, range(0, 101)] = 30) -> str:
        return str(a)

    app = FastDash(callback_fn=f)
    comp = app.inputs_with_ids[0]
    assert comp.labelAlwaysOn is True
    assert comp.value == 30
    assert [m["label"] for m in comp.marks] == ["0", "100"]
