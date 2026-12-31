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
                    {"id": self.store_id, "property": "data", "value": self.seen}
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
            if k not in (self.store_id, "notification-container")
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
