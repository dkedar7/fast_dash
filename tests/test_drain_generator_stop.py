"""A yielding callback can be stopped at its next yield (#507).

The Stop button closes the generator, so the ``finally`` blocks of the
callback run, and the last value it produced stays the Run's result.
"""

from fast_dash.utils import _drain_generator


def test_a_run_without_a_stop_callable_is_unchanged():
    def job():
        yield "one"
        yield "two"

    assert _drain_generator(job()) == "two"


def test_the_generator_stops_at_the_next_yield():
    closed = []

    def job():
        try:
            yield "one"
            yield "two"
            yield "three"
        finally:
            closed.append(True)

    # Stop is pressed while the first value is on screen: the run ends at the
    # next yield, which is the last one the app shows.
    answers = iter([False, True])
    pushed = []

    result = _drain_generator(
        job(), push=pushed.append, stop=lambda: next(answers, True)
    )

    assert result == "two"
    assert pushed == ["one", "two"]
    assert closed == [True]


def test_a_stop_before_the_first_value_still_closes_the_generator():
    closed = []

    def job():
        try:
            yield "only"
            yield "never"
        finally:
            closed.append(True)

    result = _drain_generator(job(), stop=lambda: True)

    assert result == "only"
    assert closed == [True]


def test_a_callback_that_does_not_yield_is_returned_as_it_is():
    assert _drain_generator("plain value", stop=lambda: True) == "plain value"
