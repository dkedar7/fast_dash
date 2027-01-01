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

from fast_dash import FastDash
from fast_dash.utils import _mpl_to_b64, _release_figures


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
    _release_figures(first)
    second = draw(5)

    assert second is not first
    assert len(second.axes[0].lines) == 1


def test_the_figure_is_closed_after_the_run():
    fig = plt.figure()
    plt.plot([1, 2, 3])

    _mpl_to_b64(fig)
    _release_figures([fig, "another output"])

    assert not plt.fignum_exists(fig.number)
    assert plt.get_fignums() == []


def test_rendering_the_same_figure_twice_still_works():
    # update_live and the agent drain can render one object more than once.
    fig = plt.figure()
    plt.plot([1, 2, 3])

    first = _mpl_to_b64(fig)
    _release_figures(fig)
    second = _mpl_to_b64(fig)

    assert first.startswith("data:image/png;base64,")
    assert first == second


def test_a_figure_pyplot_does_not_own_is_left_alone():
    from matplotlib.figure import Figure

    fig = Figure()
    fig.subplots().plot([1, 2, 3])

    assert _mpl_to_b64(fig).startswith("data:image/png;base64,")
    _release_figures(fig)


def test_a_yielded_figure_can_still_be_drawn_on():
    # A training curve that grows: each frame adds to the figure it yielded.
    counts = []

    def train(steps: int = 3) -> plt.Figure:
        for step in range(steps):
            plt.plot([0, step])
            counts.append(len(plt.gca().lines))
            yield plt.gcf()

    for _ in range(2):
        for frame in train(3):
            _mpl_to_b64(frame)
        _release_figures(frame)
    assert counts == [1, 2, 3, 1, 2, 3]


def test_a_run_over_mcp_closes_its_figure():
    def p(n: int = 10) -> plt.Figure:
        plt.plot(range(n))
        return plt.gcf()

    app = FastDash(callback_fn=p, mcp_server=True)
    with app.mcp_test_client() as client:
        assert client.call("invoke", {"n": 4})["ok"] is True
    assert plt.get_fignums() == []


def test_a_figure_made_before_the_app_stays_open():
    fig = plt.figure()

    def redraw(n: int = 3) -> plt.Figure:
        plt.figure(fig.number).clf()
        plt.plot(range(n))
        return fig

    FastDash(callback_fn=redraw)
    _release_figures(redraw(5))
    assert plt.fignum_exists(fig.number)
