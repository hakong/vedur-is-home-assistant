# Measured Rain: Initial Source Review

**Neither a null nor a raw gauge counter is an hourly rain amount.** This pre-launch study led to a [different source for measured rain](RAIN_COMPARISON.md).

| Archived evidence | Decision |
| --- | --- |
| AWS ten-minute `r`: no numbers in 85,982 rows; hourly `r`: none in 85,975 | Don't zero-fill or assume switching to hourly fixes it. |
| `r_raw`: 46,713 numbers | A gauge counter is not an amount or rate. Drops alone don't identify resets. |
| Website latest rain matched six detail readings in 133 polls on receipt; 341 using later captures | Later evidence cannot fill a gap the live client saw. |
| 5,080 HTTP 200 replies carried error envelopes | Validate the product payload as well as transport. |

Keep receipt time and source time separate. Join by station and exact interval, and report later arrivals as later arrivals.

[Final campaign numbers and raw examples](OBSERVED_PRECIPITATION_FINAL.md) · [Current comparison against the website table](RAIN_COMPARISON.md).
