# Milestone 6C: wind evidence and contract

November 14, 2026. Study complete; wind sensors are **not implemented yet**.
Production, the isolated pilot and collector remain unchanged.

## Evidence and periods

Replayed the fixed November 12 snapshot: 3,022 official ten-minute batch polls for
36 stations, November 1-12. One transport failure, 3,021 successful responses.
Archived body checksums are verified before parsing. See the [108-row inventory](wind-inventory.csv),
[source excerpts and provenance](../tests/fixtures/wind-evidence.json), and
[reproducible study](wind_study.py). These are received-poll counts, including
repeats, not independent measurements or uptime percentages.

Parameter requests 108-111 establish the periods in both English and Icelandic.
The current [official ten-minute definitions][parameters] were also checked on
November 14 and agree for these fields.

| Field | Ten-minute product meaning | Hourly product difference |
| --- | --- | --- |
| `f` | Wind speed, 10-minute average, m/s | 10-minute average on the hour, not an hourly mean |
| `fg` | Highest 3-second wind value over 10 minutes, m/s | Highest 3-second value during the past hour |
| `d` | 10-minute average direction, degrees; 360 north, 90 east, 180 south, 270 west | 10-minute average on the hour |

A 3-second gust statistic over a 10-minute search window is neither a 3-second
current observation nor a 10-minute average. Do not substitute an hourly gust,
reconstruct a gust from mean wind, or label either as instantaneous. Duration is
documented; exact window boundary alignment is not independently established.

| Station / case | Captured result | Consequence |
| --- | --- | --- |
| 1474 Urriðaholt | All three numeric in 3,021 polls; 1,493 distinct times; p95 age 9.03 min; max 69 min; 22 polls at least 30 min old | Same bounded freshness policy as existing pilot is appropriate; old data still expires |
| 31475 Kauptún | All three numeric in 3,021 polls; p95 age 14.03 min | Does not establish a universal publication schedule |
| 3470 Akureyri police station | 2,971 numeric / 50 null per field; 13 late null-to-number transitions per field | Reprocess unchanged timestamps |
| 2862 Hornbjargsviti | Median observed step 30 min; p95 age 34.00 min | Do not generalise 1474 expiry to this station |
| 3229 | Mean and direction present; gust never numeric | Field capability is independent |
| 5960 | Gust present without mean in 80 polls | Missing mean does not imply missing gust |
| 2693 | All wind fields null in 1,401 rows; station omitted in 1,620 polls | Neither absence is zero wind |

26 stations supplied mean/direction at least once; 25 supplied gust. Seven were
always omitted; 4380 and 5316 always supplied null wind fields. No negative numeric
wind, out-of-range numeric bearing, gust below mean, numeric revision/withdrawal,
invalid type or future timestamp was found in this subset. Synthetic tests retain
these possibilities. Absence of a captured problem is not an upstream guarantee.

## Direction ambiguity: concrete responses

All requests below use the official `/weather/observations/aws/10min/latest`
batch endpoint with `parameters=all`; complete request URLs, receipt times and
body hashes are in the linked fixture. Selected fields are unchanged:

| Request / station / source time (UTC) | Response excerpt | Interpretation |
| --- | --- | --- |
| 125682 / 1474 / Nov 8 20:30 | `{"f":1.4,"fg":2.4,"d":0,"d_txt":"Calm"}` | Neither zero speed nor a trustworthy north bearing follows from this label |
| 174434 / 6472 / Nov 11 12:10 | `{"f":14.2,"fg":18.1,"d":0,"d_txt":"Calm"}` | Same conflict at substantial reported wind speed |
| 87235 / 1474 / Nov 6 18:20 | `{"f":0.0,"fg":0.3,"d":199,"d_txt":"SSW"}` | Zero reported mean can coexist with gust and nonzero direction |
| 50522 / 35116 / Nov 4 18:20 | `{"f":3.1,"fg":4.51,"d":360,"d_txt":"N"}` | Preserve documented north as 360; do not confuse with the provider's zero |
| 10118 -> 10215 / 3470 / Nov 2 13:40 | `{"f":null,"fg":null,"d":null}` -> `{"f":3.23,"fg":6.5,"d":126}` | Fields arrive later without a new source timestamp |

Across all stations, all 767 zero-direction polls had `d_txt: "Calm"`; **347** had
positive mean wind. At 1474 those positive-speed conflicts occurred in 50 polls,
and zero mean with nonzero bearing occurred in 20 polls. These counts include
repeats. Only the 16 compass labels, Calm and null were observed; no variable-wind
code was captured. The API definitions do not explain the conflicts or define a
calm threshold. Do not invent one, interpret zero as north, or infer variable wind
from `dsdev`. Provider clarification would be useful, but does not block speeds.

## Contract for implementation (6D)

- Keep the official ten-minute source and fixed station 1474, sharing the existing
  request. No hourly, XML or Gottvedur filling. Verify `basic` still returns all
  three fields; the preceding pilot's live responses did.
- Speed and gust: finite non-negative JSON numbers; m/s native and suggested
  display unit; HA `WIND_SPEED`, user overrides respected. Zero remains valid.
  Reject negative values with raw-value/time diagnostics, not clamping or an old
  nominal sample. Do not impose an arbitrary maximum speed. If gust is below mean
  in the same row, flag that relationship without recalculation or substitution.
- Direction: HA `WIND_DIRECTION`, degrees, no arithmetic statistics. Admit a
  finite bearing greater than zero through 360 only with valid positive mean
  speed in the **same row** and no Calm/variable/unrecognised direction text. Preserve
  raw `d` and `d_txt` in diagnostics. Missing text alone is not a contradiction.
  Zero bearing is unknown/ambiguous, not 0 degrees north. A zero same-row mean
  means no meaningful displayed direction; an absent/invalid mean cannot establish
  direction usability. Never use a cached mean to make this decision. New calm or
  ambiguous direction must not retain an old compass bearing as current.
- Nonstandard text (including a future variable code) requires explicit review;
  do not guess a compass mapping. Known compass labels remain raw diagnostic
  text, not a source for calculating bearings. This study has not established
  every rounding boundary for a numeric-versus-cardinal consistency check.
- Each field keeps independent source time, retention and expiry. For 1474 only:
  retain the 20/30-minute policy and two-minute skew tolerance; process revisions
  and withdrawals. Keep long-term statistics disabled during the pilot. Expose
  averaging/maximum periods separately; do not apply the existing one-minute
  temperature duration to wind.

[HA sensor documentation][ha] and the pinned HA 2026.11.0 runtime both have wind
speed and wind direction classes. HA explicitly advises unknown direction when
wind is too weak to measure it. Our exact-zero/ambiguous-code guard is a disclosed
conservative policy, not a claim to know each instrument's detection threshold.

Tests exercise captured counterexamples and analysis logic plus synthetic range,
type, missingness, revision, timestamp and HTTP/provider failures. They do not yet
prove new wind entities behave correctly in HA: that is the next work package.

Validation: 177 tests passed in pinned HA 2026.11.0 with external network disabled;
Ruff passed. Existing SQLite/HA framework resource warnings remain. This increment
adds research and tests only, not a live wind demonstration.

[parameters]: https://api.vedur.is/weather/parameters?url=/observations/aws/10min/latest&locale=en
[ha]: https://contributors.home-assistant.io/core/entities/sensor/
