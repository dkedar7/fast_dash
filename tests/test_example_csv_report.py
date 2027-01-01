"""The README's demo app keeps working, for a person and for an agent."""

import importlib.util
import pathlib

import pandas as pd
import pytest

from fast_dash.utils import _df_to_csv_uri

DEMO = pathlib.Path(__file__).parents[1] / "examples" / "csv_report"


@pytest.fixture
def demo():
    spec = importlib.util.spec_from_file_location("csv_report_demo", DEMO / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    module.app.mcp_test_client().close()


def test_the_function_summarizes_the_sample_file(demo):
    sales = pd.read_csv(DEMO / "sales.csv")
    chart, summary, share = demo.csv_report(sales, "region", "revenue")

    assert summary["revenue"].sum() == pytest.approx(sales["revenue"].sum())
    assert list(summary["revenue"]) == sorted(summary["revenue"], reverse=True)
    assert share["filename"] == "revenue_by_region.csv"
    assert len(chart.data) == 1


def test_an_agent_can_run_it(demo):
    sales = pd.read_csv(DEMO / "sales.csv")
    client = demo.app.mcp_test_client()
    out = client.call("invoke", {"file": _df_to_csv_uri(sales), "group_by": "region",
                                 "measure": "revenue", "calculate": "mean"})
    assert out["ok"] is True, out
