"""describe_app names each cascading input's parent (#409)."""

import pytest

from fast_dash import FastDash, depends_on

pytest.importorskip("dash.mcp")

COUNTRIES = {"USA": ["California", "Texas"], "India": ["Maharashtra", "Delhi"]}


def _pick(country: str = list(COUNTRIES),
          state: str = depends_on("country", lambda c: COUNTRIES[c]),
          city: str = depends_on("state", lambda s: [f"{s} City"]),
          note: str = "hi") -> str:
    return f"{city}, {state}, {country}, {note}"


def test_dependents_carry_their_parent():
    with FastDash(callback_fn=_pick, mcp_server=True).mcp_test_client() as app:
        inputs = {i["id"]: i for i in app.describe_app()["inputs"]}
        assert inputs["state"]["depends_on"] == "country"
        assert inputs["city"]["depends_on"] == "state"          # chains: A -> B -> C
        assert "depends_on" not in inputs["country"]
        assert "depends_on" not in inputs["note"]


def test_the_edge_matches_what_set_input_reports():
    with FastDash(callback_fn=_pick, mcp_server=True).mcp_test_client() as app:
        edges = {i["id"]: i.get("depends_on") for i in app.describe_app()["inputs"]}
        out = app.set_input("country", "India")
        assert out["updated"] == [c for c, p in edges.items() if p == "country"]
        state = {i["id"]: i for i in app.describe_app()["inputs"]}["state"]
        assert state["depends_on"] == "country" and state["options"] == COUNTRIES["India"]
