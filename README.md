# RPi-FED3

Coordinate two [FED3](https://github.com/KravitzLabDevices/FED3) devices running a Bandit task from a Raspberry Pi 4 over USB serial.

**Author:** Matt Gaidica ([gaidica@wustl.edu](mailto:gaidica@wustl.edu)) — [Neurotech Hub](https://neurotechhub.wustl.edu/)  
**Status:** firmware sketch and Pi web UI (`pi/app.py`) working; see [`pi/README.md`](pi/README.md).

## Design

- **Independent FEDs** — each device runs its own Bandit loop and SD logging.
- **Pi owns parameters** — start/stop, RTC time, and task variables are set over serial.
- **Always paired** — sessions are intended to start and stop together (enforced by the Pi).
- **Rules + web UI** — experiment behavior lives in YAML (`rules/`); operators use the Pi web UI. Optional `mirror_b` derives B from A (swapped probs + shared params).
- **Native SD logging stays** — serial events are for monitoring/coordination; CSV on the FED is the scientific record.

```
┌─────────────┐   USB serial    ┌──────────┐
│ Raspberry Pi│◄───────────────►│  FED A   │  SD CSV
│  (control)  │◄───────────────►│  FED B   │  SD CSV
└─────────────┘                 └──────────┘
```

## Repository layout

| Path | Purpose |
|------|---------|
| `firmware/RPi-Bandit/` | Arduino sketch to flash onto each FED3 |
| `rules/` | Experiment rule files (YAML) |
| `pi/` | Web UI `app.py` (bind/identify devices, rules, start/monitor) and `fed_tester.py` debug tool — see [`pi/README.md`](pi/README.md) |
| `docs/` | Protocol and run notes *(expanding)* |

## Prerequisites (flashing the sketch)

1. Install the **FED3** library from the Arduino Library Manager (or [FED3_library](https://github.com/KravitzLabDevices/FED3_library)).
2. Board support for the Adafruit Feather M0 / FED3 target you normally use.
3. Open `firmware/RPi-Bandit/RPi-Bandit.ino` in the Arduino IDE and upload to each FED.

No changes to the FED3 library itself are required. Sleep is disabled in the sketch so USB serial stays available.

## Serial protocol (sketch ↔ host)

Baud: **9600**. Commands are single lines, newline-terminated. Replies are single lines.

| Command | Reply | Notes |
|---------|-------|-------|
| `HELLO [role]` | `ACK HELLO role=… fed=… sketch=RPi-Bandit` | Optional role (`A` / `B`). Blue LED + tone on success. |
| `PING` | `PONG` | Liveness check |
| `START` | `ACK START` | Begin accepting pokes / running Bandit logic (also clears on-device block pellet counter) |
| `STOP` | `ACK STOP` | Idle; still accepts serial commands |

### Sketch session / Bandit flow

```mermaid
stateDiagram-v2
  [*] --> idle: boot
  idle --> running: START
  running --> idle: STOP
```

Idle still accepts serial (`HELLO`, `SET`, `FEED`, …). Running runs Bandit poke logic.

```mermaid
flowchart TD
  waitPoke[Wait_for_poke] -->|Left_or_Right| logPoke[Log_poke]
  logPoke --> roll[Random_vs_prob]
  roll -->|reward| feed[CS_and_Feed]
  roll -->|miss| timeout[Error_tone_and_Timeout]
  feed --> count[Increment_block_pellets]
  count -->|hit_pelletsToSwitch| switch[Block_switch_EVT]
  switch --> waitPoke
  count -->|not_yet| waitPoke
  timeout --> waitPoke
```
| `STATUS` | `STATUS role=… running=… prob_left=…` | Snapshot of key state |
| `SET_TIME YYYY MM DD HH MM SS` | `ACK SET_TIME …` | Sets PCF8523 RTC to the Pi’s **local** wall clock (lab time, not UTC) |
| `SET <key> <value>` | `ACK SET …` | See keys below |
| `GET <key>` | `GET <key> <value>` | Read back a parameter |
| `FEED` | `ACK FEED` then later `EVT FEED` | Dispense a pellet (`fed3.Feed()`). ACK is sent **before** the motor runs (hub stress test). |

**SET / GET keys:** `prob_left`, `prob_right`, `pelletsToSwitch`, `timeoutIncorrect`, `allowBlockRepeat` (`0`/`1`), `role`.  
`GET` also supports `block_pellets`.

**Events (FED → host):**

```
EVT BOOT sketch=RPi-Bandit
EVT LEFT reward=0
EVT RIGHT reward=1
EVT BLOCK_SWITCH prob_left=20 prob_right=80
EVT FEED
```

Errors look like `ERR …`. Failed commands also flash red / error tone.

### Quick smoke test (any computer)

With the FED plugged in USB and a serial monitor (or `screen` / `minicom`) at 9600:

```
HELLO A
SET_TIME 2026 12 1 10 5 0
SET prob_left 80
SET prob_right 20
STATUS
START
STOP
```

`SET_TIME` uses the Pi’s local timezone (ensure the Pi clock/TZ is correct, e.g. `timedatectl`).

### Pi / host tester script

```bash
cd pi
pip3 install -r requirements.txt
python3 fed_tester.py list
python3 fed_tester.py test --port-a /dev/ttyACM0 --port-b /dev/ttyACM1 --mirror
# or, if two Feather/ACM devices are visible:
python3 fed_tester.py test --auto --mirror
```

`test` opens the port(s), runs `HELLO` / `PING` / `SET_TIME` / `SET` / `STATUS` / `GET`, and checks that `prob_left` readback matches. It does **not** start the Bandit session unless you pass `--start`.

Trigger a pellet dispense to check USB/hub current under motor load (re-flash sketch first so `FEED` exists):

```bash
python3 fed_tester.py feed --port /dev/ttyACM0
python3 fed_tester.py feed --auto
```

`ACK FEED` means the command was accepted; `EVT FEED` means the dispense cycle finished and the serial link survived. Remove the pellet from the well (or wait ~60s) for `Feed()` to return.

Interactive one-device shell:

```bash
python3 fed_tester.py repl --port /dev/ttyACM0 --role A
# then type: FEED
```

On macOS, ports often look like `/dev/cu.usbmodem…`. Prefer `/dev/serial/by-id/…` on the Pi once you lock device identities.

## Hardware notes (Open Ephys FED3.2)

Run with **batteries installed** and both FEDs on a **powered USB hub** (own wall supply). FED3.2 uses a single USB-C for data + charge; motor current plus charging is enough to brown out Pi USB ports and drop serial (and even other devices on the same bus).

## Dual-device notes

- Map each FED to a stable USB path on the Pi via `/dev/serial/by-id/…` (udev), not `/dev/ttyACM0` order.
- Use `HELLO A` / `HELLO B` (and LED cue) so operators can confirm which cage is which.
- Stock Bandit block switching still runs on-device when `pelletsToSwitch` is reached. The Pi can override probs anytime with `SET`.
- **Mirrored** schedules: put opposite probs in `rules/` for each device; firmware stays independent.
- **Event-coupled** behavior (poke on A changes B immediately) is out of scope for v1.

## Example rules

See [`rules/example.yaml`](rules/example.yaml) (template) and [`rules/README.md`](rules/README.md). The web UI uses a local **`rules/active.yaml`** (gitignored) so experiment edits do not block `git pull`.

Session **stop** (in rules) may be `none`, `total_pellets`, or `reversals`, with `scope: each` or `either` for the dual-FED pair.

## License

Sketch logic derived from FED3 Bandit examples under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Project additions by Matt Gaidica (Neurotech Hub) follow the same license unless noted otherwise.
