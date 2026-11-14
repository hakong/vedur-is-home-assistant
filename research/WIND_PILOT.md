# Milestone 6D: wind in the isolated pilot

November 14, 2026. Implements the [wind contract](WIND_CONTRACT.md) at station
1474 only. Eighteen observation entities now share one five-minute request:
six measurements, each with separate observation time and data status.

- Speed and gust use m/s by default; HA unit overrides survive reload.
- Mean/direction periods are 600 seconds; gust is the maximum 3-second value
  over 600 seconds. No invented start/end boundaries or long-term statistics.
- Direction zero, Calm, zero/missing/invalid same-row mean, invalid bearings and
  unrecognised direction text produce unknown with explicit quality diagnostics.
  Fresh ambiguous direction supersedes an older bearing. Raw numeric direction,
  bounded source text and same-row speed remain visible on the status entity.
- Numeric speed/gust remain unchanged, including zero. Negative wind is rejected;
  gust below mean is flagged, not recalculated. No cached speed qualifies a bearing.
- Existing independent 20/30-minute retention/expiry and two-minute skew policy
  remain unchanged. New fields add no requests or fallback sources.

## Validation

187 tests passed in pinned HA 2026.11.0, external network disabled. Captured wind
excerpts pass through real loopback HTTP into HA, including late fields at unchanged
timestamps and zero mean with nonzero bearing/gust. Synthetic tests cover quality
rejection after usable data, missing mean, independent expiry, revisions/withdrawal,
future/older rows, fetch failure/hang, reload, restart and unit conversion.
The station 3470 late-field case is explicitly remapped to route the fixed pilot;
this does not establish general station admission. Ruff passed for changed code;
the wider repository has existing lint/resource warnings.

Live isolated HA at 16:07 UTC matched the official `parameters=basic` response
dated 16:00: mean 0.9 m/s, gust 1.5 m/s, direction 163 degrees (SSE). Provider,
source time and correct period metadata are visible. Production was not touched.

Next: pressure contract/implementation and a bounded representative-station
admission decision before closing milestone 6. No forecast or precipitation work
is bundled into this increment.
