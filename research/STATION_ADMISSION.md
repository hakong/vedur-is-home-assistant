# Station Expansion: Evidence, Not a Permanent List

The November 17 expansion used four stations to test broader coverage. The current selector uses provider catalogues; these are regression cases, not a production allowlist.

| Added station | Distinct temperature times | Why it mattered | Live response at 07:20 UTC |
| --- | ---: | --- | --- |
| 1470 Reykjavík | 2,017 | Full coverage; distinct from staffed 1 | `t=2.0, f=7.15, p=991.82, ps=984.26` |
| 3471 Krossanesbraut | 2,016 | Nearby alternative to Akureyri police station | `t=-9.66, f=0.25, fg=1.24, rh=86` |
| 4380 Bakkagerði | 2,013 | Useful temperature-only station | `t=-0.16, rh=null, f=null, p=null` |
| 5960 Hallormsstaðaháls | 1,998 | Landsnet and elevated terrain | `t=-5.2, f=7.12, p=998.84, ps=928.68` |

- The archive showed regular distinct readings, not merely repeated successful HTTP responses.
- Individual and batch requests both worked. Example: [AWS latest for 3471](https://api.vedur.is/weather/observations/aws/10min/latest?parameters=basic&station_id=3471).
- Test sparse sensors independently; don't fill holes just because a fuller station is nearby.
- [Probe and export](station_admission.py) · [Selection policy](LOCATION_POLICY.md).

## Official Site IDs

December 10 catalogue check. Prefer the WIGOS site ID already supplied by [`/stations`](https://api.vedur.is/weather/stations?active=true) as evidence that records belong to the same site. Do not treat the IDs as interchangeable instruments.

| Evidence | Implication |
| --- | --- |
| `/stations` provides WIGOS for **298 of 300** active AWS IDs; [RODEO](https://api.vedur.is/weather/rodeo/collections/hour/locations?bbox=-25,62,-12,68) covers **183 of 300**, excluding 111 Vegagerðin IDs | Keep `/stations`. No extra RODEO request needed to obtain the shared ID. |
| Reykjavík IDs 1, 1470, and 7474 share a WIGOS ID; 1470 and 7474 both report AWS measurements and are about 244 m apart | Keep exact product IDs and separate selectable instruments. Do not merge all records with a common WIGOS ID. |
| Viðey instrument 21577 has a WIGOS ID, but website forecast point 9094 is virtual and has no official station record | Keep a conservative, unambiguous match for website-only sites. Do not let proximity override two conflicting known site IDs. |

**Proposed, not implemented:** exact product ID first; shared official site ID for candidate matching; unique close name/coordinate match when identity is missing. Keep the website map for its forecast and rain lookup IDs.
