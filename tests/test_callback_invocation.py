"""Tests for invoking callbacks with positional-only and keyword-only arguments (#515)."""

import inspect

import pytest

from fast_dash.utils import _call_callback_with_kwargs, _call_callback_with_values


def test_values_invocation_supports_keyword_only_parameters():
    def repeat_text(text: str = "a", *, times: int = 2) -> str:
        return text * times

    assert _call_callback_with_values(repeat_text, ["a", 2]) == "aa"
    assert _call_callback_with_values(repeat_text, ["x", 3]) == "xxx"


def test_values_invocation_supports_mixed_positional_and_keyword_only():
    def combine(a: int, /, b: int = 2, *, c: int = 3) -> int:
        return a * 100 + b * 10 + c

    assert _call_callback_with_values(combine, [1, 4, 5]) == 145


def test_values_invocation_supports_var_positional():
    def with_varargs(a: int, *rest) -> tuple:
        return a, rest

    assert _call_callback_with_values(with_varargs, [1, (2, 3)]) == (1, ((2, 3),))
    assert _call_callback_with_values(with_varargs, [1, 2, 3]) == (1, (2, 3))


def test_values_invocation_supports_var_positional_then_keyword_only():
    def total(*parts, scale: int = 1) -> int:
        return sum(parts) * scale

    assert _call_callback_with_values(total, [1, 2, 3, 10]) == 60


def test_values_invocation_works_through_a_decorator_that_takes_only_args():
    import functools

    def plain(fn):
        @functools.wraps(fn)
        def inner(*args):
            return fn(*args)
        return inner

    @plain
    def add(a: int, b: int = 2) -> int:
        return a + b

    assert _call_callback_with_values(add, [1, 5]) == 6


def test_an_agent_can_run_a_positional_only_function():
    from fast_dash import FastDash

    def only(a: int = 1, /) -> str:
        """Echo."""
        return f"a={a}"

    with FastDash(callback_fn=only, mcp_server=True).mcp_test_client() as client:
        out = client.call("invoke", {"a": 4})
    assert out["outputs"] == {"output_output_1": "a=4"}


def test_kwargs_invocation_supports_positional_only_parameters():
    def combine(a: int, /, b: int = 2, *, c: int = 3) -> int:
        return a * 100 + b * 10 + c

    assert _call_callback_with_kwargs(combine, {"a": 1, "b": 4, "c": 5}) == 145
    assert _call_callback_with_kwargs(combine, {"a": 1, "c": 5}) == 125


def test_kwargs_invocation_uses_positional_only_default_when_omitted():
    def greet(prefix: str = "hi", /, name: str = "world", *, punct: str = "!") -> str:
        return f"{prefix} {name}{punct}"

    assert _call_callback_with_kwargs(greet, {"name": "ada", "punct": "."}) == "hi ada."


def test_kwargs_invocation_still_raises_for_missing_required_positional_only():
    def req(a: int, /, b: int = 2) -> int:
        return a + b

    with pytest.raises(TypeError):
        _call_callback_with_kwargs(req, {"b": 3})


def test_kwargs_invocation_passes_through_without_positional_only():
    def kw_only(text: str = "a", *, times: int = 2) -> str:
        return text * times

    assert _call_callback_with_kwargs(kw_only, {"text": "ab", "times": 3}) == "ababab"
    assert inspect.signature(kw_only).parameters["times"].kind is inspect.Parameter.KEYWORD_ONLY
