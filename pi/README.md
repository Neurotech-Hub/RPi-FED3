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

## Install (recommended)

From the repo on the Pi:

```bash
cd ~/RPi-FED3/pi   # or wherever you cloned it
./install.sh
```

This will:

- `apt install` `python3-serial`, `python3-yaml`, `python3-flask`, and `curl`
- add your user to `dialout` if needed (log out/in afterward for USB serial)
- seed `rules/active.yaml` from the example if missing
- create an **app menu** shortcut and a **Desktop** icon when `~/Desktop` exists (skipped if already present)

Then use the **RPi-FED3** desktop/app icon (starts the server if needed and opens the browser), or:

```bash
./launch-ui.sh
# or
python3 app.py
```

**Desktop icon tips (Raspberry Pi OS):** If the icon is labeled `RPi-FED3.desktop` or opens as a text file, right-click it → **Allow Launching**, then open it again. Re-run `./install.sh` after a `git pull` to refresh the shortcut. Launcher output goes to `pi/.app.log`.

Manual apt-only install (no shortcut):

```bash
sudo apt update
sudo apt install -y python3-serial python3-yaml python3-flask curl
python3 -c "import serial, yaml, flask"
```

Alternative: a project venv (uses [`requirements.txt`](requirements.txt)):

```bash
cd pi
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# then always:  source .venv/bin/activate   before app.py / launch-ui.sh
```

## Hardware

Run with **batteries installed** and both FEDs on a **powered USB hub** (own wall supply). Motor current plus charging can brown out Pi USB ports otherwise.

## Operator web UI: `app.py`

```bash
cd pi
python3 app.py                       # serves on port 8080
python3 app.py --port 8000           # optional port
```

Open `http://<pi-address>:8080` (e.g. `http://raspberrypi.local:8080`) from any browser on the same network. There is **no authentication**: use it on a trusted lab network only.

Rules are stored in **`rules/active.yaml`** (gitignored). On first launch the app copies [`rules/example.yaml`](../rules/example.yaml) there if needed, so editing rules in the UI does not dirty the git checkout and `git pull` stays clean.

The page has four parts:

| Section | What it does |
|---------|--------------|
| **Session** | Live pellet / reversal counts per FED, **Start session** (asks for confirmation, shows the rules summary), **Stop session** |
| **Devices** | Pick a detected device and **Bind / identify**: the FED receives `HELLO <role>` and flashes **blue** + beeps, then you confirm it is the physical unit you meant. Also **Identify**, **Unbind**, and **Ping both** (with latency) |
| **Rules** | Summary of the loaded rules, **Reload from file** (YAML syntax errors with line numbers and field errors are listed; Start is disabled until fixed), and an **Edit rules** form (stop condition, sync flags, **FED B mirrors A** checkbox that locks B’s fields) |
| **Event log** | Timestamped `EVT` lines from both FEDs plus status messages |
| **Git Pull** (header) | Runs `git pull --ff-only` on the repo (only while idle). Keeps `active.yaml` / `devices.yaml`. If Python code changed, restart the app to load it. |

### Device binding

Bindings persist in `pi/devices.yaml` (machine-specific, git-ignored; see `devices.example.yaml`). Stable `/dev/serial/by-id/...` paths are used when available. Only detected FED ports can be bound. Before every start, both devices are identified and pinged again.

```mermaid
flowchart LR
  unbound[Unbound] -->|Bind_identify_HELLO| pending[Pending_confirm]
  pending -->|Yes_thats_FED| bound[Bound]
  pending -->|Cancel| unbound
  bound -->|Unbind| unbound
  bound -->|Identify_again| bound
```

### Session state machine

While the session is not `idle`, bind/rules edits are locked; only **Stop** is available once `running`.

```mermaid
stateDiagram-v2
  [*] --> idle
  idle --> starting: Start
  starting --> running: START_ACKs_ok
  starting --> idle: preflight_or_SET_failed
  running --> stopping: Stop_or_rules_or_link_lost
  stopping --> idle: STOP_sent
```

### Starting and monitoring a session

Start runs pre-flight (identify + ping both), sends local time (`SET_TIME`) and each device's `initial` parameters from the rules, then sends `START` to both.

```mermaid
flowchart TD
  startBtn[Start_clicked] --> preflight[Identify_and_PING_A_and_B]
  preflight --> apply[SET_TIME_and_SET_params]
  apply --> startBoth[START_A_and_B]
  startBoth --> monitor[Monitor_EVTs_and_counters]
  monitor -->|operator_Stop| stopBoth[STOP_both]
  monitor -->|rules_stop_met| stopBoth
  monitor -->|link_lost| stopBoth
  stopBoth --> idle[Back_to_idle]
```

- The rules `session.stop` condition (`total_pellets` / `reversals`, scope `each` / `either`) stops both automatically. With `sync_stop: false`, each device stops individually when it reaches the value.
- If a FED is mid-dispense, `STOP` is queued on its serial line and applies when it finishes.
- The SD card CSV on each FED remains the scientific record.

### Rules editing

Runtime rules: **`../rules/active.yaml`** (local only). Template in git: [`../rules/example.yaml`](../rules/example.yaml). Edit via the web form, or hand-edit `active.yaml` and use **Reload from file**. Saving from the form rewrites `active.yaml` (comments are not preserved).

If an older install edited `example.yaml` and `git pull` asks to merge, move your changes aside then reset the tracked file:

```bash
cd ~/RPi-FED3
cp rules/example.yaml rules/active.yaml   # keep your edits as the runtime file
git checkout -- rules/example.yaml
git pull
```

## Low-level tester: `fed_tester.py`

For debugging serial/protocol issues without the web UI:

```bash
python3 fed_tester.py list
python3 fed_tester.py test --port-a /dev/ttyACM0 --port-b /dev/ttyACM1 --mirror
python3 fed_tester.py feed --port /dev/ttyACM0
python3 fed_tester.py repl --port /dev/ttyACM0 --role A
```

## Coming soon

- Optional systemd service for always-on UI
- udev notes for `/dev/serial/by-id/`
