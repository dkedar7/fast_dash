"""A DataFrame output's type token is "DataFrame" in every MCP payload (#399)."""

import pandas as pd
import pytest

from fast_dash import FastDash

pytest.importorskip("mcp")


def _df(rows):
    return pd.DataFrame({f"c{c}": list(range(rows)) for c in range(8)})


def make_df(rows: int = 3) -> pd.DataFrame:
    return _df(rows)


@pytest.mark.parametrize("rows", [3, 150])        # embedded whole vs summarized
def test_one_spelling_across_invoke_history_and_describe(rows):
    c = FastDash(callback_fn=make_df, mcp_server=True).mcp_test_client()
    inv = c.invoke(inputs={"rows": rows})
    gi = c.get_invocation(index=inv["history_index"])
    current = c.describe_app()["outputs"][0]["current_value"]
    tokens = {
        "invoke": next(iter(inv["outputs"].values()))["type"],
        "get_invocation.outputs": next(iter(gi["outputs"].values()))["type"],
        "get_invocation.outputs_summary": next(iter(gi["outputs_summary"].values()))["type"],
        "describe_app.current_value": current["type"],
    }
    assert set(tokens.values()) == {"DataFrame"}, tokens


def test_serializers_agree_directly():
    from fast_dash.utils import _jsonify_for_mcp, _summarize_for_history
    df = _df(5)
    assert _jsonify_for_mcp(df)["type"] == _summarize_for_history(df)["type"] == "DataFrame"
