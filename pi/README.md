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

On Raspberry Pi OS (Bookworm+), system `pip` is blocked (“externally managed”). Prefer **apt**:

```bash
sudo apt update
sudo apt install -y python3-serial python3-yaml python3-flask
```

Verify:

```bash
python3 -c "import serial, yaml, flask"
```

Alternative: a project venv (uses [`requirements.txt`](requirements.txt)):

```bash
cd pi
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# then always:  source .venv/bin/activate   before app.py
```

## Hardware

Run with **batteries installed** and both FEDs on a **powered USB hub** (own wall supply). Motor current plus charging can brown out Pi USB ports otherwise.

## Operator web UI: `app.py`

```bash
cd pi
python3 app.py                       # serves on port 8080
python3 app.py --port 8000 --rules ../rules/example.yaml
```

Open `http://<pi-address>:8080` (e.g. `http://raspberrypi.local:8080`) from any browser on the same network. There is **no authentication**: use it on a trusted lab network only.

The page has four parts:

| Section | What it does |
|---------|--------------|
| **Session** | Live pellet / reversal counts per FED, **Start session** (asks for confirmation, shows the rules summary), **Stop session** |
| **Devices** | Pick a detected device and **Bind / identify**: the FED receives `HELLO <role>` and flashes **blue** + beeps, then you confirm it is the physical unit you meant. Also **Identify**, **Unbind**, and **Ping both** (with latency) |
| **Rules** | Summary of the loaded rules, **Reload from file** (YAML syntax errors with line numbers and field errors are listed; Start is disabled until fixed), and an **Edit rules** form (stop condition, sync flags, **FED B mirrors A** checkbox that locks B’s fields) |
| **Event log** | Timestamped `EVT` lines from both FEDs plus status messages |

### Device binding

Bindings persist in `pi/devices.yaml` (machine-specific, git-ignored; see `devices.example.yaml`). Stable `/dev/serial/by-id/...` paths are used when available. Only detected FED ports can be bound. Before every start, both devices are identified and pinged again.

### Starting and monitoring a session

Start runs pre-flight (identify + ping both), sends local time (`SET_TIME`) and each device's `initial` parameters from the rules, then sends `START` to both. While running, device and rules controls are locked; only **Stop** is available.

- The rules `session.stop` condition (`total_pellets` / `reversals`, scope `each` / `either`) stops both automatically. With `sync_stop: false`, each device stops individually when it reaches the value.
- If a FED is mid-dispense, `STOP` is queued on its serial line and applies when it finishes.
- The SD card CSV on each FED remains the scientific record.

### Rules editing

Rules live in YAML under [`../rules/`](../rules/README.md). Edit them in the web form, or hand-edit and use **Reload from file**. Saving from the form rewrites the file, so hand-written comments are not preserved.

## Low-level tester: `fed_tester.py`

For debugging serial/protocol issues without the web UI:

```bash
python3 fed_tester.py list
python3 fed_tester.py test --port-a /dev/ttyACM0 --port-b /dev/ttyACM1 --mirror
python3 fed_tester.py feed --port /dev/ttyACM0
python3 fed_tester.py repl --port /dev/ttyACM0 --role A
```

## Coming soon

- OS / package prerequisites
- USB serial permissions (`dialout` group) and udev notes
