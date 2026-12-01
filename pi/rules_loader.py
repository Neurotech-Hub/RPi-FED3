"""Load and validate experiment rules YAML (see rules/README.md)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_RULES_PATH = REPO_ROOT / "rules" / "example.yaml"
# Runtime file (gitignored). The web UI reads/writes this so `git pull` stays clean.
DEFAULT_RULES_PATH = REPO_ROOT / "rules" / "active.yaml"


def ensure_active_rules(path: Path = DEFAULT_RULES_PATH) -> Path:
    """
    Make sure the runtime rules file exists.

    If `path` is missing and equals the default active.yaml, copy from example.yaml.
    """
    if path.exists():
        return path
    if path.resolve() == DEFAULT_RULES_PATH.resolve() and EXAMPLE_RULES_PATH.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(EXAMPLE_RULES_PATH.read_text())
        return path
    raise FileNotFoundError(f"Rules file not found: {path}")

STOP_CONDITIONS = ("none", "total_pellets", "reversals")
STOP_SCOPES = ("each", "either")
DEVICE_KEYS = {"fed_a": "A", "fed_b": "B"}
INITIAL_FIELDS = (
    "prob_left",
    "prob_right",
    "pelletsToSwitch",
    "timeoutIncorrect",
    "allowBlockRepeat",
)


@dataclass
class StopRule:
    condition: str = "none"
    value: Optional[int] = None
    scope: str = "each"


@dataclass
class Rules:
    sync_start: bool = True
    sync_stop: bool = True
    stop: StopRule = field(default_factory=StopRule)
    initial: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # role -> params
    coordination_mode: str = "independent"
    mirror_b: bool = False  # B = swapped probs from A + same other params
    raw: Dict[str, Any] = field(default_factory=dict)


def apply_mirror_b(initial: Dict[str, Dict[str, Any]]) -> None:
    """Overwrite B from A: swapped L/R probs, same pelletsToSwitch/timeout/allowBlockRepeat."""
    a = initial["A"]
    initial["B"] = {
        "prob_left": a["prob_right"],
        "prob_right": a["prob_left"],
        "pelletsToSwitch": a["pelletsToSwitch"],
        "timeoutIncorrect": a["timeoutIncorrect"],
        "allowBlockRepeat": a["allowBlockRepeat"],
    }


class RulesError(Exception):
    """Raised with one or more human-readable problems."""

    def __init__(self, problems: List[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def validate(data: Any) -> Tuple[Optional[Rules], List[str]]:
    """Return (Rules, []) on success or (None, problems)."""
    problems: List[str] = []
    if not isinstance(data, dict):
        return None, ["top level must be a mapping (session / devices / coordination)"]

    # coordination
    coord = data.get("coordination") or {}
    if not isinstance(coord, dict):
        problems.append("coordination: must be a mapping")
        coord = {}
    mode = coord.get("mode", "independent")
    if mode != "independent":
        problems.append(f"coordination.mode: must be 'independent' (got {mode!r})")
    mirror_b = coord.get("mirror_b", False)
    if not isinstance(mirror_b, bool):
        problems.append(f"coordination.mirror_b: true or false required (got {mirror_b!r})")
        mirror_b = False

    # session
    session = data.get("session") or {}
    if not isinstance(session, dict):
        problems.append("session: must be a mapping")
        session = {}
    sync_start = session.get("sync_start", True)
    sync_stop = session.get("sync_stop", True)
    for name, val in (("sync_start", sync_start), ("sync_stop", sync_stop)):
        if not isinstance(val, bool):
            problems.append(f"session.{name}: must be true or false (got {val!r})")

    stop_raw = session.get("stop") or {}
    if not isinstance(stop_raw, dict):
        problems.append("session.stop: must be a mapping")
        stop_raw = {}
    cond = stop_raw.get("condition", "none")
    value = stop_raw.get("value")
    scope = stop_raw.get("scope", "each")
    if cond not in STOP_CONDITIONS:
        problems.append(
            f"session.stop.condition: must be one of {list(STOP_CONDITIONS)} (got {cond!r})"
        )
    if scope not in STOP_SCOPES:
        problems.append(
            f"session.stop.scope: must be one of {list(STOP_SCOPES)} (got {scope!r})"
        )
    if cond in ("total_pellets", "reversals"):
        if not _is_int(value) or value < 1:
            problems.append(
                f"session.stop.value: required integer >= 1 when condition is {cond!r} "
                f"(got {value!r})"
            )
    elif cond == "none" and value is not None:
        # tolerated, ignored
        value = None

    # devices
    devices = data.get("devices")
    initial: Dict[str, Dict[str, Any]] = {}
    if not isinstance(devices, dict):
        problems.append("devices: required mapping with fed_a and fed_b")
        devices = {}
    for key, role in DEVICE_KEYS.items():
        dev = devices.get(key)
        if not isinstance(dev, dict):
            problems.append(f"devices.{key}: missing or not a mapping")
            continue
        init = dev.get("initial")
        if not isinstance(init, dict):
            problems.append(f"devices.{key}.initial: missing or not a mapping")
            continue
        clean: Dict[str, Any] = {}
        for name in INITIAL_FIELDS:
            if name not in init:
                problems.append(f"devices.{key}.initial.{name}: missing")
                continue
            val = init[name]
            path = f"devices.{key}.initial.{name}"
            if name in ("prob_left", "prob_right"):
                if not _is_int(val) or not 0 <= val <= 100:
                    problems.append(f"{path}: integer 0-100 required (got {val!r})")
                    continue
            elif name == "pelletsToSwitch":
                if not _is_int(val) or val < 1:
                    problems.append(f"{path}: integer >= 1 required (got {val!r})")
                    continue
            elif name == "timeoutIncorrect":
                if not _is_int(val) or val < 0:
                    problems.append(f"{path}: integer >= 0 required (got {val!r})")
                    continue
            elif name == "allowBlockRepeat":
                if not isinstance(val, bool):
                    problems.append(f"{path}: true or false required (got {val!r})")
                    continue
            clean[name] = val
        initial[role] = clean

    if problems:
        return None, problems

    if mirror_b and "A" in initial and "B" in initial:
        apply_mirror_b(initial)

    return (
        Rules(
            sync_start=sync_start,
            sync_stop=sync_stop,
            stop=StopRule(condition=cond, value=value, scope=scope),
            initial=initial,
            coordination_mode=mode,
            mirror_b=mirror_b,
            raw=data,
        ),
        [],
    )


def load_rules(path: Path = DEFAULT_RULES_PATH) -> Rules:
    """Load + validate. Raises RulesError with line-aware YAML errors or field problems."""
    try:
        ensure_active_rules(path)
        text = path.read_text()
    except OSError as exc:
        raise RulesError([f"cannot read {path}: {exc}"]) from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc)
        raise RulesError([f"YAML syntax error{where}: {problem}"]) from exc
    rules, problems = validate(data)
    if rules is None:
        raise RulesError(problems)
    return rules


def save_rules(rules: Rules, path: Path = DEFAULT_RULES_PATH) -> None:
    """Write rules back as YAML (comments from hand-edited files are not preserved)."""
    if rules.mirror_b:
        apply_mirror_b(rules.initial)
    data = {
        "session": {
            "sync_start": rules.sync_start,
            "sync_stop": rules.sync_stop,
            "stop": {
                "condition": rules.stop.condition,
                "value": rules.stop.value,
                "scope": rules.stop.scope,
            },
        },
        "devices": {
            "fed_a": {"role": "A", "initial": dict(rules.initial["A"])},
            "fed_b": {"role": "B", "initial": dict(rules.initial["B"])},
        },
        "coordination": {
            "mode": rules.coordination_mode,
            "mirror_b": rules.mirror_b,
        },
    }
    header = (
        "# Dual-FED Bandit rules (runtime file; see rules/README.md).\n"
        "# Written by the web UI. Prefer editing via the UI so git pull stays clean.\n"
        "# Template in the repo: rules/example.yaml\n\n"
    )
    path.write_text(header + yaml.safe_dump(data, sort_keys=False))


def rules_to_form(rules: Rules) -> Dict[str, Any]:
    """Flat JSON-friendly structure for the web rules editor."""
    return {
        "sync_start": rules.sync_start,
        "sync_stop": rules.sync_stop,
        "mirror_b": rules.mirror_b,
        "stop": {
            "condition": rules.stop.condition,
            "value": rules.stop.value,
            "scope": rules.stop.scope,
        },
        "devices": {role: dict(rules.initial[role]) for role in ("A", "B")},
    }


def form_to_rules(form: Any) -> Tuple[Optional[Rules], List[str]]:
    """Validate a web-editor payload (same schema as rules_to_form). Returns (Rules, problems)."""
    if not isinstance(form, dict):
        return None, ["request body must be a JSON object"]
    devices = form.get("devices")
    if not isinstance(devices, dict):
        return None, ["devices: missing"]
    # When mirroring, B fields may be disabled/stale in the UI; derive from A before validate.
    if form.get("mirror_b") and isinstance(devices.get("A"), dict):
        a = devices["A"]
        devices = dict(devices)
        devices["B"] = {
            "prob_left": a.get("prob_right"),
            "prob_right": a.get("prob_left"),
            "pelletsToSwitch": a.get("pelletsToSwitch"),
            "timeoutIncorrect": a.get("timeoutIncorrect"),
            "allowBlockRepeat": a.get("allowBlockRepeat"),
        }
    data = {
        "session": {
            "sync_start": form.get("sync_start"),
            "sync_stop": form.get("sync_stop"),
            "stop": form.get("stop") or {},
        },
        "devices": {
            "fed_a": {"role": "A", "initial": devices.get("A")},
            "fed_b": {"role": "B", "initial": devices.get("B")},
        },
        "coordination": {
            "mode": "independent",
            "mirror_b": form.get("mirror_b", False),
        },
    }
    return validate(data)


def summarize(rules: Rules) -> str:
    """Short human-readable summary for the UI."""
    lines = [
        f"Coordination: {rules.coordination_mode}"
        + (" (B mirrors A)" if rules.mirror_b else "")
    ]
    s = rules.stop
    if s.condition == "none":
        lines.append("Stop: none (operator stops)")
    else:
        lines.append(f"Stop: {s.value} {s.condition} ({s.scope})")
    lines.append(
        f"Sync: start={'yes' if rules.sync_start else 'no'} "
        f"stop={'yes' if rules.sync_stop else 'no'}"
    )
    for role in ("A", "B"):
        p = rules.initial[role]
        lines.append(
            f"FED {role}: L/R {p['prob_left']}/{p['prob_right']}  "
            f"pelletsToSwitch={p['pelletsToSwitch']}  "
            f"timeout={p['timeoutIncorrect']}s  "
            f"blockRepeat={'yes' if p['allowBlockRepeat'] else 'no'}"
        )
    return "\n".join(lines)
