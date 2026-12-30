"""Long dropdowns can be typed in (#500); MCP can't blank a fixed one (#499)."""
import enum
from typing import Annotated, Literal, Optional

import pytest

from fast_dash import FastDash, depends_on

LONG = [f"Country {i}" for i in range(11)]
SHORT = LONG[:10]
LongEnum = enum.Enum("LongEnum", {f"M{i}": f"m{i}" for i in range(11)})


def _searchable(app):
    return [bool(getattr(c, "searchable", False)) for c in app.inputs_with_ids]


def test_long_dropdowns_are_searchable():
    def f(a: str = LONG, b: Annotated[str, LONG] = "Country 3", c: LongEnum = LongEnum.M1,
          d: Literal[tuple(LONG)] = "Country 1", e: Optional[Annotated[str, LONG]] = None,
          g=LONG, h=dict.fromkeys(LONG, 1), i: str = depends_on("a", lambda a: LONG)):
        return a

    assert _searchable(FastDash(f)) == [True] * 8


def test_short_dropdowns_stay_click_only():
    def f(a: str = SHORT, b: Annotated[str, SHORT] = "Country 3", c: Literal["x", "y"] = "x"):
        return a

    assert _searchable(FastDash(f)) == [False] * 3


@pytest.mark.parametrize("tool", ["invoke", "set_input", "set_inputs"])
def test_mcp_rejects_null_for_a_dropdown_that_cannot_be_empty(tool):
    pytest.importorskip("dash.mcp")
    calls = []

    def f(size: Literal["small", "large"] = "small", tea: str = ["green", "black"],
          maybe: Optional[Literal["x", "y"]] = "x", n: int = 1) -> str:
        calls.append((size, tea, maybe, n))
        return "ok"

    client = FastDash(callback_fn=f, mcp_server=True).mcp_test_client()

    def send(name, value):
        if tool == "set_input":
            return client.set_input(component_id=name, value=value)
        return getattr(client, tool)(inputs={name: value})

    for name in ("size", "tea"):
        out = send(name, None)
        assert out["ok"] is False and "Optional" in str(out), out
    assert calls == []
    for name in ("maybe", "n"):
        assert send(name, None)["ok"] is True
    client.invoke()
    assert calls[-1] == ("small", "green", None, None)


def test_mcp_can_leave_a_depends_on_child_empty():
    pytest.importorskip("dash.mcp")

    def f(a: str = ["x", "y"], b: str = depends_on("a", lambda a: [a + "1"])) -> str:
        return f"{a} {b}"

    client = FastDash(callback_fn=f, mcp_server=True).mcp_test_client()
    assert client.set_input(component_id="b", value=None)["ok"] is True
