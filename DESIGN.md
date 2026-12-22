# Korail Watch design

## Goal

Acquire one unpaid reservation for one adult on Thursday 2026-09-24, departing
12:00 through 18:00 inclusive, Asia/Seoul. Allowed departures: 서울, 용산, 수서.
Allowed arrivals: 대전, 서대전. Any direct train, general or special seated class,
plus evidence-backed waitlist, standing, or standing+seat modes explicitly enabled
in configuration. No transfers, payment, cancellation, multiple accounts, or
speculative extra bookings. The first valid entitlement or queue entry ends new
reservation attempts. Run locally on macOS.

## Approach

Small Python 3.11+ CLI. Reuse the korail2 fork currently used by the user's
reference project, pinned to commit
`4b134266fff097ea0fd54e9f760cb128b6c8f878` in `dhfhfk/korail2`.
The upstream fork supplies mobile API compatibility including DynaPath request
headers; this is an unofficial API, not a Korail-supported integration. Do not
invent additional evasion, proxy rotation, queue bypass, or parallel accounts.
Stop on authentication/security blocks; back off on transient failures and 429.
Credentialed login and a read-only full-window search were verified on
2026-09-17; no reservation mutation was used to test flexible modes. If the API
does not expose 수서, report unsupported/no results explicitly; never silently
substitute 광명.

Reliability advantage comes from covering all six allowed station pairs and the
whole time range, retaining the authenticated session, and acting immediately
when an eligible seat is returned. No claim to beat competing bots or guarantee
availability. Rotate routes and hourly search windows fairly so pagination does
not starve late trains. Apply one global request budget (default >= 5 seconds,
bounded jitter) at the HTTP session boundary, including library internal calls.
Honor Retry-After; no automatic HTTP mutation retries. Explicit sold-out allows
trying the other available class. Complete every read-only search pass before
joining a waitlist so an immediately bookable entitlement always wins. Transport
or unknown failure after reserve is an ambiguous write: reconcile reservations
and tickets, never blindly retry.

## Durable state

Stdlib SQLite plus local OS file lock, private data directory permissions.
Persist intent before reservation; persist confirmed hold before notification.
Crash/timeout with unresolved intent stops fresh reservations until account
reconciliation or deliberate operator recovery. An empty list is insufficient
proof that an ambiguous request failed. Existing matching paid ticket, unpaid
hold, or waitlist entry also stops new booking attempts. Persist waitlists
distinctly, monitor only that PNR for allocation, and atomically transition it to
a hold when allocated. A waitlist has no payable deadline; only an allocated hold
may instruct payment. Default mode stops at the first result. Explicit continuous
mode may archive a missed-deadline hold and resume only after deadline plus grace
and two complete, separated account snapshots prove its PNR absent. It preserves
paid tickets as exclusions and permits no more than one active unpaid hold or
waitlist while seeking alternatives through the trip cutoff.
Paid exclusions retain every validated segment on the requested date. A new
candidate is excluded by exact journey identity or by overlapping a paid segment
on the same validated canonical train service; legacy keys remain exact-match
only. Settling a known hold or waitlist requires both the same provider PNR
(booking reference) and the exact train segment. The paid ticket's sale
reference and PNR are redacted from CLI status.
The one-unpaid policy relies on refreshed account snapshots rather than a
provider-wide lock against simultaneous manual reservations. Unexpected extra
unpaid records, authentication blocks, or unknown state stop for operator review.
Reconcile durable holds and waitlists before the startup Telegram message.
Successful delivery of that message is required before a fresh scan.
Telegram failures must not trigger another hold. Keep notification pending and
retry independently with bounded backoff. Include actual provider payment
deadline, or clearly say unavailable and request immediate app check. Never
invent a 10/20 minute deadline. No credentials in logs, CLI arguments, source,
issues, artifacts, or Git history.

## Module contract

`korail_watch/domain.py` (core owner):
- `Trip(date: str, start: str, end: str, departures: tuple[str,...],
  arrivals: tuple[str,...], adults: int=1, allow_waitlist: bool=False,
  allow_standing: bool=False, allow_mixed: bool=False)` ISO date and HH:MM
  times, strict validation, KST current-time filtering, helper `matches(train)`.
