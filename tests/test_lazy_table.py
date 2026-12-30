"""#460: `import fast_dash` must not build the deprecated dash_table.DataTable."""

import subprocess
import sys
import textwrap

import pandas as pd


def _run(code):
    out = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_import_and_a_non_table_app_do_not_warn():
    out = _run("""
        import warnings
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            import fast_dash
            from fast_dash import FastDash
            def f(s: str) -> str:
                return s
            FastDash(callback_fn=f)
        print(sum("DataTable" in str(x.message) for x in w),
              "Table" in vars(fast_dash.Components))
    """)
    assert out == "0 False"


def test_import_survives_a_dash_without_datatable():
    out = _run("""
        import dash.dash_table
        del dash.dash_table.DataTable
        import fast_dash
        from fast_dash import FastDash
        def f(s: str) -> str:
            return s
        FastDash(callback_fn=f)
        print("ok")
    """)
    assert out == "ok"


def test_table_is_one_object_everywhere():
    import fast_dash
    from fast_dash import Table
    from fast_dash.Components import Table as components_table
    from fast_dash.dynamic import CANVAS_COMPONENT_REGISTRY

    assert Table is fast_dash.Table is components_table
    assert CANVAS_COMPONENT_REGISTRY["Table"] is Table
    assert CANVAS_COMPONENT_REGISTRY.get("Table") is Table
    assert dict(CANVAS_COMPONENT_REGISTRY.items())["Table"] is Table
    assert Table.component_property == "data"


def test_dataframe_output_still_gets_a_table():
    from fast_dash import FastDash, Table

    def frame(n: int = 2) -> pd.DataFrame:
        return pd.DataFrame({"a": range(n)})

    app = FastDash(callback_fn=frame)
    assert type(app.outputs[0]).__name__ == type(Table).__name__
    assert app.outputs[0].component_property == "data"
