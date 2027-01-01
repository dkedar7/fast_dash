"""A rendered matplotlib figure must not stay behind as pyplot's current one.

A callback that draws on the current figure and returns it --

    def p(n: int = 10) -> plt.Figure:
        plt.plot(range(n))
        return plt.gcf()

-- used to keep the figure alive after it was rendered, so the next run's
`plt.plot` drew on top of the previous run's line (#468).
"""

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pytest

from fast_dash.utils import _mpl_to_b64


@pytest.fixture(autouse=True)
def _no_leftover_figures():
    yield
    plt.close("all")


def test_each_run_starts_from_an_empty_figure():
    def draw(n=10):
        plt.plot(range(n))
        return plt.gcf()

    first = draw(10)
    _mpl_to_b64(first)
    second = draw(5)

    assert second is not first
    assert len(second.axes[0].lines) == 1


def test_the_figure_is_closed_after_it_is_rendered():
    fig = plt.figure()
    plt.plot([1, 2, 3])

    _mpl_to_b64(fig)

    assert not plt.fignum_exists(fig.number)
    assert plt.get_fignums() == []


def test_rendering_the_same_figure_twice_still_works():
    # update_live and the agent drain can render one object more than once.
    fig = plt.figure()
    plt.plot([1, 2, 3])

    first = _mpl_to_b64(fig)
    second = _mpl_to_b64(fig)

    assert first.startswith("data:image/png;base64,")
    assert first == second


def test_a_figure_pyplot_does_not_own_is_left_alone():
    from matplotlib.figure import Figure

    fig = Figure()
    fig.subplots().plot([1, 2, 3])

    assert _mpl_to_b64(fig).startswith("data:image/png;base64,")
