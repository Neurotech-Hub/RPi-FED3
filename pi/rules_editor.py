"""Prompt-driven rules editor (no hand-written YAML needed)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Callable, Optional

from rules_loader import (
    DEFAULT_RULES_PATH,
    STOP_CONDITIONS,
    STOP_SCOPES,
    Rules,
    StopRule,
    save_rules,
    summarize,
)


def _ask(prompt: str, current: Any, parse: Callable[[str], Any]) -> Any:
    """Prompt until valid; blank keeps current value."""
    while True:
        raw = input(f"  {prompt} [{current}]: ").strip()
        if raw == "":
            return current
        try:
            return parse(raw)
        except ValueError as exc:
            print(f"    invalid: {exc}")


def _int_range(lo: int, hi: Optional[int] = None) -> Callable[[str], int]:
    def parse(s: str) -> int:
        try:
            v = int(s)
        except ValueError:
            raise ValueError("enter a whole number")
        if v < lo or (hi is not None and v > hi):
            rng = f"{lo}-{hi}" if hi is not None else f">= {lo}"
            raise ValueError(f"must be {rng}")
        return v

    return parse


def _yes_no(s: str) -> bool:
    low = s.lower()
    if low in ("y", "yes", "true", "1"):
        return True
    if low in ("n", "no", "false", "0"):
        return False
    raise ValueError("enter y or n")


def _choice(options: tuple) -> Callable[[str], str]:
    def parse(s: str) -> str:
        if s in options:
            return s
        raise ValueError(f"choose one of: {', '.join(options)}")

    return parse


def _edit_stop(rules: Rules) -> None:
    print("\nStop condition")
    cond = _ask(f"condition ({'/'.join(STOP_CONDITIONS)})", rules.stop.condition, _choice(STOP_CONDITIONS))
    if cond == "none":
        rules.stop = StopRule(condition="none", value=None, scope=rules.stop.scope)
        return
    default_val = rules.stop.value if rules.stop.value else 100
    value = _ask("value (count)", default_val, _int_range(1))
    scope = _ask(f"scope ({'/'.join(STOP_SCOPES)})", rules.stop.scope, _choice(STOP_SCOPES))
    rules.stop = StopRule(condition=cond, value=value, scope=scope)


def _edit_device(rules: Rules, role: str) -> None:
    print(f"\nFED {role} initial parameters (Enter keeps current)")
    p = rules.initial[role]
    p["prob_left"] = _ask("prob_left (0-100)", p["prob_left"], _int_range(0, 100))
    p["prob_right"] = _ask("prob_right (0-100)", p["prob_right"], _int_range(0, 100))
    p["pelletsToSwitch"] = _ask("pelletsToSwitch", p["pelletsToSwitch"], _int_range(1))
    p["timeoutIncorrect"] = _ask("timeoutIncorrect (s)", p["timeoutIncorrect"], _int_range(0))
    p["allowBlockRepeat"] = _ask("allowBlockRepeat (y/n)", "y" if p["allowBlockRepeat"] else "n", _yes_no)
    if isinstance(p["allowBlockRepeat"], str):
        p["allowBlockRepeat"] = _yes_no(p["allowBlockRepeat"])


def _mirror(rules: Rules) -> None:
    a = rules.initial["A"]
    b = rules.initial["B"]
    b["prob_left"] = a["prob_right"]
    b["prob_right"] = a["prob_left"]
    print(f"  B set to mirror A: L/R {b['prob_left']}/{b['prob_right']}")


def edit_rules(rules: Rules, path: Path = DEFAULT_RULES_PATH) -> Optional[Rules]:
    """
    Interactive editor. Returns the saved Rules, or None if the user discarded changes.
    Edits a copy; nothing is written until the user chooses save.
    """
    work = copy.deepcopy(rules)
    while True:
        print("\n--- Rules editor ---")
        print(summarize(work))
        print(
            "\n  1) Stop condition\n"
            "  2) FED A parameters\n"
            "  3) FED B parameters\n"
            "  4) Set B to mirror A (swap L/R probabilities)\n"
            "  5) Sync start/stop\n"
            "  s) Save and return\n"
            "  q) Discard and return"
        )
        choice = input("edit> ").strip().lower()
        if choice == "1":
            _edit_stop(work)
        elif choice == "2":
            _edit_device(work, "A")
        elif choice == "3":
            _edit_device(work, "B")
        elif choice == "4":
            _mirror(work)
        elif choice == "5":
            work.sync_start = _ask("sync_start (y/n)", "y" if work.sync_start else "n", _yes_no)
            work.sync_stop = _ask("sync_stop (y/n)", "y" if work.sync_stop else "n", _yes_no)
            if isinstance(work.sync_start, str):
                work.sync_start = _yes_no(work.sync_start)
            if isinstance(work.sync_stop, str):
                work.sync_stop = _yes_no(work.sync_stop)
        elif choice == "s":
            save_rules(work, path)
            print(f"Saved {path}")
            return work
        elif choice == "q":
            print("Discarded.")
            return None
        else:
            print("Unknown choice.")
