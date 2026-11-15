# Dynamic locations: selection boundary

Milestone 8A, November 15, 2026. Pure selection and movement-guard code/tests;
**not yet Home/person/tracker entities or network sharing**. Countrywide CAP
remains independently implemented; no geographic alert filtering added.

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
- Final release cancels requests/timers and drops the cache. The request gate
  survives within the HA process, including Retry-After. A subsequent owner can
  therefore remain unavailable until the quiet interval ends, rather than fetch
  too soon or restore a value with a false fresh timestamp.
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

Next bounded task: **8B2 location adapter**. Resolve actual HA location sources,
subscribe to movement/availability/zone changes, invalidate old states before
awaiting work, and acquire/release the shared station runtime. Feed candidate eligibility
only from reviewed product support; do not turn the full saved research catalogue
into implicit nationwide support. Test movement, outages, expiry, request races,
multiple people sharing a station, overrides, unload/reload and restart through
real HA entities. Do not persist raw person coordinates in diagnostics or logs.

User-facing configuration and sustained/browser testing follow that adapter.
The code here provides the selection/invalid-completion contract, not proof that
those later runtime behaviours are already implemented.
