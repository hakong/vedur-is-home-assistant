# Weather Alerts: Official CAP

Optional, countrywide alerts. Use the [official index](https://api.vedur.is/cap/capbroker/active/category/Met) and full messages for timing, references, text, and language. A summary alone doesn't establish whether an alert is public or a test.

| What HA shows | Rule |
| --- | --- |
| Active / upcoming count | Public, Actual meteorological alerts, counted once per phase; translations aren't separate warnings |
| Alert details | Requested language, otherwise English, otherwise the first available. Keep original severity and expose provider color and icon URL when present. Each count exposes its own highest color and severity. |
| Feed status / last successful check | Disabled by default on new installs. Valid empty index means zero; failed or partial snapshots make both counts unavailable. |

- Match sender, identifier, and sent time. Honour Update/Cancel references; `responseType: AllClear` is not a cancellation.
- Use effective time, onset, and exclusive expiry rather than urgency labels. No invented expiry. Phase transitions run independently of HTTP.
- Poll the index about every five minutes; cache full messages by identity. Backoff is 5/10/15 minutes, respecting longer Retry-After. A failed check makes counts unavailable; successful counts expire after 15 minutes without another valid snapshot.
- Not a notification service or local warning filter. No supersession memory across full HA restart.

## November 24-25 Wind Warnings

| Check | Result |
| --- | --- |
| [Nov 13 fixture](../tests/fixtures/cap-pilot-20261113.json) | 6 active, 8 upcoming; real Update chain, both languages, and an AllClear warning |
| [Nov 24 fixture](../tests/fixtures/cap-20261124.json) | Upcoming messages and a revised Central Highlands warning; a separate one-minute Update is replayed, not claimed as seen live |
| Nov 25 live HA run | 61 index polls, 96 details, 331 one-minute HA samples all matched reconstruction; Central Highlands activated at 18:00 and cleared at 23:00 UTC |

[HTTP-to-HA tests](../tests/test_cap_runtime.py) pair captured payloads with synthetic faults: test/cancel messages, malformed data, clock rollback, hangs, reload, and restart.
