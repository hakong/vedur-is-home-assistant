# Dynamic locations: selection boundary

Milestone 8, November 15, 2026. The initial 8A selection policy is now connected
to shared polling (8B1) and Home/person/tracker entities (8B2), described below.
Countrywide CAP remains independent; no geographic alert filtering added.

| Decision | Initial policy |
| --- | --- |
| Location input | Standard numeric latitude/longitude. Unknown/unavailable source invalidates coordinates even if old attributes remain. No Tesla-specific parsing. |
| Person-zone fallback | Only when both coordinate attributes are absent; Home uses `zone.home`, other zone names must match uniquely. Invalid/partial coordinates do not become a zone guess. Trackers get no zone fallback. |
| Observation selection | Nearest reviewed, eligible product within **10 km**, whose baseline measurement is usable under its existing freshness contract. |
| Forecast selection | Independently select a reviewed chart product within **25 km**, whose forecast cache is usable. |
| Nearby fallback | Only within **2 additional km** of the nearest reviewed candidate and still inside the absolute cap. Report both nearest and chosen station, distance and fallback reason. |
| Explicit override | Only a reviewed candidate within the same absolute cap. Missing/out-of-range override becomes unavailable, never automatic substitution. |
| Sharing identity | `(product, station_id)`, not person name or coordinates. Observation and forecast products never share value caches. |
| Movement | Increment a binding generation when location/selection changes. Results for old generations, products or stations are rejected, including move-away-and-back and movement within the same station area. |

These distances are engineering limits, **not provider guarantees or proof of
representative weather**. They deliberately exclude the old 150 km approach.
Terrain, coastlines and elevation can make even a nearby station unrepresentative.
No altitude adjustment or weather interpolation is introduced. The saved public
location study demonstrates why nearest catalogue membership alone is inadequate;
the caller must supply reviewed capability and current availability separately.

The policy selects one whole station/product. It does not inspect individual
missing fields to assemble a composite observation. For the upcoming observation
adapter, temperature is the baseline usable measurement; missing wind/humidity
does not authorize borrowing those fields elsewhere. The adapter must recheck
the existing measurement/cache validity when presenting data, not freeze a
`usable` boolean indefinitely. Selection reasons and station metadata must remain
visible even when the selected product is unavailable.

## Tested and still required

Fourteen tests cover public Urridaholt/Akureyri coordinates with saved station
coordinates; all availability/movement inputs are explicitly synthetic. Tests
include invalid/missing coordinates, person zones and
ambiguous names, separate products, reviewed-only admission, overrides, both
distance limits, deterministic ties, conflicting catalogue rows, sharing keys,
movement and wrong-product/old-generation completions. Geometry also covers the
dateline and antipodal points. No private Home/GPS data is committed.

Final verification: **305 tests pass** in offline HA 2026.11.0; changed Python
passes Ruff. Existing HA/research resource warnings remain.

## 8B1: Shared station runtime

November 15: fixed observation and forecast entries now acquire a reference-counted
station/product runtime. This is the first part of 8B, not dynamic entities yet.

- Concurrent consumers share startup, cache, polling, expiry and request backoff.
  Observations and forecasts never share a cache, even for the same station ID.
- Unloading/reloading one entry cannot stop another consumer's request. Reload
  reuses existing data only while another owner remains; original age is unchanged.
- Final release cancels requests/timers and discards the publishable response.
  The request gate survives within the HA process, including Retry-After. The
  forecast content comparison also survives so an unchanged response cannot
  regain freshness on reacquisition. A new owner must check again before data
  is available.
- Cancelled startup/teardown, failed platform setup and HA shutdown clean up
  ownership; a replacement waits for previous teardown. Only reviewed IDs are
  admitted. No new station coverage, private coordinates or external calls added.

Validation adds synthetic concurrency/cancellation tests and loopback HTTP-to-HA
entry reload/unload tests for both products. Existing captured-response forecast
action and observation tests also run through the new runtime. This does not yet
test actual people moving: there are no location entities or subscriptions wired.
Full suite: **322 tests pass** in offline HA 2026.11.0 (17 added); changed Python
passes Ruff. Existing HA/research resource warnings remain. No pilot, production,
collector, GitHub or release changes.