- `Train(key: str, date: str, departure: str, arrival: str, dep_time: str,
  arr_time: str, general: bool, special: bool, raw: object=None,
  waitlist: bool=False, standing: bool=False, mixed: bool=False)`.
- `Hold(reference: str, train: Train, deadline: str|None, price: int|None,
  paid: bool=False, kind: str="seated")`; kind is seated, standing, mixed, or
  waitlist; deadline is ISO-aware KST when known and absent for waitlist.
- Errors: `SoldOut`, `TransientError(retry_after: float|None=None)`,
  `BlockedError`, `AmbiguousReservation`.

`korail_watch/korail.py` (adapter owner):
- `KorailProvider(interval=5.0, timeout=15.0)` reads KORAIL_ID/KORAIL_PASSWORD
  from environment; lazy SDK import, `login()`.
- `search(trip, departure, arrival, after: str) -> list[Train]`; one page, HH:MM:SS
  cursor; all train types, sold-out included, exact original train cached in raw.
- `reserve(train, seat_class: str, adults: int) -> Hold`; classes include only
  evidence-backed general/special/waitlist/standing/mixed provider capabilities.
- The supported extras are waitlist and narrow standing-only. Standing requires
  the exact provider availability markers and authoritative one-passenger
  standing readback. Mixed remains unsupported and warns with an app handoff.
- `reservations() -> list[Hold]` and `tickets() -> list[Hold]` for reconciliation.
- Paid records are matched by full sale reference plus full journey identity, so
  distinct validated segments may share a reference without overwriting. Exact
  duplicate, malformed, conflicting, truncated, or incomplete records fail closed.
- Separate per-instance requests Session with timeout, throttling and HTTP error
  translation. Internal SDK prints suppressed. Preserve security-block signals.
- An exact P058 session-expiry response may renew login and retry a top-level
  search, reservation-list, or complete ticket read once with the fresh client.
  Never renew or replay a reservation submission, waitlist follow-up, or
  mutation readback; repeated P058 or rejected login remains terminal.

`korail_watch/notifier.py` (adapter owner):
- `TelegramNotifier()` reads TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID from env.
- `send(text: str) -> None`; urllib HTTPS POST, no token-bearing errors, timeout,
  429 Retry-After interpreted into TransientError. Telegram optional only for
  offline demo/read-only search; required/preflight for armed booking.

`korail_watch/diagnostics.py` (ops owner):
- `configure(state_dir: Path)` creates a private rotating
  `diagnostics.jsonl` before provider login (about 1 MiB, three backups).
- `event(event: str, **safe_fields)` accepts only bounded structured fields:
  operation, stage, outcome, HTTP status, provider code, exception class, and
  random attempt ID. It rejects raw text, URLs, payloads, headers, and identifiers.
- Startup configuration failure is sanitized and fatal before mutation; later
  logging failures never interrupt a successful provider mutation or state write.
- The diagnostics logger has no root propagation or third-party HTTP handlers.

`korail_watch/engine.py` (core owner):
- `run(trip, provider, notifier, state_dir: Path, *, armed=False,
  once=False, max_cycles=None, continuous=False) -> str` and
  `status(state_dir) -> dict`.
- Engine handles lock, SQLite intent/hold/outbox, reconciliation, fair cursors,
  sold-out alternatives, stop at trip cutoff. Injection of sleep/clock accepted
  if useful for deterministic tests. Provider owns all network throttling.
- Continuous account reads retain validated paid segments for the trip date.
  Same-service interval overlap prevents only a new duplicate booking; canonical
  service identity must be structurally valid and consistent with the train.
  Touching half-open intervals do not overlap; an invalid or overnight interval
  on the same proven service excludes conservatively.
- Dry-run never calls reserve; --once performs bounded read-only coverage.
- Session renewal stays inside the provider's top-level read boundary; the
  engine adds no restart loop and never clears durable ambiguity state.
- Deferred waitlist candidates are refreshed exactly before intent persistence.
  Stale candidates skip safely and transient read-only refresh failures back off;
  possible mutation dispatch or incomplete follow-up remains ambiguous.
- Only an initial connection-establishment timeout with redirects disabled and
  default transport retries set to zero is proven not dispatched. Generic
  connection/read/HTTP errors after possible dispatch remain ambiguous.
