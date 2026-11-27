# CAP alerts pilot

Implemented November 13-14, 2026, brought forward at the user's request while
multiple warnings were published. This is a separate, optional research service;
temperature and alert failures do not share entity availability. Production and
the research collector are unchanged.

## What users see

Add the integration, choose **Iceland weather alerts**, then English or
Icelandic. The other Vedur services can coexist with this entry.

| Entity | Meaning |
| --- | --- |
| Active alerts | Distinct public, Actual meteorological CAP messages currently in effect |
| Upcoming alerts | Distinct messages whose effective time or specified onset is still ahead |
| CAP feed status | `current`, `waiting`, `error`, or `stale`; includes the last attempt/error |
| Last successful CAP check | Time a complete active-index/message snapshot was validated |

Coverage is **all Iceland**, not Home, a person or a nearby station. Count sensors
include original warning text, severity, certainty, urgency, provider parameters
(including colour), areas and time boundaries in their `alerts` attributes. No
severity-to-colour inference or geographic matching is performed. Counts have no
long-term statistics. This is unofficial supplementary information, not a safety
notification service or a replacement for checking IMO's warnings.

## Source and lifecycle contract

Use the official [active Met index][index] plus each identity's [full CAP JSON][schema].
The detailed summary feed lacks `status` and `scope`; it is not sufficient to
exclude Test/Exercise or non-public messages reliably.

- Match sender, identifier and timezone-aware sent time exactly, normalising
  equivalent offsets. Deduplicate repeated index identities. Retain source text.
- Only Public + Actual Alert/Update meteorological information is displayed.
  Update/Cancel references supersede referenced identities, including ones still
  listed by the index. Non-Actual cancellations cannot cancel a real warning.
- Do **not** interpret `responseType: AllClear` as `msgType: Cancel`. The captured
  live snowstorm warning contains the former; it remains an active warning.
- Effective defaults to sent under CAP. Onset is used when provided, not guessed
  from urgency text. Expiry is exclusive. Provider `urgency: Future` can remain
  unchanged after onset; the source string is preserved rather than rewritten.
- Choose the requested language, otherwise English, otherwise the first available
  language; expose the actual language. Preserve all information blocks in that
  language. Count a message once per phase; a multi-period message can occur in
  both phase lists. Translations are not separate warnings.
- A valid empty index (`[]` or HTTP 204) clears the current list. Disappearance
  means no longer listed, not proof that a Cancel message was issued. Null, HTML,
  provider error envelopes, malformed messages and partial retrieval are failures,
  never empty success. Publish a snapshot only after all indexed details validate.
- On any failure, counts become unavailable immediately; last-known details and
  last successful check remain visibly labelled. Without another valid check,
  counts also expire after 15 minutes, independently of polling. Message onset and
  expiry continue advancing during a hung fetch. Clock rollback cannot revive an
  expired warning within the HA process, including entry reloads.

## Request budget and bounds

Normally one index request every five minutes, plus 0-30 seconds jitter and up to
30 seconds scheduler delay. Full messages are cached by identity for one hour
and reused across entry reloads in the same HA process. New identities are fetched;
the active list itself is always checked. Errors back off 5/10/15 minutes, with
longer Retry-After taking precedence. Updates from multiple entities coalesce.
There is no immediate retry loop, and reload respects the in-process request gate.

Requests have a 20-second timeout and 2 MiB decoded-body limit; a whole snapshot
has a 90-second deadline and 128-message limit. Overflow fails, never truncates a
warning list. Superseded identities are remembered during the HA process lifetime
(maximum 4,096; exceeding that fails explicitly). This is not a historical CAP
archive: references to absent predecessors are not recursively downloaded.
Restart does not restore counts as current; it requires a new successful check.

## Evidence and remaining limits

[Captured fixture](../tests/fixtures/cap-pilot-20261113.json): November 13 at 22:23 UTC,
14 current-index messages plus a referenced predecessor. Raw public payloads are
preserved with URLs, receipt times and hashes of the original response bytes.
At capture time: **6 active, 8 upcoming**. The tests freeze that time; these counts
are not a claim about today's warnings. The fixture supplies a real Update chain,
both languages, areas, provider colour and the surprising AllClear response type.