## 8B2: Location entities

The setup menu now accepts one Home (`zone.home`), person or tracker source per
entry. Source identity and entity names stay stable when the destination changes.
The Reconfigure flow changes observation/forecast overrides without replacing
entity identities. People are explicitly selected, not automatically discovered.

| Output per location | Meaning |
| --- | --- |
| Eight measurement sensors | One selected observation station; existing units, periods and independent field freshness; no field filling |
| Hourly weather entity | Separate selected forecast station; current condition/temperature remain unknown, not measured-looking forecasts |
| Two selection diagnostics | Chosen/nearest stations and distances, fallback reason, candidate status/results; observation field statuses/times remain inspectable when values expire |

State events resolve coordinates and person-zone changes. Losing a location or
moving outside the old candidates withdraws their values before awaiting network
work. Pending acquisitions are cancelled; task identity and current candidate
membership reject superseded completions, including move-away-and-back races.
Reading values rechecks freshness; station expiry callbacks can select a nearby
usable backup without another request. Temperature remains the observation
baseline: missing wind alone does not switch stations or borrow wind elsewhere.

All candidates inside both distance limits are kept subscribed, including the
nearest while a backup is selected, so recovery is detected. This intentionally
costs background polling for the small eligible backup set, shared across all
consumers. Explicit overrides poll only that station/product within its absolute
cap. On setup or reload, the location entry takes coordinates from the official
active catalogue (shared 24-hour cache); there are no catalogue requests on
location changes. A candidate without valid coordinates is not selected. The
catalogue supplies positions only; it does not expand the reviewed station or
product lists.

Tests use real HA config flows, entities, registries, forecast actions, HTTP and
restart. Captured observations retain station IDs/times; the 1470 forecast example
is also captured. Other forecast locations, movements, revisions and failures
are labelled synthetic. Coverage includes sharing, bounds/overrides, per-field
expiry, no field mixing, independent forecast fallback, missing/ambiguous zones,
unavailable trackers, late replies, cancellation, reconfiguration and restart.
Raw person coordinates are neither stored in config entries nor exposed in
weather diagnostics; selected-station metadata intentionally still reveals the
weather location. No live person data is committed.

Verification: **346 tests pass** in offline HA 2026.11.0 (24 added); changed code
passes Ruff and formatting checks. Existing framework/research resource warnings
remain. Source entity IDs are fixed per entry in this pilot; a source entity ID
rename requires recreating its location entry, not automatic registry rebinding.

## 8C: Bounded acceptance review

November 16: reproduced and fixed two gaps in 8B2. Cancellation of a caller waiting
for location shutdown could interrupt cleanup; shutdown now has one independently
owned task that later callers join. When every candidate was stale, selection
diagnostics lost observation timestamps and forecast expiry reasons; new
`candidate_details`, keyed by station ID, retain those details without exposing
expired measurement values. Selected-station `field_statuses` remain compatible.

Six new offline HA regressions cover both failures, rapid moves away/back with
shared data or a station still closing, platform setup failure, and refused
platform unload. Rejoining a closed station cannot restore old values or bypass
its request gate. The diagnostic test advances time without another HTTP request.
Movement and failures are synthetic; the existing captured inputs are unchanged.

Verification: **352 tests pass** in offline HA 2026.11.0; changed Python passes
Ruff and formatting checks. Existing HA/research resource warnings remain.

This completes milestone 8's bounded backend scope: explicit Home/person/tracker
entries plus the independently tested [countrywide CAP pilot](CAP_PILOT.md).
Broader station coverage and geographically filtered alerts/notifications remain
deferred, not implicitly supported. Next is milestone 9: release-gap assessment,
browser usability and sustained isolated-pilot validation. No browser, persistent
pilot, production deployment or release approval is implied by this completion.
