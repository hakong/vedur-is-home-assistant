# Archive Re-Review

**What changed the design:** The fastest usable observations, the richest forecasts, and trustworthy rain periods come from different products. Keep their station, timestamp, and meaning separate.

## Evidence Checked

| Snapshot | Verified | Scope |
| --- | --- | --- |
| Nov 12, 10:47:55 UTC | 191,765 requests; 66,416 response bodies passed size/SHA-256 checks | 40 locations; 584 station/product and 13,183 field profiles |
| Nov 27, 08:22 UTC | 101,885 requests; 37,971 compressed bodies (154 MiB) | Post-launch campaign, 36 physical and four virtual sites |

[Chronological audit](audit.py) keeps repeats, errors, and revisions as distinct events. [Captured responses](../tests/fixtures/review_cases.json) preserve URL, request ID, receipt time and original body hash. Integrity does not establish meteorological correctness.

## Findings That Affect the Rebuild

| Product | What the evidence showed | Result |
| --- | --- | --- |
| AWS temperature | Urriðaholt median first-seen age: AWS **3.46 min**, website **13.80 min**, XML **8.64 min** | Use AWS for basic measurements; keep original observation times. |
| Slow or irregular AWS | Hornbjargsviti had a 30-minute median observation step; outages at Gjögur much longer | Learn from consistent distinct readings, not an outage. |
| Pressure and gust | Same units can hide different reference levels or averaging windows | Keep definitions separate; no cross-product fill. |
| Website rain | Published hours sometimes preceded complete detail | Use verified completed intervals, never former gauge counters or partial sums. |
| Conditions | Explicit chart night icons; sparse staffed observations | Preserve explicit icons and distinguish observed condition from forecast. |
| Forecast timing | Chart valid time and model label, not issuance | Preserve original times and distinguish successful check from model freshness. |

## November 27 Collector Check

| Replay | Evidence |
| --- | --- |
| AWS | 1,235 polls, 355,680 field checks. Urriðaholt T/wind current in 1,234 polls; one retained through HTTP 404. |
| SYNOP | 177 of 3,702 sampled station replies had current or retained supported conditions. |
| Chart | 17,000 polls: 14,840 available, 2,125 empty, 35 expired in one shared event under the earlier expiry policy. |
| Rain | All 71,557 official rows had null `r`. Of 1,492 numeric website station-hours, 927 matched complete detail on receipt, another 26 matched later; no observed mismatch. |
| CAP | 122 full messages passed identity validation. Live test matched 331 HA samples, including scheduled onset/expiry. |

- **Collector gap vs station gap:** An HTTP 404 caused a 190-minute capture gap before the route-retry fix. That says nothing about station cadence. The archive also had 13,167 website HTTP 200/JSON 404s and 970 expected empty CAP 204s.
- **Verification vs prediction:** On Nov 26, Urriðaholt's 18:00 forecast was **11 m/s**, the same-time observed mean **5.9 m/s**. HA matching the chart would not make the prediction match reality.
- **No hindsight:** Nov 25 rain ending 18:00 first showed **1.1 mm** in the table at 18:08; six details confirmed it at 18:15. Later captures don't prove what a live client knew earlier.

[API quirks and examples](API_QUIRKS.md) · [Current readiness and issue checks](CORE_READINESS.md) · [Production comparison](PARALLEL_TRIAL.md).
