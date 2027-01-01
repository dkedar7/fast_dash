"""Turn a CSV into a summary anyone can make: upload, group, share.

    pip install fast-dash
    python examples/csv_report/app.py

Open http://127.0.0.1:8080, upload a CSV (sales.csv, next to this file, is a
sample), pick what to group by, and click Run. You get a chart, a table and the
summary as a CSV to send on.

An AI agent can use the same app: point it at http://127.0.0.1:8080/mcp.
"""

from typing import Literal

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from fast_dash import Download, FastDash, depends_on


def text_columns(file: pd.DataFrame) -> list:
    return [c for c in file.columns if not pd.api.types.is_numeric_dtype(file[c])]


def number_columns(file: pd.DataFrame) -> list:
    return [c for c in file.columns if pd.api.types.is_numeric_dtype(file[c])]


def csv_report(
    file: pd.DataFrame,
    group_by: str = depends_on("file", text_columns),
    measure: str = depends_on("file", number_columns),
    calculate: Literal["sum", "mean", "max"] = "sum",
) -> (go.Figure, pd.DataFrame, Download):
    """Upload a CSV, choose a column to group by, and share the summary.

    Args:
        file: Any CSV with a header row
        group_by: One bar per value of this column
        measure: The numbers to summarize
        calculate: How to combine them
    """
    summary = (
        file.groupby(group_by)[measure]
        .agg(calculate)
        .round(2)
        .sort_values(ascending=False)
        .reset_index()
    )
    chart = px.bar(summary, x=group_by, y=measure,
                   title=f"{measure} by {group_by} ({calculate})")
    share = {"content": summary.to_csv(index=False),
             "filename": f"{measure}_by_{group_by}.csv"}
    return chart, summary, share


app = FastDash(csv_report, mosaic="AAB\nAAC", mcp_server=True, port=8080)

if __name__ == "__main__":
    app.run()