- Define CLI-facing demo provider or expose `demo(state_dir)` if convenient.

`korail_watch/cli.py` (ops owner): argparse commands `check`, `watch --arm`,
`status`, `notify-test`, `configure`, `demo`; safe read-only default.
`watch --continuous` is explicit and watch-only; omitting it preserves legacy
single-result behavior. The launchd helper accepts the same optional third flag.
`configure` uses getpass and saves local protected credentials file outside
repo under ~/Library/Application Support/korail-watch, loaded by CLI only.
Configuration from committed trip.example.toml with nonsecret capability flags.
Requested unsupported modes warn explicitly and hand off to the official app;
they never trigger invented or partial provider calls.
Mac launchd install/uninstall helper optional if simple, avoid auto-running until
credentials verified. Prefer launchd finite process with no automatic restart
after success/security block; caffeinate covers idle sleep while running.

## Verification and delivery

unittest with fake provider covering time/station boundaries, whole-window
coverage, class fallback, rate limits, crash/timeout reconciliation, notification
failure, waitlist priority/allocation, legacy state, duplicate process lock,
past-date cutoff, and credential redaction. Offline
demo cannot contact Korail or Telegram. CI Python 3.11/3.13. Credentialed `check`
is read-only; no speculative test reservations. Public README explains setup,
state recovery, manual payment, macOS sleep caveat, limitations, references.
Sol agents implement, test, open PRs, independently review exact PR head, fix
findings, merge once green. Root owns design, public repo, issues, coordination.

## Research (2026-09-17)

- https://github.com/GeunSam2/korail_KTX_macro_telegrambot (reference, current
  dependency uses the pinned fork; no source copied without license review).
- https://github.com/carpedm20/korail2 (original API, last source commit 2024).
- https://github.com/lapis42/srtgo (support discontinued).
- https://info.korail.com/info/selectBbsNttView.do?bbsNo=199&key=911&nttNo=27180
  (Chuseok Sep 23-27; original booking payment deadline Sep 15, concessions Sep
  18; these are not deadlines for a newly obtained cancellation seat).
- https://core.telegram.org/bots/api#sendmessage
- https://github.com/yakisoba0728/korail-mobile-api/blob/main/docs/MUTATION_HANDOFF.md
  (standby follow-up and mixed reservation handoff; unsupported multi-step flows
  remain disabled until implemented and verified).
- https://smart.letskorail.com/ebizmw/mwQna.do (waitlist allocation and payment
  guidance; provider deadlines remain authoritative).

Credentialed login, a read-only full-window API search, and Telegram delivery
were verified on 2026-09-17. Waitlist mutation/allocation and standing or mixed
booking remain unverified live; tests must not create speculative reservations.

## Operator guide

Moved from the README unchanged except heading levels, which are one level deeper.

### Responsible use

- Using an unofficial interface may conflict with Korail's terms of service.
  Read them and decide for yourself; the authors accept no responsibility for
  account action or missed trains.
- Use it for your own trip with your own account. Do not run several accounts
  or instances, and do not lower the request interval: `provider.interval`
  below 5 seconds is rejected, and the HTTP session enforces a 5 second floor
  plus up to 0.5 seconds of random jitter.
- Reservations are not payments. Pay in the official app before the deadline.

### Install on macOS

