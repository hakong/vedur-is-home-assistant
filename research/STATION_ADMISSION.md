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
