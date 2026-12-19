"""#452: the build-time tuple warning also covers a single-output annotation."""

import warnings

from fast_dash import FastDash


def _build_warnings(fn, **kw):
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        FastDash(callback_fn=fn, **kw)
    return [str(m.message) for m in w if "returns" in str(m.message)]


def single_annotated() -> str:
    a = 1; b = 2
    return a, b


def unannotated():
    a = 1; b = 2
    return a, b


def two_outputs() -> (str, int):
    a = "x"; b = 2
    return a, b


def returns_name() -> str:
    result = ("x", 2)
    return result


def test_single_output_annotation_warns():
    (msg,) = _build_warnings(single_annotated)
    assert "returns 2 values" in msg and "annotated `-> str`" in msg
    assert "-> (str, int)" in msg


def test_unannotated_still_warns():
    (msg,) = _build_warnings(unannotated)
    assert "has no return annotation" in msg


def test_no_warning_when_outputs_match_or_return_is_a_name():
    assert _build_warnings(two_outputs) == []
    assert _build_warnings(returns_name) == []


def test_warning_matches_the_runtime_error():
    app = FastDash(callback_fn=single_annotated, mcp_server=True)
    out = app.mcp_test_client().invoke()
    assert out["ok"] is False and "tuple of 2 values" in str(out)


def test_ascii_message():
    (msg,) = _build_warnings(single_annotated)
    msg.encode("ascii")
