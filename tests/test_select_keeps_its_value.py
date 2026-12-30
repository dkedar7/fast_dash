#!/usr/bin/env python
"""A single-select that is not Optional keeps the option it shows (#499).

Mantine's ``Select`` lets a click on the selected option deselect it by
default, so picking the value already shown blanked the field and the callback
ran with ``None`` for an input that has no ``None``.
"""
from typing import Literal, Optional

import pytest

from fast_dash import FastDash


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
