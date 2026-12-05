# Temperature: First HTTP-to-HA Build

This milestone established the observation path. The [current policy](LOCATION_POLICY.md) and [release checks](RELEASE_READINESS.md) cover later changes.

```text
Official AWS ten-minute t -> validate -> store original observation time
    fresh -> retained briefly after a missed update -> expired
```

- Use °C natively. A valid zero stays zero. No forecast or other station fills a missing reading.
- Allow up to **120 seconds** of clock skew, flagged in attributes. For ahead-of-clock values, start the lifetime no later than first receipt. Larger offsets are not accepted as current measurements.
- A same-time correction can change the value but not its expiry. Explicit same-time null withdraws it. Older rows and newer nulls can't make it look newer.

| Verification | Result |
| --- | --- |
| Real HTTP → HA | Config flow, parser, registry, state, and unit overrides exercised with a loopback server |
| Archived replay | 3,022 polls at seven stations; late 3470 reading `null → 10.1` recovered at the original time |
| Faults | Error envelopes, 503, Retry-After, malformed or oversized bodies, and stalled requests |
| Lifecycle | Bounded expiry during backoff, single-flight polling, reload cleanup; no restored temperature mistaken for a fresh reading |
| Live check | 1474 showed −1.2 °C observed at 21:10, fetched at 21:20, expiring at 21:40 UTC |

[Replay script](replay_pilot_temperature.py) · [HTTP-to-HA tests](../tests/test_temperature_runtime.py). Poll replay measures behavior at sampled times, not uptime.
