"""#464: an Upload input shows which file it holds."""

from fast_dash import DynamicDash, FastDash, Markdown, Upload
from fast_dash.utils import _UPLOAD_LABEL_JS


def doc_type(doc: Upload) -> str:
    return type(doc).__name__


def _label_callbacks(app):
    return [k for k, v in app.callback_map.items()
            if any(i["property"] == "filename" for i in v["inputs"])]


def test_fastdash_upload_gets_a_label_callback():
    app = FastDash(callback_fn=doc_type).app
    keys = _label_callbacks(app)
    assert keys == ["doc.children"]
    cb = app.callback_map["doc.children"]
    assert [s["property"] for s in cb["state"]] == ["contents"]


def test_no_label_callback_without_an_upload():
    def f(s: str) -> str:
        return s
    assert _label_callbacks(FastDash(callback_fn=f).app) == []


def test_multi_function_app_labels_its_uploads():
    def g(n: int) -> int:
        return n
    app = FastDash(callback_fn=[doc_type, g]).app
    assert len(_label_callbacks(app)) == 1


def test_dynamic_dash_labels_upload_fields():
    app = DynamicDash(callback_fn=lambda **k: str(k), output_components=[Markdown]).app
    keys = _label_callbacks(app)
    assert len(keys) == 1 and '"prop":"contents"' in keys[0].replace(" ", "")


def test_label_text_has_name_size_and_replace_hint():
    assert "click to replace" in _UPLOAD_LABEL_JS
    assert "no_update" in _UPLOAD_LABEL_JS
