"""Plain Python values render readably in a text output (#495)."""
import pytest

from fast_dash import FastDash, html
from fast_dash.utils import _as_text_child, _transform_outputs

np = pytest.importorskip("numpy")


def _shown(fn, *args):
    app = FastDash(fn)
    value = fn(*args)
    return _transform_outputs([value], app.output_tags, app.outputs_with_ids, 0)[0]


@pytest.mark.parametrize("value, shown", [
    ([3, 14, 15], "[3, 14, 15]"),
    (["the", "cat"], '["the", "cat"]'),
    ((1, 2), "[1, 2]"),
    ([], "[]"),
    (True, "True"),
    (False, "False"),
    (np.bool_(True), "True"),
    ({"the"}, "{'the'}"),
    ([np.int64(2), 1.5, None], "[2, 1.5, null]"),
])
def test_flat_values_become_text(value, shown):
    assert _as_text_child(value) == shown


def test_dict_becomes_indented_json_block():
    out = _as_text_child({"words": 2, "longest": "the"})
    assert isinstance(out, html.Pre)
    assert out.children == '{\n  "words": 2,\n  "longest": "the"\n}'


def test_list_of_dicts_becomes_json_block():
    out = _as_text_child([{"w": "the", "n": 3}])
    assert isinstance(out, html.Pre) and '"w": "the"' in out.children


def test_unserializable_falls_back_to_repr():
    class Thing:
        def __repr__(self):
            return "Thing()"
    out = _as_text_child({"t": Thing()})
    assert '"t": "Thing()"' in out.children


@pytest.mark.parametrize("value", [
    "hello", 3, 2.5, None,
    html.B("x"),
    [html.B("x"), " and ", html.I("y")],
])
def test_renderable_children_pass_through(value):
    assert _as_text_child(value) is value


def test_annotated_and_unannotated_outputs_use_it():
    def lucky(n: int = 3) -> list:
        return [3, 14, 15][:n]

    def flag(n: int = 4) -> bool:
        return n % 2 == 0

    def stats(text: str = "the cat"):
        return {"words": len(text.split())}

    assert _shown(lucky, 3) == "[3, 14, 15]"
    assert _shown(flag, 4) == "True"
    assert isinstance(_shown(stats, "the cat"), html.Pre)


def test_strings_and_numbers_unchanged():
    def s(n: int = 1) -> str:
        return "hi"

    def n(x: int = 1) -> int:
        return 7
    assert _shown(s, 1) == "hi"
    assert _shown(n, 1) == 7
