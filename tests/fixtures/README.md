# Weather API Fixtures

**Captured values are unchanged unless the test explicitly says otherwise.** Most fixtures contain selected rows, not entire responses. An archive SHA-256 identifies the original wire body; a decoded hash verifies the included decoded body when present. The full archive stays private.

| Fixture | What it proves |
| --- | --- |
| [Review cases](review_cases.json) | 19 real excerpts: revisions, differing periods, coded values, and error envelopes |
| [Observation coverage](observation-coverage.json) | 17 field/reason examples, including wind withdrawals and numeric corrections |
| [Station admission](station-admission.json) | Ten complete official API probe responses and four archived batch rows |
| [Forecast horizon](forecast-horizon.json) | Complete chart revisions for 1474 and a shorter hourly prefix for 6975 |
| [Measured rain evidence](observed-precipitation-final.json) | Late/incomplete windows, same-time revisions, old zeros, and counter decreases |
| [Post-launch chart](post-launch-forecast.json) / [expiry episode](post-launch-forecast-expiry.json) | Full bodies from the new website host, including one unchanged-content episode and recovery |
| [CAP wind warnings](cap-20261124.json) | Real message identities, timing, and Update references |

- Fixtures that include provenance retain request URL/ID, receipt time and original body hash. Shortened XML and JSON show shape, not guaranteed field semantics.
- Loopback HTTP tests preserve source timestamps and values. Some explicitly remap a station ID for a fixed test harness. Movement, clock changes, malformed replies and injected failures are labeled synthetic.
- Data is from the Icelandic Met Office. This project is unofficial.
