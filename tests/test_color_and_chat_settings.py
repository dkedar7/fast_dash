"""#423: a ColorInput rejects a non-color string over MCP.
#424: a chat app's headless invoke fills an omitted setting with the value
describe_app reports, not the raw annotation default.
"""
import pytest

from fast_dash import FastDash
from fast_dash.mcp import _is_color

pytest.importorskip("dash.mcp")


@pytest.mark.parametrize("value", ["#1c7ed6", "#FFF", "#11223344", "rgb(1, 2, 3)",
                                   "rgba(1,2,3,0.5)", "hsl(210, 50%, 40%)", "red", "Navy"])
def test_colors_the_widget_or_plotly_accept(value):
    assert _is_color(value)


@pytest.mark.parametrize("value", ["not-a-color", "banana split", "#12", "#1c7ed6zz",
                                   "rgb(drop table)"])
def test_non_colors(value):
    assert not _is_color(value)


def _color_client():
    def plot(n: int = 6, color: str = "#1c7ed6") -> str:
        return f"{n} {color}"
    return FastDash(callback_fn=plot, mcp_server=True).mcp_test_client()


def test_set_input_rejects_a_non_color_and_accepts_a_color():
    c = _color_client()
    bad = c.set_input("color", "not-a-color")
    assert bad["ok"] is False and "expected a color" in bad["error"]
    assert c.set_input("color", "#ff0000")["ok"] is True
    assert c.set_input("color", "red")["ok"] is True


def test_invoke_rejects_a_non_color_before_the_callback():
    r = _color_client().invoke(inputs={"color": "banana split"})
    assert r["ok"] is False and "expected a color" in r["errors"]["color"]


def test_contract_says_what_a_color_looks_like():
    entry = next(e for e in _color_client().describe_app()["inputs"]
                 if e["id"].endswith("color"))
    assert entry["tag"] == "ColorInput" and entry["props"]["format"] == "#rrggbb"


def _chat_client():
    def assistant(query: str, mode: str = ["concise", "verbose"],
                  level=range(0, 10), flag: bool = True):
        yield f"mode={mode!r} level={level!r} flag={flag!r}"
    return FastDash(callback_fn=assistant, chat=True, mcp_server=True).mcp_test_client()


def test_chat_invoke_uses_the_advertised_setting_values():
    c = _chat_client()
    advertised = {s["name"]: s["current_value"] for s in c.describe_app()["settings"]}
    assert advertised == {"mode": "concise", "level": 0, "flag": True}
    assert c.invoke(query="hi")["content"] == "mode='concise' level=0 flag=True"


def test_chat_invoke_still_takes_a_supplied_setting():
    out = _chat_client().invoke(query="hi", settings={"mode": "verbose"})["content"]
    assert out == "mode='verbose' level=0 flag=True"