Python 3.11 or newer and Git are required. With
[`uv`](https://docs.astral.sh/uv/):

```sh
git clone https://github.com/euisuh/korail-watch.git
cd korail-watch
uv venv --python 3.11
uv pip install -e .
cp trip.example.toml trip.toml
source .venv/bin/activate
korail-watch configure
```

Before any network check or armed run, edit `trip.toml` for your own future
travel date, exact allowed stations, and time window. The watcher supports one
adult per booking; example dates and routes are illustrative, not defaults for
every user.

`configure` prompts without echo and writes credentials with mode `0600` to
`~/Library/Application Support/korail-watch/credentials.toml`. Credentials are
never accepted as command-line arguments. Do not copy that file into the
repository or share it in logs, issues, or screenshots. Telegram values may be
left blank for `check`, but both are required for `notify-test` and armed use.

The configuration shape is intentionally nonsecret:

```toml
[trip]
date = "2099-12-31" # replace with your future travel date
start = "09:00"
end = "12:00"
departures = ["서울"]
arrivals = ["대전"]
adults = 1
allow_waitlist = true
allow_standing = true
## Unsupported by the pinned provider; true emits an official-app handoff warning.
allow_mixed = false

[provider]
interval = 5.0
```

#### Configuration reference

`trip.toml` (parsed by `load_trip` in `korail_watch/cli.py`, validated by
`Trip` in `korail_watch/domain.py`):

| Key | Type | Default | Notes |
|---|---|---|---|
| `trip.date` | string | required | Travel date, `YYYY-MM-DD`. |
| `trip.start`, `trip.end` | string | required | Departure window `HH:MM`; `start` must not be after `end`. |
| `trip.departures` | list of strings | required | Exact station names, non-empty, no duplicates. |
| `trip.arrivals` | list of strings | required | Must not overlap `departures`. |
| `trip.adults` | int | `1` | Only `1` is accepted. |
| `trip.allow_waitlist` | bool | `false` | Join one waitlist if nothing is immediately available. |
| `trip.allow_standing` | bool | `false` | Accept standing-only tickets. |
| `trip.allow_mixed` | bool | `false` | Unsupported by the provider; `true` only prints a warning. |
| `provider.interval` | number | `5.0` | Seconds between requests, at least 5. |

Credentials come from the environment first, then from `credentials.toml`
written by `korail-watch configure`: `KORAIL_ID`, `KORAIL_PASSWORD`,
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. The credentials file must not be
group- or world-accessible or loading fails. State defaults to
`~/Library/Application Support/korail-watch/state`; override with
`--state-dir`. There is no Dockerfile: the project targets a local macOS
session (launchd helper included).

Departure and arrival lists are exact allowlists. If the unofficial API cannot
expose a configured service, that search returns no trains; the watcher never
silently substitutes another station.

The pinned provider supports general and special seats plus waitlist and
standing-only. Standing+seat is an accepted preference, but its full-route
multi-stage handling is not yet verified; requesting it prints an explicit
warning and directs you to the official Korail app while supported modes
continue. No request flag or partial booking is invented for an unsupported mode.
Standing-only is attempted only for the provider's exact standing availability
markers, and authoritative account readback must confirm exactly one passenger
on the exact train. A standing result stays standing; an exact one-seat result
is recorded as seated and is never relabeled. The request path is offline-tested
but has not produced a live reservation in this release.

### Use

Start with the offline demo, then make one credentialed read-only check:

```sh
korail-watch demo
korail-watch check --config trip.toml
korail-watch notify-test
```

`check` covers every configured station pair and hourly search window at no less
than five seconds between requests, plus login and reconciliation. Target count
and runtime therefore depend on your configuration. Its final line is the
termination outcome; `not-found` means the full configured window was checked,
not that the command hung.

No live reservation is attempted until `--arm` is present. The default remains
single-result mode and stops after the first hold or ticket; a waitlist is
monitored for allocation:

```sh
caffeinate -i korail-watch watch --arm --config trip.toml
```

Continuous mode keeps watching until the trip cutoff, including after payment or
a safely verified missed payment deadline:

```sh
caffeinate -i korail-watch watch --arm --continuous --config trip.toml
```

It allows at most one active unpaid hold or waitlist at a time. Paid tickets are
preserved and excluded while the watcher looks for a different train; there is
no departure-time ranking. An unpaid hold is archived and searching resumes only
after its provider deadline plus a 60-second grace and two complete account
snapshots, at least 30 seconds apart, prove the known PNR absent with no
conflicting unpaid record. Missing deadlines, read errors, identity conflicts,
or ambiguous state stop new writes rather than guessing.

A paid journey may contain distinct validated segments that share one provider
sale reference. Continuous mode retains every paid segment on the requested date
and will not create a booking that exactly matches one or overlaps it on the same
validated train service. This is duplicate protection only: it does not book
transfers, mark another hold paid, clear durable state, pay, or cancel anything.
Malformed, conflicting, duplicate, truncated, or incomplete paid records still
stop safely for review.

Both watch modes refresh the account snapshot before every booking attempt,
including seat-class fallback and deferred waitlist requests. An unrelated
unpaid reservation, multiple unpaid records, or an incomplete account read
blocks booking. This check uses the current snapshot, so pause the watcher before
creating reservations manually in the official app or changing trips. You can
pay for the monitored hold while it runs.

The armed command takes the state-directory lock before login and holds it
through the Telegram preflight message and the rest of the watch. Use one state
directory per account. If Telegram permanently rejects a pending notification,
continuous mode can still reconcile an outstanding hold or waitlist. It stops
with `notification-blocked` when it reaches the next search. Restore Telegram
delivery and restart with the same state directory to deliver the pending notice
before another booking. `caffeinate -i` prevents idle system sleep while the terminal process
runs; closing the terminal or sleeping/restarting the Mac still stops it. Press
Ctrl-C to stop a foreground watcher. A finite process is deliberate: do not
configure launchd `KeepAlive` or an unconditional restart, because security and
ambiguous-state stops must remain stopped.

After `check` and `notify-test` work, the included launchd helper can start the
watcher at login. Installation repeats the read-only check before loading
anything; it refuses blocked, ambiguous, or failed results. It uses
`KeepAlive=false`, so any process exit is not automatically restarted. Omit the
third argument for legacy single-result behavior, or install continuous mode
explicitly:

```sh
## Choose one installation mode:
./scripts/launchd.sh install "$PWD/trip.toml"
## or:
./scripts/launchd.sh install "$PWD/trip.toml" --continuous
```

Manage that saved installation later:

```sh
./scripts/launchd.sh pause
korail-watch status
./scripts/launchd.sh resume
./scripts/launchd.sh uninstall
```

`pause` persistently disables the installed per-user service before unloading it,
so it remains disabled across logins and reboots. It keeps the saved plist,
configuration, credentials, durable state, logs, and archives. It cannot stop a
separate foreground watcher; press Ctrl-C in that process. Repeating `pause`
when the service is already unloaded is safe.

`resume` requires the saved installation, enables it, and requests startup with
the same configuration path and single-result or continuous mode. Before
resuming, inspect `korail-watch status` and the official app, and confirm no
foreground watcher is running; never launch a second process. It does not kill
or replay an already active attempt, and a startup request is not a guarantee of
a healthy run. Keep the Mac awake and online, then inspect status and the private
log again. After changing `trip.toml`, run `install` again instead of `resume` so
the read-only preflight runs before the service is enabled. `uninstall` stops the
launchd watcher and removes only its generated plist.

Inspect durable local state at any time:

```sh
korail-watch status
```

`status` is read-only and remains available while a watcher holds the process
lock. A queue entry appears separately from a confirmed hold. While queued, the
watcher monitors that same reservation and never starts another booking. Missing
or uncertain queue state is treated as ambiguous and stops new attempts.

Sanitized diagnostics are written to the selected state directory as
`diagnostics.jsonl`, rotated at about 1 MiB with three backups. The directory is
mode `0700` and log files are mode `0600`, including after rollover. Records use
only bounded fields such as operation, stage, outcome, HTTP status, provider
code, exception class, and a random attempt correlation value. They never include
raw responses, exception messages, URLs, headers, credentials, passenger data,
PNRs, paid sale/refund references, or Telegram secrets. Do not publish the files.

Diagnostics initialize before provider login. Startup stops with a sanitized
error if the private file cannot be created; later write or rotation failures
emit at most a fixed warning and cannot undo a successful reservation. To inspect
locally while troubleshooting:

```sh
tail -f "$HOME/Library/Application Support/korail-watch/state/diagnostics.jsonl"
```

In continuous mode, status also retains paid-ticket exclusions and the archive
of expired holds with their verification evidence. These records prevent the
same journey or an uncertain expiry from creating a duplicate. Do not edit or
delete them to force a retry. Status redacts paid references and PNRs wherever
the same identifiers appear, including overlapping unpaid records.

A waitlist notification does not mean a seat is allocated and never asks for
payment. Waitlist requests permit standing only when `allow_standing` is enabled. When Korail allocates the queue entry, the watcher records a hold and
sends a new notification. Only then should you open the official Korail app and
pay before the provider's actual deadline. If the allocated hold has no deadline,
check the app immediately. The program never invents a payment window and never
pays for you.

### Recovery and safety

State is stored under
`~/Library/Application Support/korail-watch/state`. A crash or uncertain
reservation response leaves an unresolved intent and stops new reservations. Reconciliation clears
the intent only when the account records identify a unique, conflict-free
outcome. A security block during dispatch persists across restarts, even when
the account confirms the reservation. A restart checks durable stops before
provider login and independently retries any due sanitized stop alert. Before
retrying a pending payment reminder, the watcher checks provider records and
refreshes the reminder and stored hold together, keeping the existing backoff.
Run `korail-watch status`, then inspect reservations and tickets in the official
Korail app before taking further action. An empty app view alone is not proof
that an uncertain write failed. Pause before manual booking or changing the trip,
and keep the old state: do not delete the database or select a fresh state
directory to bypass a guard. A notification failure is also not permission to
reserve again. Transient Telegram failures retry with bounded backoff while
booking remains frozen. A non-retryable Telegram error stops the process but
preserves both the hold and pending notification for operator recovery.

Legacy state remains compatible: a stored hold without a `kind` is treated as a
seated hold. Continuous mode does not use expiry to resolve an ambiguous write or
unproven waitlist follow-up. Each expiry check requires the booking PNR to be
absent from the complete reservation and ticket snapshots. A paid segment with
that PNR interrupts expiry verification, even if it represents another journey.
Do not delete queue, hold, paid-exclusion, or archive
state to force another attempt.

Before attempting a deferred waitlist candidate, the watcher refreshes that exact
train and uses the new provider object. A stale or no-longer-eligible candidate is
skipped; newly immediate inventory follows the existing seat/standing path. A
transient read-only refresh backs off without writing an intent. Once a mutation
may have been dispatched, uncertainty or incomplete follow-up still stops safely.
Diagnostics cannot reconstruct the cause of incidents that occurred before this
logging existed.

If a top-level search, reservation-list read, or complete ticket read returns the
exact P058 expired-session code, the provider logs in again and retries that read
once with the new client. A second P058 or rejected login remains a safety stop.
Temporary reconciliation failures retry within the remaining trip window.
The Korail session rejects HTTP redirects for login, reads, and writes.
Reservation-list validation uses the wire response to distinguish confirmed
absence from errors the SDK can map to an empty list.
Session renewal never replays a reservation submission, waitlist follow-up, or
readback inside a reservation attempt, and it never clears an ambiguous durable
intent. Renewal events use the same sanitized private diagnostics fields
described above.

That routine read-session renewal is distinct from an authentication or security
block, malformed account state, or unresolved reservation write. Those conditions
still require review. Pausing and resuming neither repairs them nor clears their
durable guards; a resumed process may safely stop again for the same reason.

Safe automatic recovery at the mutation boundary is deliberately narrow: only an
initial connection-establishment timeout can be classified as not dispatched,
with redirects disabled and the transport's default retries set to zero. Generic
connection, read, or HTTP errors after possible dispatch—and any incomplete
waitlist follow-up—remain uncertain and stop for review. An unconfirmed outcome
is not proof that Korail rejected the request.

The watcher uses one authenticated session, at least five seconds between
requests, bounded retry behavior, and no parallel accounts, proxies, queue
bypass, or automatic retries of uncertain reservation writes. It cannot
book transfers, guarantee availability, outcompete other users, or promise
uninterrupted operation or API access. Offline tests pass no credentials and
contact neither Korail nor Telegram. Credentialed login, a read-only full-window
search, and Telegram were verified on 2026-09-17. Waitlist mutation/allocation
and standing or mixed booking have not been live-tested.


## Research links

Moved from the README: the [original `korail2` project](https://github.com/carpedm20/korail2), the
[mobile mutation handoff notes](https://github.com/yakisoba0728/korail-mobile-api/blob/main/docs/MUTATION_HANDOFF.md),
[Korail Chuseok notice](https://info.korail.com/info/selectBbsNttView.do?bbsNo=199&key=911&nttNo=27180),
and the [Telegram `sendMessage` API](https://core.telegram.org/bots/api#sendmessage).
