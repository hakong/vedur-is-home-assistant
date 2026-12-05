"""Real Chromium acceptance against tests.browser_fixture, never production.

Uses system Chromium/ChromeDriver via W3C WebDriver (stdlib only). Generated
credentials/screenshots stay in ignored data/browser-acceptance. Run from repo.
"""

import base64
import json
import os
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

OUTPUT = Path(os.environ.get("VEDUR_BROWSER_OUTPUT", "data/browser-acceptance"))
BASE = "http://127.0.0.1:8137"
DRIVER = "http://127.0.0.1:9517"
ELEMENT = "element-6066-11e4-a52e-4f735466cecf"


def request(url, data=None, method=None, headers=None):
    body = json.dumps(data).encode() if data is not None else None
    req = Request(
        url,
        data=body,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    with urlopen(req, timeout=40) as response:
        return json.load(response)


class Browser:
    def __enter__(self):
        self.profile = tempfile.TemporaryDirectory(prefix="vedur-browser-")
        self.proc = subprocess.Popen(
            ["/usr/bin/chromedriver", "--port=9517", "--allowed-ips=127.0.0.1"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.session = None
        try:
            for _ in range(100):
                try:
                    request(DRIVER + "/status")
                    break
                except OSError:
                    time.sleep(0.1)
            result = request(
                DRIVER + "/session",
                {
                    "capabilities": {
                        "alwaysMatch": {
                            "browserName": "chrome",
                            "goog:chromeOptions": {
                                "binary": "/usr/bin/chromium-browser",
                                "args": [
                                    "--headless=new",
                                    "--no-sandbox",
                                    "--disable-dev-shm-usage",
                                    "--window-size=1440,1100",
                                    f"--user-data-dir={self.profile.name}",
                                ],
                            },
                            "goog:loggingPrefs": {"browser": "ALL"},
                        }
                    }
                },
            )["value"]
            self.session = result["sessionId"]
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def call(self, command, data=None, method=None):
        try:
            result = request(
                f"{DRIVER}/session/{self.session}/{command}", data, method
            )["value"]
        except HTTPError as err:
            result = json.load(err)["value"]
        if isinstance(result, dict) and "error" in result:
            raise RuntimeError(result)
        return result

    def js(self, script, *args):
        return self.call("execute/sync", {"script": script, "args": list(args)})

    def login(self, tokens):
        # Seed local test auth on an inert same-origin document.
        self.call("url", {"url": BASE + "/robots.txt"})
        self.js(
            "localStorage.setItem('hassTokens', JSON.stringify(arguments[0]));",
            {**tokens, "expires": int(time.time() * 1000) + 86400000},
        )

    def click(self, ref):
        self.call(f"element/{ref[ELEMENT]}/click", {})

    def type(self, ref, value):
        self.call(f"element/{ref[ELEMENT]}/value", {"text": value})

    def wait(self, script, *args, timeout=40):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if result := self.js(script, *args):
                return result
            time.sleep(0.2)
        self.screenshot("failure")
        print(
            self.js(
                DEEP
                + "return {url: location.pathname, text: all('*').filter(e => !e.children.length && !['STYLE','SCRIPT'].includes(e.tagName)).map(e => e.textContent).join(' ').slice(-4000)};"
            )
        )
        raise AssertionError(f"Browser wait failed: {script}")

    def screenshot(self, name):
        (OUTPUT / f"{name}.png").write_bytes(base64.b64decode(self.call("screenshot")))

    def __exit__(self, *_args):
        try:
            if self.session:
                request(f"{DRIVER}/session/{self.session}", method="DELETE")
        finally:
            self.proc.terminate()
            self.proc.wait(timeout=10)
            self.profile.cleanup()


DEEP = """
function all(selector, root = document) {
  const found = [...root.querySelectorAll(selector)];
  for (const el of root.querySelectorAll('*')) {
    if (el.shadowRoot) found.push(...all(selector, el.shadowRoot));
  }
  return found;
}
function text(root = document) {
  return all('*', root)
    .filter(e => !e.children.length && !['STYLE','SCRIPT'].includes(e.tagName))
    .map(e => e.textContent.trim()).filter(Boolean).join(' ');
}
"""


def main():
    tokens = json.loads((OUTPUT / "session.json").read_text())
    if (
        datetime.now(UTC) - datetime.fromisoformat(tokens["created_at"])
    ).total_seconds() > 900:
        raise RuntimeError(
            "Restart the disposable fixture: its synthetic clock is over 15 minutes old."
        )
    headers = {"Authorization": "Bearer " + tokens["access_token"]}
    summary = {}

    def control(scenario):
        return request(
            "http://127.0.0.1:8138/control", {"scenario": scenario}, headers=headers
        )

    def forecasts():
        return request(
            BASE + "/api/services/weather/get_forecasts?return_response",
            {"entity_id": tokens["weather"], "type": "hourly"},
            headers=headers,
        )["service_response"][tokens["weather"]]["forecast"]

    control("healthy")
    with Browser() as browser:
        browser.login(tokens)
        browser.call("url", {"url": BASE + "/weather-test/weather"})
        browser.wait(
            "return document.querySelector('home-assistant')?.hass?.states?.[arguments[0]];",
            tokens["weather"],
        )
        browser.wait(DEEP + "return all('hui-weather-forecast-card').length === 2;")

        def state(entity, value):
            return browser.wait(
                "const s = document.querySelector('home-assistant')?.hass?.states[arguments[0]]?.state; "
                "return typeof arguments[1] === 'number' ? Number(s) === arguments[1] : s === arguments[1];",
                entity,
                value,
            )

        def cards():
            return browser.js(
                DEEP + "return all('hui-weather-forecast-card').map(e => ({"
                "text:text(e.shadowRoot), points:e._forecastEvent?.forecast, "
                "items:e.shadowRoot.querySelectorAll('.forecast-item').length}));"
            )

        def healthy(name):
            browser.wait(
                DEEP + "return all('hui-weather-forecast-card').length === 2 && "
                "all('hui-weather-forecast-card').every(e=>e.shadowRoot.querySelectorAll('.forecast-item:not(.label-only)').length===5);"
            )
            rows = forecasts()
            assert len(rows) == 8, rows
            assert rows[0]["temperature"] == 9 and rows[0]["condition"] == "rainy"
            assert "precipitation" not in rows[0]
            assert rows[1]["precipitation"] == 0.2
            current = cards()
            assert "Unknown" not in current[0]["text"], current
            assert "Rainy" in current[1]["text"], current
            assert all(c["points"] == rows for c in current), current
            state(tokens["weather"], "rainy")
            assert browser.js(
                "return !('temperature' in document.querySelector('home-assistant').hass.states[arguments[0]].attributes);",
                tokens["weather"],
            )
            state(tokens["sensors"]["temperature"], "8.9")
            assert not browser.js(DEEP + "return all('hui-error-card').length;")
            assert browser.js(
                "return document.documentElement.scrollWidth <= innerWidth;"
            )
            browser.screenshot(name)
            summary[name] = current

        healthy("desktop-healthy")
        control("short_forecast")
        browser.wait(
            DEEP
            + "return all('hui-weather-forecast-card').every(e=>e._forecastEvent?.forecast?.length === 2 && !e.shadowRoot.querySelector('.forecast-item'));"
        )
        assert len(forecasts()) == 2
        summary["short_forecast_hidden_by_ha"] = cards()
        browser.screenshot("desktop-short-forecast")
        control("mixed_steps")
        browser.wait(
            DEEP
            + "return all('hui-weather-forecast-card').every(e=>e._forecastEvent?.forecast?.length === 4 && "
            "e.shadowRoot.querySelectorAll('.forecast-item:not(.label-only)').length === 4);"
        )
        rows = forecasts()
        times = [datetime.fromisoformat(point["datetime"]) for point in rows]
        assert [(b - a).total_seconds() for a, b in pairwise(times)] == [
            3600,
            10800,
            21600,
        ]
        assert all("precipitation" not in point for point in rows[2:])
        displayed = cards()
        assert all(card["points"] == rows for card in displayed), displayed
        summary["mixed_steps"] = displayed
        browser.screenshot("desktop-mixed-steps")
        control("healthy")
        healthy("desktop-full-forecast-restored")
        # Disable HTTP cache and perform a complete navigation, not client routing.
        browser.call("goog/cdp/execute", {"cmd": "Network.enable", "params": {}})
        browser.call(
            "goog/cdp/execute",
            {"cmd": "Network.setCacheDisabled", "params": {"cacheDisabled": True}},
        )
        browser.call("refresh", {})
        healthy("desktop-cold-reload")

        browser.js(
            "document.querySelector('home-assistant').dispatchEvent(new CustomEvent('hass-more-info',"
            "{detail:{entityId:arguments[0]},bubbles:true,composed:true}));",
            tokens["weather"],
        )
        browser.wait(
            DEEP
            + "return all('more-info-weather').some(e=>text(e.shadowRoot).includes('9°'));"
        )
        browser.screenshot("desktop-weather-dialog")
        summary["weather_dialog"] = browser.js(
            DEEP + "return all('more-info-weather').map(e=>text(e.shadowRoot));"
        )
        browser.call("refresh", {})
        healthy("desktop-dialog-closed")

        control("rejected")
        state(tokens["sensors"]["humidity"], "unknown")
        state(tokens["sensors"]["wind_direction"], "unknown")
        state(tokens["sensors"]["wind_speed"], 2)
        browser.screenshot("desktop-rejected")
        summary["rejected"] = browser.js(
            "const s=document.querySelector('home-assistant').hass.states; "
            "return Object.fromEntries(arguments[0].map(k=>[k,s[k]]));",
            [tokens["sensors"]["humidity"], tokens["sensors"]["wind_direction"]],
        )
        for item in summary["rejected"].values():
            assert item["attributes"]["data_status"] == "quality_rejected", item
            assert item["attributes"]["quality_flags"], item
        assert (
            summary["rejected"][tokens["sensors"]["humidity"]]["attributes"][
                "rejected_value"
            ]
            == 101
        )

        control("expired")
        state(tokens["sensors"]["temperature"], "unavailable")
        state(tokens["weather"], "unavailable")
        browser.wait(
            DEEP
            + "return all('hui-weather-forecast-card').every(e=>e.shadowRoot.querySelector('.unavailable'));"
        )
        # HA rejects service calls targeting unavailable entities; inspect the
        # existing subscription instead, which must have discarded its old list.
        browser.wait(
            DEEP
            + "return all('hui-weather-forecast-card').every(e=>e._forecastEvent?.forecast === null);"
        )
        browser.screenshot("desktop-expired")
        summary["expired"] = cards()

        control("missing")
        state(tokens["observation_status"], "invalid_location")
        browser.screenshot("desktop-missing-location")
        summary["missing_location"] = browser.js(DEEP + "return text();")
        control("healthy")
        healthy("desktop-recovered")
        before = list(tokens["sensors"].values()) + [tokens["weather"]]
        control("reload")
        # Restarting ownership does not discard still-valid data or renew its age.
        state(tokens["weather"], "rainy")
        healthy("desktop-integration-reloaded")
        assert browser.js(
            "return arguments[0].every(id=>!!document.querySelector('home-assistant').hass.states[id]);",
            before,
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
        browser.call("refresh", {})
        healthy("mobile-cold-load")
        browser.call(
            "goog/cdp/execute",
            {
                "cmd": "Network.emulateNetworkConditions",
                "params": {
                    "offline": True,
                    "latency": 0,
                    "downloadThroughput": -1,
                    "uploadThroughput": -1,
                },
            },
        )
        # CDP throttling does not close already established WebSockets. Close
        # this browser's socket explicitly, leaving the HA server running.
        browser.js(
            "document.querySelector('home-assistant').hass.connection.socket.close();"
        )
        browser.wait(
            "return document.querySelector('home-assistant')?.hass?.connection.connected === false;"
        )
        browser.screenshot("mobile-disconnected")
        browser.call(
            "goog/cdp/execute",
            {
                "cmd": "Network.emulateNetworkConditions",
                "params": {
                    "offline": False,
                    "latency": 100,
                    "downloadThroughput": 1000000,
                    "uploadThroughput": 1000000,
                },
            },
        )
        browser.wait(
            "return document.querySelector('home-assistant')?.hass?.connection.connected === true;"
        )
        healthy("mobile-reconnected")
        browser.call("refresh", {})
        healthy("mobile-slow-cold-load")
        control("missing")
        state(tokens["observation_status"], "invalid_location")
        browser.screenshot("mobile-missing-location")
        control("healthy")
        healthy("mobile-recovered")
        summary["browser_version"] = browser.js("return navigator.userAgent;")
        summary["console"] = browser.call("log", {"type": "browser"})
        errors = [
            item
            for item in summary["console"]
            if item["source"] == "javascript" and item["level"] == "SEVERE"
        ]
        assert not errors, errors
        (OUTPUT / "browser-summary.json").write_text(json.dumps(summary, indent=2))
        print("Browser acceptance passed: " + ", ".join(summary))


if __name__ == "__main__":
    main()
