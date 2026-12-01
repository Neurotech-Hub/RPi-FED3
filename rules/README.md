# Experiment rules

YAML files here define session parameters for the Pi control software. The FED sketch does **not** read these files; the Pi translates them into serial `SET` / `START` / `STOP` commands.

| File | Role |
|------|------|
| [`example.yaml`](example.yaml) | Template in git |
| `active.yaml` | Runtime file the web UI reads/writes (**gitignored**). Created from the example on first launch. |

Do not edit `example.yaml` on the Pi for experiments — that makes `git pull` conflict.

## Coordination mode

Under `coordination.mode`:

| Key | Meaning |
|-----|---------|
| `mode` | Must be `independent` (each FED runs its own Bandit loop; Pi only syncs start/stop/time/params). |
| `mirror_b` | If `true`, FED B is derived from A: swapped `prob_left`/`prob_right`, and the same `pelletsToSwitch`, `timeoutIncorrect`, and `allowBlockRepeat`. The web UI locks B’s fields while this is on. |

Event-coupled behavior (poke on A changes B live) is out of scope for v1 — do not use other `mode` values yet.

## Device parameters (`devices.*.initial`)

Sent to each FED via `SET` before `START`:

| Key | Meaning |
|-----|---------|
| `prob_left` / `prob_right` | Reward probabilities (0–100) |
| `pelletsToSwitch` | Pellets per block before the FED **switches** left/right probs (on-device Bandit block switch). Emits `EVT BLOCK_SWITCH`. |
| `timeoutIncorrect` | Incorrect-poke timeout (seconds) |
| `allowBlockRepeat` | After `pelletsToSwitch` pellets, the FED picks a new high-prob side from `{80,20}`. If `false` (typical), it keeps resampling until that side **differs** from the previous block — a forced reversal. If `true`, the next block can randomly be the **same** L/R assignment again. |

Block / probability switching is handled **on the FED** using `pelletsToSwitch` (stock Bandit `{80,20}` pool unless the Pi overrides with later `SET`s). The Pi does not need to drive each reversal unless you choose to.

## Stop condition

Under `session.stop`:

| `condition` | Meaning | `value` |
|-------------|---------|---------|
| `none` | No auto-stop; run until the operator stops | ignored (`null`) |
| `total_pellets` | Stop after this many pellets | integer ≥ 1 |
| `reversals` | Stop after this many probability block switches | integer ≥ 1 |

`scope` (when `condition` is not `none`):

| `scope` | Meaning |
|---------|---------|
| `each` | Wait until **every** FED reaches `value`, then `STOP` both |
| `either` | `STOP` both as soon as **any** FED reaches `value` |

Examples:

```yaml
# Operator-controlled end
stop:
  condition: none
  value: null
  scope: each

# 100 pellets on each device, then stop the pair
stop:
  condition: total_pellets
  value: 100
  scope: each

# Five block reversals on either device ends the session
stop:
  condition: reversals
  value: 5
  scope: either
```

Pellet and reversal counts are tracked by the Pi from serial events (`EVT LEFT/RIGHT reward=1`, `EVT BLOCK_SWITCH`), not by parsing the SD CSV live.

## Session sync

| Key | Meaning |
|-----|---------|
| `sync_start` | Reserved. `START` is always sent to both FEDs back-to-back, each waiting for its ACK |
| `sync_stop` | Pi sends `STOP` to both together (rules stop or operator) |
