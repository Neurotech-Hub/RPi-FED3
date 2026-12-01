# RPi-Bandit serial protocol

Canonical quick reference also lives in the root [README](../README.md). This file is for host-side implementers.

## Framing

- USB CDC serial, **9600** baud (FED3 `begin()` default).
- One command or event per line; `\n` terminated (`\r` ignored).
- Max command length: 95 characters (sketch buffer).

## Session lifecycle (typical)

1. Open port for FED A and FED B (prefer `/dev/serial/by-id/…`).
2. `HELLO A` / `HELLO B` — wait for `ACK HELLO`.
3. `SET_TIME <unix>` on both — align RTC before logging.
4. Apply rule-file parameters via `SET …`.
5. `START` on both (near-simultaneously from the Pi).
6. Tail `EVT …` lines for monitoring; leave SD CSV as ground truth.
7. `STOP` on both at end of session.

Until `START`, the sketch still runs `fed3.run()` (display/time) but ignores poke-driven Bandit logic.

## Parameter ownership

On-device block switching (when `block_pellets` hits `pelletsToSwitch`) still mutates `prob_left` / `prob_right` using the stock Bandit `{80,20}` pool and emits `EVT BLOCK_SWITCH`.

The host may override those values at any time with `SET`. For fully Pi-driven schedules, set a very large `pelletsToSwitch` or treat block switches as advisory and re-`SET` from rules.
