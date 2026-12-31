"""#506: an agent's change reaches every open tab, and only where it belongs.

Each tab keeps the revision it last applied in a ``dcc.Store`` of its own
(``storage_type="memory"``), and the drains read the pending queues instead of
popping them, so one tab polling no longer takes the change from the others.
A page that loads after the change starts from its own defaults.
"""

import pytest

from fast_dash import DynamicDash, FastDash


def greet(name: str = "world") -> str:
    return f"Hello, {name}!"


def _drain_key(fd, store_id):
    """The callback key of the drain that writes ``store_id``."""
    for key, cb in fd.app.callback_map.items():
        if any(i["id"] == "_mcp_poll" for i in cb.get("inputs", [])) and any(
            store_id in str(o) for o in cb.get("output", [])
        ):
            return key
    raise AssertionError(f"no MCP drain writes {store_id}")


class Tab:
    """One open tab: its own HTTP session and its own last-applied revision."""

    def __init__(self, fd, store_id):
        self.fd = fd
        self.client = fd.app.server.test_client()
        self.key = _drain_key(fd, store_id)
        self.store_id = store_id
        self.seen = None
        self.ticks = 0
        self.outputs = [
            {"id": o.split(".")[0], "property": o.split(".")[1].split("@")[0]}
            for o in self.key.strip(".").split("...")
        ]

    def poll(self):
        """One Interval tick: what the tab is told to show, without the store."""
        self.ticks += 1
        r = self.client.post(
            "/_dash-update-component",
            json={
                "output": self.key,
                "outputs": self.outputs,
                "inputs": [
                    {"id": "_mcp_poll", "property": "n_intervals", "value": self.ticks}
                ],
                "state": [
                    {**st, "value": self.seen if st["id"] == self.store_id else None}
                    for st in self.fd.app.callback_map[self.key]["state"]
                ],
                "changedPropIds": ["_mcp_poll.n_intervals"],
            },
        )
        if r.status_code == 204:  # every output was no_update
            return {}
        assert r.status_code == 200, r.data
        body = r.get_json()["response"]
        self.seen = body.get(self.store_id, {}).get("data", self.seen)
        # Notices are their own queue and are not part of this tab's view.
        return {
            k: v
            for k, v in body.items()
            if not k.startswith("_mcp_seen") and k != "notification-container"
        }


def _open(fd, store_id, count=2):
    """``count`` tabs with a page already loaded (their first tick applied)."""
    tabs = [Tab(fd, store_id) for _ in range(count)]
    for tab in tabs:
        assert tab.poll() == {}  # a fresh page has nothing to apply
    return tabs


def _app(**kw):
    return FastDash(callback_fn=greet, mcp_server=True, **kw)


# --- inputs ---------------------------------------------------------------- #


def test_every_open_tab_shows_an_agent_input_change():
    fd = _app()
    with fd.mcp_test_client() as app:
        tab1, tab2 = _open(fd, "_mcp_seen_rev")
        app.set_input("name", "ann")
        assert tab1.poll()["name"]["value"] == "ann"
        assert tab2.poll()["name"]["value"] == "ann"


def test_a_tab_is_not_told_twice_about_the_same_change():
    fd = _app()
    with fd.mcp_test_client() as app:
        tab1, tab2 = _open(fd, "_mcp_seen_rev")
        app.set_input("name", "ann")
        assert tab1.poll()["name"]["value"] == "ann"
        assert tab2.poll()["name"]["value"] == "ann"
        assert tab1.poll() == {}  # applied: nothing left for this tab
        assert tab2.poll() == {}


def test_a_page_opened_after_the_change_starts_from_the_defaults():
    # The other half of #506: with no tab open the change used to wait and land
    # on the next visitor, who would find an agent's inputs in their form.
    fd = _app()
    with fd.mcp_test_client() as app:
        app.set_input("name", "secret-from-agent")
        late = Tab(fd, "_mcp_seen_rev")
        assert late.poll() == {}
        assert late.seen == fd._mcp_state.pending_inputs.revision


def test_a_change_the_tab_already_saw_does_not_overwrite_a_hand_edit():
    def both(name: str = "world", count: int = 1) -> str:
        return f"{name} {count}"

    fd = FastDash(callback_fn=both, mcp_server=True)
    with fd.mcp_test_client() as app:
        tab1, _tab2 = _open(fd, "_mcp_seen_rev")
        app.set_input("name", "ann")
        assert set(tab1.poll()) == {"name"}
        # The human now types into `count`; the agent changes `name` again.
        app.set_input("name", "bob")
        assert set(tab1.poll()) == {"name"}  # not `count`


# --- outputs --------------------------------------------------------------- #


def test_every_open_tab_shows_an_agent_output():
    fd = _app()
    with fd.mcp_test_client() as app:
        tab1, tab2 = _open(fd, "_mcp_seen_out_rev")
        app.invoke(inputs={"name": "ann"})
        shown1, shown2 = tab1.poll(), tab2.poll()
        assert shown1["output_output_1"]["children"] == "Hello, ann!"
        assert shown2["output_output_1"]["children"] == "Hello, ann!"
        assert "output-group-col" in shown1  # the pre-run gate cleared too
        assert tab1.poll() == {}


# --- DynamicDash forms ----------------------------------------------------- #


