# Observation admission expansion

Milestones 2/6, November 17, 2026. **Eight observation stations; five forecast
stations.** No expiry changes, field filling or production deployment.

## Admitted stations

The [14-day replay](OBSERVATION_COVERAGE.md) establishes repeated ten-minute
source progress for these candidates. Temperature had no stale poll evaluations
under the existing policy, but that is neither guaranteed uptime nor instrument
certification. Other fields remain independently checked and may be missing or
quality-rejected. The existing four stations remain admitted.

| Added ID | Station / provider | Evidence and purpose |
| --- | --- | --- |
| 1470 | Reykjavik / IMO | 2,017 distinct temperature times; all eight fields seen; central Reykjavik observations, not an alias merge with staffed station 1 |
| 3471 | Akureyri - Krossanesbraut / IMO | 2,016 times; all eight fields seen; nearby alternative to 3470 within the existing 2 km extra-distance limit |
| 4380 | Bakkagerdi / IMO avalanche monitoring | 2,013 times; only temperature among our eight fields; validates useful sparse coverage without borrowing values |
| 5960 | Hallormsstadahals / Landsnet | 1,998 times; all eight fields seen; another operator and eastern highland location |

The existing limits stay unchanged: observations within 10 km, fallback at most
2 km farther than the nearest candidate, and 20-minute current / 30-minute hard
expiry. Distance alone does not establish representative terrain/elevation.
Selection uses usable temperature to choose one whole observation station; it
does not optimise each field independently. An override never silently falls back.

## Individual API checks

Ten read-only requests on November 17 around 07:27 UTC, spaced two seconds apart,
with no retries: `parameters=all` batch, four individual `parameters=basic`
requests, another batch, and four station metadata requests. All returned HTTP
200. Every used field, its type/presence, and `time` matched **both** batches.
Names, IDs, owners, station types and coordinates matched campaign metadata.

Example individual request:
`https://api.vedur.is/weather/observations/aws/10min/latest?parameters=basic&station_id=3471`

| Individual station | Original source time (UTC convention) | Selected response fields |
| --- | --- | --- |
| 1470 | 2026-11-17T07:20:00 | `t=2.0`, `f=7.15`, `fg=11.34`, `p=991.82`, `ps=984.26` |
| 3471 | 2026-11-17T07:20:00 | `t=-9.66`, `f=0.25`, `fg=1.24`, `rh=86` |
| 4380 | 2026-11-17T07:20:00 | `t=-0.16`, `rh=null`, `f=null`, `fg=null`, `p=null`, `ps=null` |
| 5960 | 2026-11-17T07:20:00 | `t=-5.2`, `f=7.12`, `fg=8.77`, `p=998.84`, `ps=928.68` |

[Evidence](../tests/fixtures/station-admission.json) keeps exact public response
bodies, URLs, receive times and SHA-256 hashes, plus original-row excerpts from
archived batch request 1. [Probe/export code](station_admission.py) distinguishes
missing/null/zero and rejects invalid or ambiguous envelopes. `--from-capture`
exports existing evidence without issuing requests. This bounded parity check
does not prove that batch and individual responses will always agree; runtime
still uses only the individual product, reprocessing every response and retaining
its original measurement age.

## Runtime acceptance

- Original individual responses pass through HTTP, config flow, parser, field
  state and real HA sensors without remapping station IDs or numbers. Tests check
  source times, owner metadata, unknown sparse fields and registry IDs after reload.
- Observation and forecast allowlists are explicitly independent. Previously the
  forecast dictionary expanded the entire observation dictionary; that coupling
  would have accidentally granted forecast admission to every addition.
- Around Akureyri, two people share requests; expiry selects the bounded backup,
  and recovery returns to the nearest station. Fresh humidity at an unselected
  station cannot fill expired humidity at the selected station.
- Moving between Reykjavik and Hallormsstadahals preserves entity identity and
  releases old-place ownership. No distant station is fetched to hide expiry.
- Bakkagerdi provides temperature while other fields remain unknown. Its forecast
  is unavailable because there is no admitted forecast station within 25 km;
  observation admission is not evidence for automatic forecast admission.

Verification: **373 tests pass** in offline HA 2026.11.0 (nine added tests);
changed Python passes Ruff/format checks, and English translation JSON matches
the source strings. Existing framework/research resource warnings remain. No
browser or sustained-live acceptance is claimed. Only the ten bounded evidence
requests contacted the live API; no collector, production or GitHub changes.

The original 20/30-minute policy is intentionally **not** expanded to fit 30/60-minute
stations. Those remain outside this bounded pilot; any later admission needs a
separately labelled retention policy and acceptance of the resulting age, not an
expiry learned from outages. This is an explicit deferral, not a barrier to
validating the forecast product next.

Next: replay the final forecast archive and assess faithful exposure of its
3/6-hour horizon, interval boundaries and missing fields. Do not resample into
invented hourly weather or infer unverified rain amounts. Further UI work remains
deferred; a sustained pilot and production migration still require approval.
