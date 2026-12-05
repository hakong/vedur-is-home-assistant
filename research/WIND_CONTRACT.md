# Wind: What the API Measures

| Field | AWS ten-minute product | AWS hourly product |
| --- | --- | --- |
| `f` | Ten-minute average, m/s | Ten-minute average at the hour, not an hourly average |
| `fg` | Highest three-second wind in ten minutes, m/s | Highest three-second wind over the past hour |
| `d` | Ten-minute mean bearing; 360 = north | Ten-minute mean at the hour |

**Rules:** Keep valid zero speed and gust. Reject negatives and non-numeric values. Don't derive direction from a calm label, guess north from zero, or make gust depend on mean speed.

## Direction Ambiguity: Concrete Responses

| Archive request / station | Response excerpt | HA result |
| --- | --- | --- |
| 125682 / 1474 | `{"f":1.4,"fg":2.4,"d":0,"d_txt":"Calm"}` | Keep speed and gust; bearing unknown |
| 174434 / 6472 | `{"f":14.2,"fg":18.1,"d":0,"d_txt":"Calm"}` | Same rule even at substantial speed |
| 87235 / 1474 | `{"f":0,"fg":0.3,"d":199,"d_txt":"SSW"}` | Keep valid zero, gust, and bearing |
| 50522 / 35116 | `{"d":360,"d_txt":"N"}` | Keep 360° north |
| 10118 → 10215 / 3470 | Same time: all three null → `3.23, 6.5, 126` | Accept late fields without renewing source time |

**Coverage:** 3229 had mean speed but no gust. At 5960 the reverse occurred in 80 polls. At 2862 the median source step was 30 minutes. Use [observed cadence](OBSERVATION_COVERAGE.md), not one station's timing everywhere.
