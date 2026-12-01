# RPi-Bandit serial protocol

Canonical quick reference also lives in the root [README](../README.md). This file is for host-side implementers.

## Framing

- USB CDC serial, **9600** baud (FED3 `begin()` default).
- One command or event per line; `\n` terminated (`\r` ignored).
- Max command length: 95 characters (sketch buffer).

## Session lifecycle (typical)

1. Open port for FED A and FED B (prefer `/dev/serial/by-id/…`).
2. `HELLO A` / `HELLO B` — wait for `ACK HELLO`.
3. `SET_TIME YYYY MM DD HH MM SS` on both — Pi **local** wall clock onto each RTC (lab time). Ensure the Pi timezone is set correctly.
4. Apply rule-file parameters via `SET …`.
5. `START` on both (near-simultaneously from the Pi).
6. Tail `EVT …` lines for monitoring; leave SD CSV as ground truth.
7. `STOP` on both at end of session.

Until `START`, the sketch still runs `fed3.run()` (display/time) but ignores poke-driven Bandit logic.

## Motor / hub stress (`FEED`)

`FEED` is available anytime (session need not be started). Sequence:

1. Host sends `FEED`
2. Device replies `ACK FEED` immediately
3. Device runs `fed3.Feed()` (motor current spike; may block until pellet is removed, up to ~60s)
4. Device sends `EVT FEED` if USB is still up

If the hub trips during step 3, the host will see `ACK FEED` then a timeout / port disappearance.

## Parameter ownership

On-device block switching (when `block_pellets` hits `pelletsToSwitch`) still mutates `prob_left` / `prob_right` using the stock Bandit `{80,20}` pool and emits `EVT BLOCK_SWITCH`.

The host may override those values at any time with `SET`. For fully Pi-driven schedules, set a very large `pelletsToSwitch` or treat block switches as advisory and re-`SET` from rules.