November 22 core review checked all 88 full archived JSON messages (32 Alert,
56 Update) against the original request identities, after verifying archive
body sizes and hashes. English and Icelandic agree on effective, onset and
expiry across these captures. Of 4,028 active-index polls, 3,071 returned empty
HTTP 204, 925 had all details already archived, 31 had details collected only
after receipt, and one failed. The later captures establish message shape, not
what a live client already knew at the earlier index fetch.

### November 24-25 wind warnings

The [new fixture](../tests/fixtures/cap-20261124.json) preserves the captured
14:43 UTC index with four upcoming warnings and the 22:28 index with one
revised Central Highlands warning. The latter is Yellow, with onset November
25 at 18:00 UTC and expiry at 23:00 UTC. Separate archive detail request
44472 records a Breiðafjörður Update that was valid only from 21:26 to 21:27
UTC on November 24. It superseded a next-day warning; we do not infer a
CAP Cancel or claim that an index poll saw that one-minute active window.

The archived-reply regression checks both valid-time boundaries with a
controlled HA clock, and checks that the short-lived Update can become active
then expire without another poll. These transitions are simulated, not live.
On HA 2026.11.0 all 25 CAP runtime tests passed. At 23:05 UTC a disposable
live run made one official index and one detail request and showed 0 active,
1 upcoming and a current feed, with the original times and bulletin ID.

The one-time CAP-only run completed November 25, 17:45 to 23:15 UTC, in
isolated HA 2026.11.0 from `04b5fbf`. All 61 index polls and 96 detail requests
returned HTTP 200 (26 distinct message identities). Reconstructing alerts
from the saved index/detail sequence matched both HA counts and alert
attributes in all 331 one-minute samples; the feed stayed current. The Central
Highlands warning was upcoming at first, active in the first 18:00 sample and
absent in the first 23:00 sample, with each sample about 15 seconds after
the scheduled boundary. New unrelated warnings and updates were also captured.
This validates live onset and expiry, not live error recovery or notifications.
Raw replies and HA states remain in ignored `data/2026-11-25-cap-validation/run/`.
The collector and production install were not part of this run.

A regression replays a captured Update and predecessor, then simulates the
index listing only the predecessor after an HA entry reload. The predecessor
previously reappeared as active. The reload now retains the bounded supersession
and clock high-water state in memory but requires a fresh snapshot before any
count is displayed. A separate synthetic test covers clock rollback after
expiry followed by reload. All 22 isolated CAP tests pass; there is no
supersession persistence across a full HA restart.

[End-to-end tests](../tests/test_cap_runtime.py) use actual HA config flows,
registries and sensor entities with a real loopback HTTP server. They exercise
captured messages, caching, empty/error/partial responses, Retry-After, timeouts,
onset/expiry timers during a hung request, clock rollback, reload and full restart.
Cancel, Test/Exercise, malformed fields and fault injection are explicitly
synthetic; no live cancellation has been claimed. Test runs use no external network.

Validation on November 14: **155 tests passed** in pinned HA 2026.11.0 with external
network disabled; Ruff passed. In the isolated live pilot at 09:55 UTC, HA showed
**3 active and 2 upcoming** alerts, with `current` feed status. An independent index
request returned the same five identities. A browser check displayed the counts
and source descriptions without dashboard errors; the temperature pilot remained
current alongside CAP. This is an initial demonstration, not sustained monitoring
or proof of notification reliability. Existing research/HA test warnings remain.

Deliberate limits: countrywide only, no alerts sent as notifications, no point-in-
polygon selection, no historical replay or cross-restart supersession memory.
Although CAP allows missing expiry, this pilot rejects such a meteorological
message instead of inventing a lifetime. Language selection changes require
recreating this isolated entry for now. Broader compatibility and migration remain
later milestones. The production integration has not been replaced.

[index]: https://api.vedur.is/cap/capbroker/active/category/Met
[schema]: https://api.vedur.is/cap/openapi.json

Protocol reference: [OASIS CAP 1.2](https://docs.oasis-open.org/emergency/cap/v1.2/CAP-v1.2-os.html).
