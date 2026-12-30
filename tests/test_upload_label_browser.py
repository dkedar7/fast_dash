"""#464 in a real browser: choosing a file shows its name and size."""

import os

from fast_dash import FastDash, Upload


def doc_type(doc: Upload) -> str:
    return type(doc).__name__


def test_upload_shows_filename(dash_duo, tmp_path):
    path = tmp_path / "sales.csv"
    path.write_bytes(b"region,total\nwest,10\n")   # 21 bytes
    app = FastDash(callback_fn=doc_type).app
    dash_duo.start_server(app)
    dash_duo.wait_for_text_to_equal("#doc", "Click to upload", timeout=20)
    dash_duo.find_element("#doc input[type=file]").send_keys(os.fspath(path))
    dash_duo.wait_for_text_to_equal(
        "#doc", "sales.csv (21 B), click to replace", timeout=20
    )
