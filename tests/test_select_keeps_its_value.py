#!/usr/bin/env python
"""A single-select that is not Optional keeps the option it shows (#499).

Mantine's ``Select`` lets a click on the selected option deselect it by
default, so picking the value already shown blanked the field and the callback
ran with ``None`` for an input that has no ``None``.
"""
import enum
from typing import Annotated, Literal, Optional

import pytest

from fast_dash import FastDash, depends_on


def _select(app, index=0):
    component = app.inputs_with_ids[index].component
    assert type(component).__name__ == "Select"
    return component


def test_a_literal_default_cannot_be_deselected():
    def price(shipping: Literal["standard", "express"] = "standard") -> str:
        """Echo."""
        return shipping

    select = _select(FastDash(callback_fn=price))
    assert select.value == "standard"
    assert select.allowDeselect is False


def test_a_sequence_default_cannot_be_deselected():
    def pick(tea: str = ["green", "black"]) -> str:
        """Echo."""
        return tea

    select = _select(FastDash(callback_fn=pick))
    assert select.value == "green"
    assert select.allowDeselect is False


def test_an_optional_dropdown_keeps_its_clear_button():
    # None is a value an Optional input may hold, so it keeps the clear button
    # and the deselect a visitor uses to empty it (#487).
    def pick(size: Optional[Literal["small", "large"]] = None) -> str:
        """Echo."""
        return str(size)

    select = _select(FastDash(callback_fn=pick))
    assert getattr(select, "allowDeselect", None) is not False
    assert select.clearable is True


class Size(enum.Enum):
    SMALL = "small"
    LARGE = "large"


OPTIONS = ["small", "large"]


def test_every_dropdown_fast_dash_builds_keeps_its_option():
    def f(a: Size = Size.SMALL, b: Annotated[str, OPTIONS] = "small", c=OPTIONS,
          d={"small": 1, "large": 2}, e: str = depends_on("a", lambda a: OPTIONS)):
        """Echo."""
        return a

    app = FastDash(callback_fn=f)
    assert [_select(app, i).allowDeselect for i in range(5)] == [False] * 5


@pytest.mark.parametrize("hint, default", [
    (Optional[Literal["small", "large"]], "small"),
    (Optional[Size], Size.SMALL),
    (Optional[Annotated[str, OPTIONS]], "small"),
    (Optional[str], OPTIONS),
    (Optional[str], depends_on("other", lambda other: OPTIONS)),
])
def test_an_optional_dropdown_with_a_default_can_still_be_emptied(hint, default):
    def pick(size: hint = default, other: str = "x") -> str:
        """Echo."""
        return str(size)

    select = _select(FastDash(callback_fn=pick))
    assert select.clearable is True
    assert getattr(select, "allowDeselect", None) is not False
