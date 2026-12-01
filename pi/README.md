# Pi host setup

## Boot image

Raspberry Pi Imager was used to create the boot image.

## Sync this repo on the Pi

First time:

```bash
git clone https://github.com/Neurotech-Hub/RPi-FED3.git
cd RPi-FED3
```

Later updates:

```bash
cd ~/RPi-FED3   # or wherever you cloned it
git pull
```

## Install dependencies

```bash
cd pi
pip3 install -r requirements.txt   # pyserial + PyYAML
```

## Hardware

Run with **batteries installed** and both FEDs on a **powered USB hub** (own wall supply). Motor current plus charging can brown out Pi USB ports otherwise.

## Operator controller: `run.py`

```bash
cd pi
python3 run.py
# or a different rules file:
python3 run.py --rules ../rules/example.yaml
```

A numbered menu drives everything:

| Key | Action |
|-----|--------|
| `1` | List detected serial devices and current A/B bindings (present / MISSING) |
| `2` / `3` | **Bind** A or B: pick a device, it receives `HELLO <role>` (flashes **blue** + beeps), and you must confirm it is the physical FED you intended |
| `4` | Unbind A or B |
| `5` | **Ping** both (`PING` / `PONG`, with latency) |
| `6` / `7` | **Identify** A or B again (blue flash + beep) |
| `8` | View a summary of the loaded rules |
| `9` | Reload rules from disk; YAML syntax errors (with line numbers) and field errors are listed, and the last good rules stay loaded |
| `e` | Rules editor: prompt-driven, no YAML typing (stop condition, per-FED parameters, mirror B to A, sync flags) |
| `s` | **Start** a session |
| `q` | Quit |

### Device binding

Bindings persist in `pi/devices.yaml` (machine-specific, git-ignored; see `devices.example.yaml`). Prefer stable `/dev/serial/by-id/...` paths, which `run.py` selects automatically when available. Bind always asks you to confirm the blue flash, so you know which cage is A and which is B. Before every start, both devices are identified and pinged again.

### Starting and monitoring a session

`s` runs pre-flight (identify + ping both), sends local time (`SET_TIME`) and each device's `initial` parameters from the rules, shows a summary, and asks for confirmation. Then it sends `START` to both and streams `EVT` lines with running pellet/reversal counts per FED.

- Type `s` then Enter, or press Ctrl+C, to `STOP` both devices.
- The rules `session.stop` condition (`total_pellets` / `reversals`, scope `each` / `either`) stops both automatically. With `sync_stop: false`, each device is stopped individually when it reaches the value.
- If a FED is mid-dispense, `STOP` is queued on its serial line and applies when it finishes.
- The SD card CSV on each FED remains the scientific record.

### Rules editing

Rules live in YAML under [`../rules/`](../rules/README.md). You can hand-edit them (then use `9` to reload and validate) or use the `e` editor. Saving from the editor rewrites the file, so hand-written comments are not preserved.

## Low-level tester: `fed_tester.py`

For debugging serial/protocol issues without the full controller:

```bash
python3 fed_tester.py list
python3 fed_tester.py test --port-a /dev/ttyACM0 --port-b /dev/ttyACM1 --mirror
python3 fed_tester.py feed --port /dev/ttyACM0
python3 fed_tester.py repl --port /dev/ttyACM0 --role A
```

## Coming soon

- OS / package prerequisites
- USB serial permissions (`dialout` group) and udev notes
