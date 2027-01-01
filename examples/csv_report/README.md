# CSV report

Upload a CSV, pick a column to group by, and get a chart, a table and the
summary as a file to send on. The whole app is the `csv_report` function in
[`app.py`](app.py).

![The app after a run on sales.csv](screenshot.png)

```bash
pip install fast-dash
python app.py
```

1. Open http://127.0.0.1:8080 and upload [`sales.csv`](sales.csv), or any CSV of
   your own with at least one text column and one number column.
2. The **Group By** and **Measure** lists fill in from your file's columns.
   Pick `region` and `revenue`.
3. Click **Run**, then download the summary.

An AI agent can use the same app. Connect it to `http://127.0.0.1:8080/mcp`
(in Claude Code: `claude mcp add --transport http csv-report http://127.0.0.1:8080/mcp`).

## What to look at in the code

- `file: pd.DataFrame` makes an upload box, and the function gets the parsed table.
- `depends_on("file", text_columns)` fills a dropdown from the uploaded file.
- `-> (go.Figure, pd.DataFrame, Download)` makes three outputs, and
  `mosaic="AAB\nAAC"` gives the chart the most room.
