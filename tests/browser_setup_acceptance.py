"""Exercise stock HA setup and reconfiguration in a disposable Chromium session."""

import json
import time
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
    control = browser.wait(
        DEEP
        + VISIBLE
        + "return visible(arguments[0]).find(e=>e.textContent.trim()===arguments[1]);",
        selector,
        label,
    )
    browser.js("arguments[0].scrollIntoView({block:'nearest'});", control)
    browser.click(control)


def start_flow(browser, step, *, initial=False, group=None):
    if initial:
        click_text(browser, "ha-button", "Add integration")
        browser.type(
            browser.wait(
                DEEP
                + VISIBLE
                + "return visible('input').find(e=>e.placeholder.includes('brand'));"
            ),
            INTEGRATION,
        )
        click_text(browser, "button[part=control], [part=headline]", INTEGRATION)
    else:
        browser.call("url", {"url": BASE + CONFIG + "/integration/vedur_is"})
        if group is None:
            click_text(browser, "ha-button", "Add service")
        else:
            entry_action(browser, group, "Add location")
    click_text(browser, "ha-list-item, button, ha-md-list-item, ha-picker-item", step)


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
        # The chip moves the next Add button; allow the picker to close first.
        time.sleep(0.35)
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
        const row = all('ha-config-entry-row').find(e=>e.data?.entry?.entry_id===arguments[0]);
        return row?.shadowRoot.querySelector('ha-dropdown ha-icon-button[slot=trigger]');
        """,
        entry_id,
    )
    browser.js("arguments[0].scrollIntoView({block:'center'});", trigger)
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
            DEEP + "return text().includes('Multiple IDs in one choice');"
        )
        choice(browser, "Stations", "(1474)")
        choice(browser, "Stations", "(31475)")
        choice(browser, "Stations", "(4380)")
        choice(browser, "Stations", "(3471)")
        choice(browser, "Stations", "(3229)")
        browser.screenshot("setup-desktop-station-form")
        submit(browser)
        area_pickers = browser.wait(
            DEEP
            + VISIBLE
            + "const n=visible('ha-area-picker').length; return n===5 && n;"
        )
        browser.screenshot("setup-desktop-station-areas")
        finish_setup(browser)
        [group] = entries()
        group_id = group["id"]
        assert group["state"] == "loaded" and len(group["locations"]) == 5, group
        [fixed] = [
            row for row in group["locations"] if row["data"].get("station_id") == 1474
        ]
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

        diagnostic = request(
            f"{BASE}/api/diagnostics/config_entry/{group_id}", headers=headers
        )
        assert len(diagnostic["data"]["locations"]) == 5
        assert any(
            "hourly_precipitation" in row for row in diagnostic["data"]["locations"]
        )
        device_id = browser.call(
            "execute/async",
            {
                "args": [],
                "script": """
          const done = arguments[0];
          const hass = document.querySelector('home-assistant').hass;
          hass.callWS({type: 'config/device_registry/list'}).then(devices => {
            done(devices.find(device => device.identifiers.some(
              ([domain, id]) => domain === 'vedur_is' && id === 'location_station_31475'
            ))?.id);
          }, () => done(null));
        """,
            },
        )
        assert device_id, "Kauptun station device not found"
        browser.call("url", {"url": f"{BASE}/config/devices/device/{device_id}"})
        browser.wait(
            DEEP
            + "return text().includes('Service info') && text().includes('Vegager\u00f0in');"
        )

        start_flow(browser, "Home, person or device tracker", group=group_id)
        browser.wait(DEEP + "return text().includes('Weather for a location');")
        browser.screenshot("setup-desktop-home-form")
        submit(browser)

        def locations():
            return next(e["locations"] for e in entries() if e["id"] == group_id)

        def home_entry():
            return next(
                place
                for place in locations()
                if place["data"].get("source_entity_id") == "zone.home"
            )

        browser.wait(
            DEEP
            + "return all('ha-config-sub-entry-row').some(e=>e.data?.subEntry?.title==='Home');"
        )
        initial = home_entry()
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
        settings = browser.wait(
            DEEP
            + "const row=all('ha-config-sub-entry-row').find(e=>e.data?.subEntry?.subentry_id===arguments[0]);"
            "return row?.shadowRoot?.querySelector('ha-icon-button[slot=end]');",
            initial["id"],
        )
        browser.js("arguments[0].scrollIntoView({block:'center'});", settings)
        browser.click(settings)
        browser.wait(DEEP + "return text().includes('Choose stations');")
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

        start_flow(browser, "Home, person or device tracker", group=group_id)
        submit(browser)
        browser.wait(DEEP + "return text().includes('already configured');")
        assert len(entries()) == 1 and len(locations()) == 6
        browser.screenshot("setup-mobile-duplicate-home")

        start_flow(browser, "Iceland weather alerts")
        submit(browser)
        finish_setup(browser)
        [alerts] = [e for e in entries() if e["data"].get("cap_pilot")]
        state(browser, entry_entity(alerts, "_active"), {"state": "0"})
        state(browser, entry_entity(alerts, "_upcoming"), {"state": "0"})
        assert len(entries()) == 2

        start_flow(browser, "Weather stations", group=group_id)
        choice(browser, "Stations", "(1470)")
        choice(browser, "Stations", "(3470)")
        submit(browser)
        browser.wait(DEEP + "return text().includes('Also added:') && text().includes('Akureyri');")
        browser.screenshot("setup-mobile-multiple-stations")
        finish_setup(browser)
        browser.wait(
            DEEP
            + "return all('ha-config-sub-entry-row').some(e=>e.data?.subEntry?.title==='Reykjavík');"
        )
        [reykjavik] = [e for e in locations() if e["data"].get("station_id") == 1470]
        state(
            browser,
            entry_entity(reykjavik, "_hourly"),
            {
                "observation_station_id": 1470,
                "condition_source": "vedur_is_forecast",
            },
        )
        assert not any(uid.endswith("_official_synop") for uid in reykjavik["entities"])
        assert len(entries()) == 2 and len(locations()) == 8

        start_flow(browser, "Home and people", group=group_id)
        submit(browser)
        browser.wait(
            DEEP
            + "return all('ha-config-sub-entry-row').some(e=>e.data?.subEntry?.title==='Browser person');"
        )
        assert len(entries()) == 2 and len(locations()) == 9
        [person] = [
            entry
            for entry in locations()
            if entry["data"].get("source_entity_id") == "person.browser"
        ]
        state(
            browser,
            entry_entity(person, "_hourly"),
            {"source_entity_id": "person.browser"},
        )

        start_flow(browser, "Search or pick on map", group=group_id)
        browser.wait(DEEP + VISIBLE + "return visible('ha-selector-location').length;")
        browser.screenshot("setup-mobile-native-map")
        submit(browser)
        distances = browser.wait(
            DEEP
            + "const opts=all('ha-selector-select').find(e=>e.label==='Stations')?.selector?.select?.options;"
            + "return opts?.length && opts.slice(0,3).map(o=>parseFloat(o.label));"
        )
        assert distances == sorted(distances)
        browser.screenshot("setup-mobile-nearby-stations")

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
                    "station_area_pickers": area_pickers,
                    "ids_preserved": len(changed["entities"]),
                    "home_observation_station": changed["data"]["observation_override"],
                    "home_forecast_station": changed["data"]["forecast_override"],
                    "cap_feed": "current, no warnings",
                    "reykjavik": "AWS station 1470 and forecast condition",
                    "browser": browser.js("return navigator.userAgent;"),
                },
                indent=2,
            )
        )
        print("Passed real-browser setup, duplicate and reconfigure acceptance")


if __name__ == "__main__":
    main()
