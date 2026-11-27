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
| Reykjavík (1470) | Yes | Not admitted | |
| Akureyri Krossanesbraut (3471) | Yes | Yes | |
| Bakkagerði (4380) | Yes | Yes | |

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
