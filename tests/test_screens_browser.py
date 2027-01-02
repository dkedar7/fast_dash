"""The agent_screens example in a real browser: an agent rebuilds an open page.

Set FASTDASH_TEST_PICTURES to a folder to keep a picture of each step.
"""
import importlib.util
import os
from pathlib import Path

from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

from fast_dash import connect

EXAMPLE = Path(__file__).parents[1] / "examples" / "agent_screens"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"agent_screens_{name}", EXAMPLE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _field(name, prop="value"):
    return (By.CSS_SELECTOR, """[id='{"name":"%s","prop":"%s","role":"dyn-input"}']""" % (name, prop))


def test_an_agent_builds_and_refreshes_an_open_page(dash_duo):
    example, script = _load("app"), _load("agent")
    driver = dash_duo.driver
    driver.set_window_size(1280, 900)
    # The page redraws under us, so an element can go away between two looks.
    wait = WebDriverWait(driver, 20, ignored_exceptions=(
        NoSuchElementException, StaleElementReferenceException))

    def text(css):
        return driver.find_element(By.CSS_SELECTOR, css).text

    def picture(name):
        wait.until(lambda d: dash_duo._wait_for_callbacks())
        folder = os.environ.get("FASTDASH_TEST_PICTURES")
        if folder:
            import time
            time.sleep(5)                          # let notices fade and charts settle
            Path(folder).mkdir(parents=True, exist_ok=True)
            driver.save_screenshot(str(Path(folder) / f"{name}.png"))

    dash_duo.start_server(example.app.app)
    wait.until(lambda d: text("#dyn-screen-title") == "Sales trend")
    assert driver.find_elements(*_field("weekly_average", "checked"))
    picture("1-before-the-agent")

    with connect(dash_duo.server_url + "/mcp") as agent:
        # 1. The agent builds a screen on the open page, and runs it.
        assert agent.set_screen(**script.BUILD)["ok"]
        wait.until(lambda d: text("#dyn-screen-title") == script.BUILD["title"])
        assert not driver.find_elements(*_field("weekly_average", "checked"))
        assert agent.invoke(inputs={"drink": "Tea"})["ok"]
        wait.until(lambda d: "cups of tea in 14 days" in text("#dyn-outputs"))
        wait.until(lambda d: d.find_elements(By.CSS_SELECTOR, "#dyn-outputs .js-plotly-plot"))

        # 2. A person types a note. The agent can read it.
        note = driver.find_element(*_field("note"))
        note.send_keys("Order more tea bags")
        wait.until(lambda d: {i["id"]: i for i in agent.describe_app()["inputs"]}["note"][
            "current_value"] == "Order more tea bags")
        picture("2-the-agent-built-it")
        chart = driver.find_element(By.CSS_SELECTOR, "#dyn-outputs .js-plotly-plot")

        # 3. The agent changes the inputs and the layout under them.
        reply = agent.set_screen(**script.REFRESH)
        assert reply["ok"] and "note" in reply["kept_values"]
        wait.until(lambda d: text("#dyn-screen-title") == script.REFRESH["title"])
        assert driver.find_element(*_field("note")).get_attribute("value") == "Order more tea bags"
        assert not driver.find_elements(*_field("days"))
        assert "Smooth over a week" in text("#dyn-form")
        # The results stayed on the page: it is the very same chart, moved.
        assert driver.find_element(By.CSS_SELECTOR, "#dyn-outputs .js-plotly-plot") == chart
        assert "cups of tea in 14 days" in text("#dyn-outputs")
        table = driver.find_element(
            By.CSS_SELECTOR, """[id='{"role":"dyn-slot","slot":"B"}']""")
        assert not table.is_displayed()

        # 4. The person presses Run, and their note is used.
        note = driver.find_element(*_field("note"))
        note.send_keys(Keys.END, " today")
        wait.until(lambda d: d.find_element(*_field("note")).get_attribute("value").endswith("today"))
        wait.until(lambda d: dash_duo._wait_for_callbacks())
        driver.find_element(By.ID, "dyn-run").click()
        wait.until(lambda d: "Order more tea bags today" in text("#dyn-outputs"))
        assert "cups of tea in 30 days" in text("#dyn-outputs")
        picture("3-the-agent-refreshed-it")

        # 5. An agent's value shows in the field, and another function opens.
        assert agent.set_input("note", "Done")["ok"]
        wait.until(lambda d: d.find_element(*_field("note")).get_attribute("value") == "Done")
        assert agent.set_screen(function="compare_drinks")["ok"]
        wait.until(lambda d: text("#dyn-screen-title") == "Compare drinks")
        assert agent.invoke()["ok"]
        wait.until(lambda d: "Coffee sold the most" in text("#dyn-outputs"))
        picture("4-another-function")
