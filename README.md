# Korail Watch

Korail Watch is a small macOS-first Python CLI that searches every configured
station pair for one adult. It prefers an immediate travel entitlement and joins
one waitlist only after a complete pass finds no immediate option. It never pays,
cancels, or books when a fresh account snapshot shows an unpaid reservation.

This project uses Korail's unofficial mobile interface through a pinned
[`korail2` fork](https://github.com/dhfhfk/korail2/tree/4b134266fff097ea0fd54e9f760cb128b6c8f878).
It is not affiliated with or supported by Korail. The inherited DynaPath
headers provide compatibility, not a guarantee of access. Korail can change or
block the interface at any time.

**한국어 요약.** 지정한 날짜·시간대·역 조합에서 승차권 1매(성인 1명)를 찾아 예약하고
Telegram으로 알려 주는 macOS용 CLI입니다. 결제와 취소는 하지 않으며, 결제는 공식
코레일 앱에서 직접 해야 합니다. 비공식 모바일 인터페이스를 사용하므로 코레일의 이용약관을
확인하고 본인 책임 하에 사용하세요. 요청 간격은 최소 5초이며, 설정 방법은 아래 영문 설명을
따릅니다.

## Safety claims

| Claim | What the project says |
|---|---|
| Never pays | Pay for your reservation in the official Korail app before its deadline. Both watch modes check the account for unpaid reservations before every booking attempt. |
| Rate-limited | `provider.interval` below 5 seconds is rejected. The HTTP session enforces a 5 second floor plus up to 0.5 seconds of random jitter, with one authenticated session and no parallel accounts. |
| Offline-tested | The offline test suite passes no credentials and contacts neither Korail nor Telegram. Credentialed login, a read-only full-window search, and Telegram were verified on 2026-09-17. Waitlist mutation and standing or mixed booking have not been live-tested. |
| Credentials handling | `configure` prompts without echo and writes `credentials.toml` with mode `0600`. Credentials are never accepted as command-line arguments, and a group- or world-accessible credentials file fails to load. |

Unofficial interface; may conflict with Korail's terms of service. Details are in the [operator guide](DESIGN.md#operator-guide).

## Responsible use

- Use it for your own trip with your own account. Do not run several accounts or instances.
- Do not lower the request interval or add code to get around Korail's rate limits or bot detection. The 5 second floor is a deliberate limit, not a default to tune away.
- The interface is unofficial and may conflict with Korail's terms of service. Read them and decide for yourself; the authors accept no responsibility for account action or missed trains.

## Offline simulator

`korail-watch demo` runs the reservation engine with a simulated railway provider,
a simulated notifier, and temporary SQLite state. Run any fault with
`korail-watch demo --scenario <name>`.

| Scenario | Expected result |
| --- | --- |
| `success` | `reserved` after one successful write |
| `lost-response` | `existing-hold` after a successful write loses its reply |
| `unknown-write` | `ambiguous` with the pending intent retained |
| `blocked-preflight` | `blocked` before dispatch |
| `different-pnr` | `payment-pending` when a paid ticket belongs to a different booking |
| `crash-before-write` | `ambiguous` after restart with a persisted intent and no provider hold |
| `crash-after-write` | `existing-hold` after restart recovers the provider hold |
| `blocked-after-write` | `blocked` even after recovering the hold and restarting |

The simulator checks dispatch counts, hold recovery, pending intents, and
persistence of the security stop.

To test a railway adapter, inherit from
[`AdapterConformance`](tests/test_adapter_conformance.py) and `unittest.TestCase`.
Implement `make_fixture()` with a trip, a factory for fresh adapters backed by
one offline account, and a count of backend reservation writes. The suite freezes
time and reopens the same state directory after crashes before dispatch and after
the provider commits. It checks that recovery never dispatches another booking.
See [Korail's fixture](tests/test_adapter.py) for an example.

## Documentation

Install, configuration, usage, and recovery steps are in the [operator guide](DESIGN.md#operator-guide). Design invariants and research are in [DESIGN.md](DESIGN.md).

## Development

```sh
python -m pip install .
python -m unittest discover -v
ruff check .
sh -n scripts/launchd.sh
```

CI runs the offline suite on Python 3.11 and 3.13.

## License

[MIT](LICENSE)
