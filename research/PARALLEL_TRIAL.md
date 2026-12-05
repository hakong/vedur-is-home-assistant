# Side-by-side production comparison

## December 4 to 11 station comparison

The comparison runs from **December 4, 20:33 UTC** to **December 11,
20:33 UTC** and started on `0.2.0rc5`. Nine fixed stations were added through
the existing service's Add location flow, joining Urriðaholt and Kauptún in an
11-station comparison.
No existing locations were removed or reconfigured, and setup did not restart HA.

| Coverage | Stations |
| --- | --- |
| Capital-area reference and road station | Urriðaholt (1474), Kauptún (31475) |
| Coastal and inland stations with varied field and rain coverage | Krossanesbraut (3471), Bakkagerði (4380), Gjögur (2693), Laufbali (6472) |
| Slower reports and unavailable products | Sandbúðir (6975), Blönduvirkjun (3229) |
| Other operators and exposure | Hallormsstaðaháls (5960), Reykjanesviti (31640) |
| Staffed condition report | Stykkishólmur (178) |

The initial ten forecast responses returned 67 to 70 hourly points; the
Blönduvirkjun observation sensors worked without advertising a forecast. Keep
the distinction between a missing product, an unavailable reading, and a
complete dry hour in the comparison. Use exact station/field/time joins for
observations, physical instrument and interval end for rain, and compare a
forecast snapshot with whole archived chart revisions. Independent poll times
can miss a revision, which should be counted separately from a value mismatch.

The private inventory and starting snapshot are under
`data/parallel-trial/soak-20261204/`. Recorder retains measurements for 30 days;
`vedur-rc5-soak-forecasts.timer` reads cached forecast arrays every six hours
through December 11 while the workstation is up. The collector remains
independent. No changes to the legacy integration, CAP setup, or dashboards.

**December 5 rollout:** The comparison switched to `0.2.0rc6` after a restart
requested at 08:37:23 UTC and verified at 08:38:59 UTC. The first `rc6` snapshot
at 08:39 had 99 points for each of the ten forecast stations. Compare pre-rollout
snapshots against the hourly prefix and post-rollout snapshots against all
original forecast times. Treat the restart and cadence relearning separately
from provider gaps. The exact cutoff is saved locally in `rollout-rc6.json`.

## November trial

After the trial window, the comparison slot was upgraded to `0.2.0rc3`
(source `c910d72`) on December 2 at 17:52 UTC. All 11 comparison entries
and 132 enabled entity IDs were retained. The original `vedur_is` remained
on `0.1.12`. Do not include later rc3 samples in the beta.1 comparison.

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
against measurements. The original comparison build stayed installed through
the end of the trial window.

The workstation timers are `vedur-parallel-forecast-samples.timer` (at 05
and 35 minutes past the hour, final sample December 2 at 09:05 UTC) and
`vedur-parallel-forecast-audit.timer` (December 2 at 09:35 UTC, writes
`forecast-audit.json`). Like the Recorder audit, these timers depend on the
workstation user manager remaining up. The earlier Recorder audit is unchanged.

## Interim comparison, November 28

Production evidence through 16:35 UTC, about 31 hours into the trial. The
legacy and rewrite forecasts were also fetched together from the HA cache
at 16:37 UTC. These checks did not change either installation.

| Product | Result |
| --- | --- |
| AWS observations | All 6,343 numeric rewrite states matched the exact station, field and observation time in the raw archive. Of those, 3,544 first matched at a later collector poll. The legacy sensors agreed on all 3,736 shared station/field/time combinations. Six legacy records used Kauptún in place of Urriðaholt. At first recording of each shared measurement, the rewrite was typically 6m32s earlier at Urriðaholt and 1m50s earlier at Kauptún, but 2m16s later at Reykjavík (median per station). |
| Measured precipitation | All 181 numeric states matched the corresponding complete, six-reading hour in the archive. Urriðaholt: 33 distinct hours, 24 wet. Krossanesbraut: 33, one wet. Bakkagerði: 22, six wet, with four transitions to unavailable; the detail replies lacked a complete hour at those gaps. The expiry transitions were within 0.2 seconds of the configured limit. The old rain rate is not the same product or unit. |
| Hourly forecasts | 146 of 147 station snapshots matched whole archived charts (10,007 matched points). At 16:37 all 204 overlapping points agreed on temperature, wind speed after unit conversion, and condition. The rewrite returned 68 consecutive hourly points per station; the legacy list also contained 27 three- or six-hour steps per station. The rewrite withheld the first precipitation amount (chart lacked its preceding row) and two calm wind directions. |
| CAP alerts | The rewrite is not running an alert entry on production. Replayed 376 official CAP index replies using the saved details, eight with some detail first captured later. At 16:37 the legacy sensor's five IDs matched the latest index (request `133819`). The rewrite classified all five as upcoming and none as active. Legacy includes both phases in one count; 15 of 16 recorded states included upcoming alerts. This is an archive replay of the rewrite, not a live side-by-side alert test. |

The unmatched Reykjavík forecast at 11:05 UTC is consistent with sampling a
chart rollout. The 10:50 chart (request `128084`) matches every field except the
omitted 12:00 precipitation zero, and contains an 11:00 predecessor. The 11:04
chart (`128273`) had dropped that predecessor and revised the forecast values.
The successful HA check was at 11:02, between those captures, so neither reply
verifies the exact chart HA received. Do not count this as an established parser
error. In the later three-station comparison, requests `133221`, `133223` and
`133276` independently confirm the first-row precipitation omission.

The revised checker reports the 11:05 sample as `unverified_first_interval`:
all other hourly values agree with the earlier chart, but the omitted first
amount is not verified. Exact matches are still 146 of 147. The scheduled audit
remains pinned; use the revised checker for a supplementary reading of its
saved snapshots.

Bakkagerði's unavailable periods do not justify a longer retry or filling
missing samples with zero. For example, the November 28 hour ending 15:00
had no complete detail response in five archive checks, including the last
check around minute 83. The website summary eventually showed zero (request
`133462`), which does not establish that all six underlying readings were
numeric. Keep amounts unavailable when the detail feed cannot verify them.

The `interim-20261128-*` history, snapshots and audit results are local under
`data/parallel-trial/`. This checks source fidelity, not whether the forecast
predicted the subsequently observed weather. The full-window audits remain
scheduled for December 2.
