# Side-by-side production comparison

The local `vedur_is_parallel` release (Vedur.is Weather Sources,
`0.2.0-beta.1`) was built from `a0fb348`. It is manually installed from a
HACS-layout package, not a published HACS release. The original `vedur_is`
component and both config entry IDs are unchanged. The release archive
passed an offline coexistence and unload check against v0.1.12, then both
domains were verified loaded in production HA 2026.11.3 after a config
check and one restart. No dashboard, automation or Recorder changes.

| Station | Observations | Measured hourly rain | Hourly forecast |
| --- | --- | --- | --- |
| Garðabær Urriðaholt (1474) | Yes | Yes | Yes |
| Garðabær Kauptún (31475) | Yes | Not admitted | Yes |
| Reykjavík (1470) | Yes | Not admitted | Added November 27 without restart |
| Akureyri Krossanesbraut (3471) | Yes | Yes | Verified for next build |
| Bakkagerði (4380) | Yes | Yes | Verified for next build |

Use five stations rather than adding the entire collector catalogue. The
capital-area stations provide a comparison with the legacy implementation.
Krossanesbraut and Bakkagerði extend geographic coverage and add more
verified wet/dry hours. Missing Bakkagerði wind is expected. No Home, person,
tracker or alert entries are duplicated.

Window: **November 27 09:18 UTC through December 2 09:18 UTC, 2026**.
Recorder captures 40 new observation sensors, three rain amounts and their
status sensors, two forecast status sensors, and 21 legacy fixed-station
measurements. It does not capture hourly forecast arrays. Check exact station,
field, source time, and normalized value against saved original AWS/detail
responses. Also check freshness, sub-hour versus full-hour semantics, missing
values, and legacy station substitutions separately. A collector match after
HA recorded the reading is not a mismatch: the requests run independently.
Do not compare a legacy rain rate with a measured amount.

The initial two-minute Recorder sample contained 36 numeric rewrite states;
all matched the archive, six only at a later poll. Both forecast diagnostics
were available. This checks that the comparison works, not five-day reliability.
Trial inventory, saved history and reports are local under ignored
`data/parallel-trial/`. The archive stays under the existing collector.
The one-time workstation timer `vedur-parallel-audit-20261202.timer` runs
December 2 at 09:30 UTC and writes `audit.json` there. Its reporting code is
frozen from `ac4c9d4`. The timer needs the workstation and user manager to
stay up; after a reboot Recorder can still be exported manually within its
30-day retention. The comparison does not stop or remove either integration.

## Hourly forecast snapshots

Reykjavík was added to the installed `0.2.0-beta.1` without changing the code
on production. The [forecast snapshot reader](parallel_forecasts.py) calls
HA's cached hourly action for Reykjavík, Urriðaholt and Kauptún every half hour
through December 2. The first capture at 09:40 UTC on November 27 had 69
points per station, all 207 matched independently captured chart replies,
including omissions and pressure. No extra Vedur.is request is made by the
reader. The full forecast arrays go into local `forecasts.jsonl`, not Recorder.

The replay checks whole same-station charts around each HA check, using
actual forecast valid times and the preceding interval for precipitation.
It reports changed-during-capture and unmatched revisions separately from
structural failures. These numbers test presentation, not forecast accuracy
against measurements. Production still uses the original comparison build
until the window closes; the next local build adds the two fixed forecasts.

The workstation timers are `vedur-parallel-forecast-samples.timer` (at 05
and 35 minutes past the hour, final sample December 2 at 09:05 UTC) and
`vedur-parallel-forecast-audit.timer` (December 2 at 09:35 UTC, writes
`forecast-audit.json`). Like the Recorder audit, these timers depend on the
workstation user manager remaining up. The earlier Recorder audit is unchanged.
