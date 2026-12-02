"""Exercise stock HA setup and reconfiguration in a disposable Chromium session."""

import json
from datetime import UTC, datetime

from tests.browser_acceptance import BASE, DEEP, OUTPUT, Browser, request

INTEGRATION = "Icelandic Met Office Weather"
CONFIG = "/config/integrations"
VISIBLE = """
function visible(selector) {
  return all(selector).filter(e => e.getClientRects().length > 0);
}
"""


def click_text(browser, selector, label):
    browser.click(
        browser.wait(
            DEEP
            + VISIBLE
            + "return visible(arguments[0]).find(e=>e.textContent.trim()===arguments[1]);",
            selector,
            label,
        )
    )


def start_flow(browser, step, *, initial=False):
    if initial:
        click_text(browser, "ha-button", "Add integration")
        browser.type(
            browser.wait(
                DEEP
                + VISIBLE
                + "return visible('input').find(e=>e.placeholder==='Search for a brand name');"
            ),
            INTEGRATION,
        )
        click_text(browser, "[part=headline]", INTEGRATION)
    else:
        browser.call("url", {"url": BASE + CONFIG + "/integration/vedur_is"})
        click_text(browser, "ha-button", "Add service")
    click_text(browser, "ha-list-item", step)


def submit(browser):
    click_text(browser, "ha-button", "Submit")


def finish_setup(browser):
    browser.click(
        browser.wait(
            DEEP
            + VISIBLE
            + "return visible('ha-button').find(e=>/^(skip and )?finish$/i.test(e.textContent.trim()));"
        )
    )


def choice(browser, label, option):
    control = browser.wait(
        DEEP
        + VISIBLE
        + """
        const select = visible('ha-selector-select').find(e=>e.label===arguments[0]);
        if (!select?.shadowRoot) return false;
        const radio = all('ha-radio-option',select.shadowRoot).find(e=>e.textContent.includes(arguments[1]));
        const add = select.shadowRoot.querySelector('ha-generic-picker ha-button');
        if (add) return {add};
        const dropdown = select.shadowRoot.querySelector('ha-combo-box,ha-select,ha-md-select,ha-dropdown,.select');
        return radio ? {radio} : dropdown ? {dropdown} : false;
        """,
        label,
        option,
    )
    if "radio" in control:
        browser.click(control["radio"])
        return
    if "add" in control:
        browser.click(control["add"])
        search = browser.wait(
            DEEP
            + VISIBLE
            + "return visible('ha-picker-combo-box').flatMap(e=>all('input',e.shadowRoot)).find(e=>e.getClientRects().length);"
        )
        browser.type(search, option.strip("()"))
        item = browser.wait(
            DEEP
            + VISIBLE
            + "return visible('ha-combo-box-item').find(e=>[e.item?.primary,e.primary,e.textContent,e.shadowRoot?.textContent].some(t=>typeof t==='string'&&t.includes(arguments[0])));",
            option,
        )
        browser.click(item)
        return
    browser.click(control["dropdown"])
    item = browser.wait(
        DEEP
        + VISIBLE
        + """
            return all('ha-dropdown-item, [role=option], vaadin-combo-box-item',
              arguments[1].shadowRoot).find(e=>
                e.getClientRects().length && e.textContent.includes(arguments[0])
              );
            """,
        option,
        control["dropdown"],
    )
    browser.js(
        "arguments[0].scrollIntoView({block: 'center', container: 'nearest'});", item
    )
    browser.click(item)


def state(browser, entity_id, expected):
    return browser.wait(
        """
        const state = document.querySelector('home-assistant')?.hass?.states[arguments[0]];
        if (!state) return false;
        return Object.entries(arguments[1]).every(([k, v]) =>
          (k === 'state' ? state.state : state.attributes[k]) === v
        ) && state;
        """,
        entity_id,
        expected,
    )