def _echo(**kwargs) -> str:
    return str(kwargs)


def test_every_open_tab_shows_an_agent_form():
    dd = DynamicDash(callback_fn=_echo, mcp_server=True)
    with dd.mcp_test_client() as app:
        tab1, tab2 = _open(dd, "_mcp_seen_specs_rev")
        app.set_form(
            [{"name": "skill", "type": "Slider", "props": {"min": 0, "max": 10}}]
        )
        assert "dyn-form" in tab1.poll()
        assert "dyn-form" in tab2.poll()
        assert tab1.poll() == {}


def test_a_page_opened_after_set_form_shows_the_agents_form():
    # The placeholder says "ask the agent to call set_form", so whoever opens
    # the page next has to find the form describe_app reports.
    dd = DynamicDash(callback_fn=_echo, mcp_server=True)
    with dd.mcp_test_client() as app:
        app.set_form([{"name": "skill", "type": "Slider"}])
        late1, late2 = (Tab(dd, "_mcp_seen_specs_rev") for _ in range(2))
        assert "skill" in str(late1.poll()["dyn-form"])
        assert "skill" in str(late2.poll()["dyn-form"])
        assert late1.poll() == {}
        # ...but not one that something else has since replaced.
        dd._mcp_state.set_current_specs([{"name": "other", "type": "Text"}])
        assert Tab(dd, "_mcp_seen_specs_rev").poll() == {}


# --- notices, rendering, and what the tabs report back --------------------- #


def test_every_open_tab_is_told_an_agent_did_it():
    fd = _app(agent_activity="notify")
    with fd.mcp_test_client() as app:
        app.set_input("name", "ann")
        state = fd._mcp_state
        first, second = state.read_notices(0), state.read_notices(0)
        assert first == second == (["An agent set name = \"ann\""], 1)
        assert state.read_notices(1) == ([], 1)
        assert state.read_notices(None) == ([], 1)


def test_an_idle_tick_sends_nothing():
    fd = _app()
    with fd.mcp_test_client() as app:
        app.set_input("name", "ann")
        tab = Tab(fd, "_mcp_seen_rev")
        tab.poll()
        assert tab.seen == 1
        tab.seen, before = 1, tab.client
        r = before.post("/_dash-update-component", json={
            "output": tab.key, "outputs": tab.outputs,
            "inputs": [{"id": "_mcp_poll", "property": "n_intervals", "value": 9}],
            "state": [{**st, "value": 1 if st["id"] == tab.store_id else 0}
                      for st in fd.app.callback_map[tab.key]["state"]],
            "changedPropIds": ["_mcp_poll.n_intervals"]})
        assert "name" not in (r.get_json() or {}).get("response", {})
        assert "_mcp_seen_rev" not in (r.get_json() or {}).get("response", {})


def test_a_change_is_never_lost_between_two_reads():
    import threading

    from fast_dash.mcp import PendingQueue

    queue, last = PendingQueue(), 20_000

    def write():
        for i in range(1, last + 1):
            queue["x"] = i

    writer = threading.Thread(target=write)
    writer.start()
    seen, shown = 0, None
    while writer.is_alive() or queue.revision > seen:
        changes, seen = queue.read(seen)
        shown = changes.get("x", shown)
    writer.join()
    assert shown == last


@pytest.mark.parametrize("kind", ["matplotlib", "pil", "dataframe"])
def test_each_tab_renders_the_same_output(kind):
    import pandas as pd
    import PIL.Image

    if kind == "matplotlib":
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        def make() -> plt.Figure:
            fig, ax = plt.subplots()
            ax.plot([1, 2, 3])
            return fig
    elif kind == "pil":
        def make() -> PIL.Image.Image:
            return PIL.Image.new("RGB", (4, 4), "red")
    else:
        def make() -> pd.DataFrame:
            return pd.DataFrame({"a": [1, 2]})

    def run(n: int = 1):
        return make()

    run.__annotations__["return"] = make.__annotations__["return"]
    fd = FastDash(callback_fn=run, mcp_server=True)
    with fd.mcp_test_client() as app:
        tab1, tab2 = _open(fd, "_mcp_seen_out_rev")
        assert app.invoke()["ok"]
        shown = tab1.poll()
        assert len(shown) == 2 and shown == tab2.poll()


def test_a_forgotten_tab_does_not_undo_an_edit_in_another():
    def both(name: str = "world", count: int = 1) -> str:
        return f"{name} {count}"

    fd = FastDash(callback_fn=both, mcp_server=True)
    client = fd.app.server.test_client()

    def report(name, count, changed):
        """The page tells the server its field values, as it does on a change."""
        r = client.post("/_dash-update-component", json={
            "output": "_mcp_mirror_store.data",
            "outputs": {"id": "_mcp_mirror_store", "property": "data"},
            "inputs": [{"id": "name", "property": "value", "value": name},
                       {"id": "count", "property": "value", "value": count}],
            "changedPropIds": changed})
        assert r.status_code == 200

    report("world", 1, [])                       # two pages load
    report("world", 1, [])
    report("world", 5, ["count.value"])          # someone types in tab 1
    report("ann", 5, ["name.value"])             # then both apply the agent's
    report("ann", 1, ["name.value"])             # change; tab 2 still has count=1
    assert fd._mcp_state.inputs == {"name": "ann", "count": 5}