def entry_action(browser, entry_id, action):
    trigger = browser.wait(
        DEEP
        + """
        const suffix = 'config_entry=' + arguments[0];
        const row = all('ha-config-entry-row').find(e=>
          [...(e.shadowRoot?.querySelectorAll('a') ?? [])].some(a=>a.href.endsWith(suffix))
        );
        return row?.shadowRoot.querySelector('ha-dropdown ha-icon-button[slot=trigger]');
        """,
        entry_id,
    )
    browser.click(trigger)
    click_text(browser, "ha-dropdown[open] ha-dropdown-item", action)


def entry_entity(entry, suffix):
    [entity] = [name for uid, name in entry["entities"].items() if uid.endswith(suffix)]
    return entity


def main():
    tokens = json.loads((OUTPUT / "session.json").read_text())
    if (
        tokens["mode"] != "setup"
        or (
            datetime.now(UTC) - datetime.fromisoformat(tokens["created_at"])
        ).total_seconds()
        > 900
    ):
        raise RuntimeError("Start a fresh disposable browser fixture with --setup")
    headers = {"Authorization": "Bearer " + tokens["access_token"]}

    def entries():
        return request(
            "http://127.0.0.1:8138/control", {"scenario": "entries"}, headers=headers
        )

    assert entries() == [], "Setup automation must start with a blank Vedur registry"
    with Browser() as browser:
        browser.login(tokens)
        browser.call("url", {"url": BASE + CONFIG})
        start_flow(browser, "Weather stations", initial=True)
        browser.wait(
            DEEP + "return text().includes('Not all stations report every value');"
        )
        choice(browser, "Stations", "(1474)")
        browser.screenshot("setup-desktop-station-form")
        submit(browser)
        finish_setup(browser)
        [fixed] = entries()
        assert fixed["state"] == "loaded", fixed
        state(browser, entry_entity(fixed, "_temperature"), {"state": "8.9"})

        fixed_weather = entry_entity(fixed, "_hourly")
        state(
            browser,
            fixed_weather,
            {
                "state": "rainy",
                "condition_source": "vedur_is_forecast",
                "forecast_station_id": 1474,
                "temperature": 8.9,
            },
        )
        browser.js(
            "document.querySelector('home-assistant').dispatchEvent(new CustomEvent('hass-more-info',"
            "{detail:{entityId:arguments[0]},bubbles:true,composed:true}));",
            fixed_weather,
        )
        browser.wait(
            DEEP
            + "return all('more-info-weather').some(e=>e.shadowRoot?.textContent.includes('8.9') && text(e.shadowRoot).includes('9°'));"
        )
        browser.screenshot("setup-desktop-station-weather")

        start_flow(browser, "Home, person or device tracker")
        browser.wait(DEEP + "return text().includes('Weather for a location');")
        browser.screenshot("setup-desktop-home-form")
        submit(browser)
        finish_setup(browser)

        def home_entry():
            [home] = [
                entry
                for entry in entries()
                if entry["data"].get("source_entity_id") == "zone.home"
            ]
            return home

        initial = home_entry()
        assert initial["state"] == "loaded", initial
        assert initial["data"]["observation_override"] is None
        assert initial["data"]["forecast_override"] is None
        temperature = entry_entity(initial, "_temperature")
        weather = entry_entity(initial, "_hourly")
        state(browser, temperature, {"station_id": 1474, "state": "8.9"})
        state(
            browser,
            weather,
            {
                "state": "rainy",
                "condition_source": "vedur_is_forecast",
                "forecast_station_id": 1474,
                "temperature": 8.9,
            },
        )

        browser.call("goog/cdp/execute", {"cmd": "Network.enable", "params": {}})
        browser.call(
            "goog/cdp/execute",
            {"cmd": "Network.setCacheDisabled", "params": {"cacheDisabled": True}},
        )
        browser.call(
            "goog/cdp/execute",
            {
                "cmd": "Emulation.setDeviceMetricsOverride",
                "params": {
                    "width": 390,
                    "height": 844,
                    "deviceScaleFactor": 1,
                    "mobile": True,
                },
            },
        )
        browser.call("url", {"url": BASE + CONFIG + "/integration/vedur_is"})
        browser.wait(DEEP + "return text().includes('Home');")
        browser.screenshot("setup-mobile-integration")

        # Scope reconfiguration to the original entry, not another service.
        entry_action(browser, initial["id"], "Reconfigure")
        browser.wait(DEEP + "return text().includes('Reconfigure weather');")
        choice(browser, "Observation station", "(31475)")
        choice(browser, "Forecast station", "(1470)")
        browser.screenshot("setup-mobile-overrides")
        submit(browser)
        state(
            browser, temperature, {"station_id": 31475, "selection_reason": "override"}
        )
        state(
            browser,
            weather,
            {
                "forecast_station_id": 1470,
                "forecast_selection": "override",
                "observation_station_id": 31475,
            },
        )
        changed = home_entry()
        assert (
            changed["id"] == initial["id"]
            and changed["entities"] == initial["entities"]
        )
        assert changed["data"]["observation_override"] == 31475
        assert changed["data"]["forecast_override"] == 1470
        assert len(changed["entities"]) == 13

        start_flow(browser, "Home, person or device tracker")
        submit(browser)
        browser.wait(DEEP + "return text().includes('already configured');")
        assert len(entries()) == 2
        browser.screenshot("setup-mobile-duplicate-home")

        start_flow(browser, "Iceland weather alerts")
        submit(browser)
        finish_setup(browser)
        [alerts] = [e for e in entries() if e["data"].get("cap_pilot")]
        state(browser, entry_entity(alerts, "_feed_status"), {"state": "current"})
        state(browser, entry_entity(alerts, "_active"), {"state": "0"})
        state(browser, entry_entity(alerts, "_upcoming"), {"state": "0"})
        assert len(entries()) == 3

        start_flow(browser, "Weather stations")
        choice(browser, "Stations", "(1)")
        submit(browser)
        finish_setup(browser)
        [synop] = [e for e in entries() if e["data"].get("station_id") == 1]
        state(
            browser,
            entry_entity(synop, "_official_synop"),
            {
                "state": "rainy",
                "station_id": 1,
                "source_product": "official_synop",
            },
        )
        assert len(entries()) == 4

        start_flow(browser, "Home and people")
        submit(browser)
        finish_setup(browser)
        assert len(entries()) == 5
        [person] = [
            entry
            for entry in entries()
            if entry["data"].get("source_entity_id") == "person.browser"
        ]
        state(
            browser,
            entry_entity(person, "_hourly"),
            {"source_entity_id": "person.browser"},
        )

        start_flow(browser, "Search for a place")
        search_input = browser.wait(
            DEEP + VISIBLE + "return visible('input[name=query]').find(e=>!e.disabled);"
        )
        browser.type(search_input, "Þórsmörk")
        submit(browser)
        browser.wait(
            DEEP
            + "return all('ha-selector-location').find(e=>e.value?.latitude===63.6922);"
        )
        browser.screenshot("setup-mobile-native-map")
        submit(browser)
        distances = browser.wait(
            DEEP
            + "const opts=all('ha-selector-select').find(e=>e.label==='Stations')?.selector?.select?.options;"
            + "return opts?.length && opts.slice(0,3).map(o=>parseFloat(o.label));"
        )
        assert distances == sorted(distances)

        errors = [
            item
            for item in browser.call("log", {"type": "browser"})
            if item["source"] == "javascript" and item["level"] == "SEVERE"
        ]
        assert not errors, errors
        (OUTPUT / "setup-summary.json").write_text(
            json.dumps(
                {
                    "entries": len(entries()),
                    "ids_preserved": len(changed["entities"]),
                    "home_observation_station": changed["data"]["observation_override"],
                    "home_forecast_station": changed["data"]["forecast_override"],
                    "cap_feed": "current, no warnings",
                    "observed_weather": "SYNOP station 1, rain",
                    "browser": browser.js("return navigator.userAgent;"),
                },
                indent=2,
            )
        )
        print("Passed real-browser setup, duplicate and reconfigure acceptance")


if __name__ == "__main__":
    main()
