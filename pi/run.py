#!/usr/bin/env python3
"""
RPi-FED3 operator controller: bind A/B devices, confirm identity, manage rules,
start/stop and monitor a dual-FED Bandit session.

  python3 run.py
  python3 run.py --rules ../rules/example.yaml

Author: Matt Gaidica (gaidica@wustl.edu), Neurotech Hub
"""

from __future__ import annotations

import argparse
import re
import select
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

from devices_config import DEFAULT_PATH as DEVICES_PATH
from devices_config import ROLES, load_devices, save_devices
from fed_serial import (
    FedLink,
    by_id_path,
    discover_ports,
    expect_ack,
    is_by_id,
    open_fed,
    serial,
    set_time_cmd,
)
from rules_editor import edit_rules
from rules_loader import DEFAULT_RULES_PATH, Rules, RulesError, load_rules, summarize

STOP_ACK_TIMEOUT_S = 15.0  # FED may be mid-Feed(); STOP is queued on the serial line


def ts() -> str:
    return time.strftime("%H:%M:%S")


class Controller:
    def __init__(self, rules_path: Path):
        self.rules_path = rules_path
        self.rules: Optional[Rules] = None
        self.bindings: Dict[str, Optional[str]] = {r: None for r in ROLES}
        self.links: Dict[str, Optional[FedLink]] = {r: None for r in ROLES}
        self.confirmed: Dict[str, bool] = {r: False for r in ROLES}  # identified this launch

    # ---- setup helpers -------------------------------------------------

    def load_bindings(self) -> None:
        try:
            self.bindings = load_devices()
        except ValueError as exc:
            print(f"Warning: {exc}\nStarting with no bindings.")
            self.bindings = {r: None for r in ROLES}

    def reload_rules(self, quiet: bool = False) -> bool:
        """Re-read rules from disk. Keeps last-good rules on error."""
        try:
            self.rules = load_rules(self.rules_path)
        except RulesError as exc:
            print(f"\nRules error in {self.rules_path}:")
            for p in exc.problems:
                print(f"  - {p}")
            if self.rules is not None:
                print("(keeping last good rules)")
            return False
        if not quiet:
            print(f"Loaded {self.rules_path}")
        return True

    def close_link(self, role: str) -> None:
        link = self.links.get(role)
        if link is not None:
            try:
                link.close()
            except Exception:  # noqa: BLE001
                pass
        self.links[role] = None

    def close_all(self) -> None:
        for r in ROLES:
            self.close_link(r)

    def get_link(self, role: str) -> FedLink:
        """Return an open link for a bound role (opens on demand)."""
        port = self.bindings.get(role)
        if not port:
            raise RuntimeError(f"role {role} is not bound")
        link = self.links.get(role)
        if link is not None and link.ser.is_open and link.port == port:
            return link
        self.close_link(role)
        print(f"  Opening {port} for {role} ...")
        link = open_fed(port, role)
        self.links[role] = link
        return link

    # ---- identify / ping -----------------------------------------------

    def identify(self, role: str) -> str:
        """HELLO <role>: device flashes blue + beeps. Returns the ACK line."""
        link = self.get_link(role)
        ack = expect_ack(link, "ACK HELLO", f"HELLO {role}")
        m = re.search(r"role=(\S+)", ack)
        got = m.group(1) if m else "?"
        if got != role:
            raise RuntimeError(f"device answered role={got}, expected {role}")
        self.confirmed[role] = True
        return ack

    def ping(self, role: str) -> float:
        link = self.get_link(role)
        t0 = time.monotonic()
        expect_ack(link, "PONG", "PING")
        return (time.monotonic() - t0) * 1000.0

    # ---- menu actions --------------------------------------------------

    def show_ports(self) -> None:
        cands = [by_id_path(p) for p in discover_ports()]
        print("\nDetected serial devices:")
        if not cands:
            print("  (none)")
        for i, p in enumerate(cands, 1):
            tag = ""
            for r in ROLES:
                if self.bindings[r] == p:
                    tag = f"  <- bound as {r}"
            warn = "" if is_by_id(p) else "  (no stable by-id path)"
            print(f"  {i}) {p}{tag}{warn}")
        print("\nBindings:")
        for r in ROLES:
            port = self.bindings[r]
            present = bool(port) and (port in cands or any(by_id_path(c) == port for c in cands))
            status = "unbound" if not port else ("present" if present else "MISSING")
            idf = "yes" if self.confirmed[r] else "no"
            print(f"  {r}: {port or '-'}  [{status}]  identified this session: {idf}")

    def bind(self, role: str) -> None:
        cands = [by_id_path(p) for p in discover_ports()]
        if not cands:
            print("No candidate devices found. Check USB hub / power.")
            return
        print(f"\nBind role {role} to which device?")
        for i, p in enumerate(cands, 1):
            other = [r for r in ROLES if r != role and self.bindings[r] == p]
            note = f"  (currently {other[0]})" if other else ""
            print(f"  {i}) {p}{note}")
        raw = input("number (blank to cancel)> ").strip()
        if not raw:
            return
        try:
            port = cands[int(raw) - 1]
        except (ValueError, IndexError):
            print("Invalid choice.")
            return
        for other in ROLES:
            if other != role and self.bindings[other] == port:
                print(f"That port is bound to {other}. Unbind {other} first.")
                return

        old = self.bindings[role]
        self.close_link(role)
        self.bindings[role] = port
        self.confirmed[role] = False
        try:
            ack = self.identify(role)
        except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
            print(f"Could not talk to device: {exc}")
            self.close_link(role)
            self.bindings[role] = old
            return
        print(f"  {ack}")
        print(f"\nThe FED you selected should be flashing BLUE and beeping now.")
        ok = input(f"Is that the physical FED you want as '{role}'? [y/N] ").strip().lower()
        if ok != "y":
            print("Binding cancelled.")
            self.close_link(role)
            self.bindings[role] = old
            self.confirmed[role] = False
            return
        save_devices(self.bindings)
        print(f"Bound {role} -> {port} (saved to {DEVICES_PATH.name})")

    def unbind(self, role: str) -> None:
        if not self.bindings[role]:
            print(f"{role} is already unbound.")
            return
        self.close_link(role)
        self.bindings[role] = None
        self.confirmed[role] = False
        save_devices(self.bindings)
        print(f"Unbound {role}.")

    def ping_all(self) -> None:
        print()
        for r in ROLES:
            if not self.bindings[r]:
                print(f"  {r}: unbound")
                continue
            try:
                ms = self.ping(r)
                print(f"  {r}: PONG ({ms:.0f} ms)  {self.bindings[r]}")
            except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
                print(f"  {r}: FAIL - {exc}")
                self.close_link(r)

    def identify_menu(self, role: str) -> None:
        if not self.bindings[role]:
            print(f"{role} is unbound.")
            return
        try:
            ack = self.identify(role)
            print(f"  {ack}")
            print(f"  FED '{role}' should be flashing BLUE and beeping.")
        except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
            print(f"  FAIL - {exc}")
            self.close_link(role)

    def view_rules(self) -> None:
        if self.rules is None:
            print("No valid rules loaded.")
            return
        print(f"\nRules: {self.rules_path}")
        print(summarize(self.rules))

    def edit(self) -> None:
        if self.rules is None:
            print("Fix or reload the rules file before using the editor.")
            return
        saved = edit_rules(self.rules, self.rules_path)
        if saved is not None:
            self.reload_rules(quiet=True)

    # ---- session -------------------------------------------------------

    def preflight(self) -> bool:
        if self.rules is None:
            print("Cannot start: no valid rules loaded.")
            return False
        for r in ROLES:
            if not self.bindings[r]:
                print(f"Cannot start: role {r} is not bound.")
                return False
        print("\nPre-flight: identifying both devices (watch for BLUE flash) ...")
        for r in ROLES:
            try:
                ack = self.identify(r)
                ms = self.ping(r)
                print(f"  {r}: {ack}  ({ms:.0f} ms)")
            except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
                print(f"  {r}: FAIL - {exc}")
                self.close_link(r)
                return False
        return True

    def apply_params(self) -> bool:
        assert self.rules is not None
        for r in ROLES:
            link = self.get_link(r)
            try:
                expect_ack(link, "ACK SET_TIME", set_time_cmd())
                for key, val in self.rules.initial[r].items():
                    if isinstance(val, bool):
                        val = int(val)
                    expect_ack(link, "ACK SET", f"SET {key} {val}")
                print(f"  {r}: time + parameters applied")
            except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
                print(f"  {r}: FAIL applying parameters - {exc}")
                return False
        return True

    def send_stop(self, roles: List[str]) -> None:
        for r in roles:
            link = self.links.get(r)
            if link is None:
                continue
            try:
                expect_ack(link, "ACK STOP", "STOP", timeout_s=STOP_ACK_TIMEOUT_S)
                print(f"[{ts()}] {r}: STOP acknowledged")
            except TimeoutError:
                print(
                    f"[{ts()}] {r}: no STOP ack yet (device busy, e.g. dispensing). "
                    "STOP is queued and will apply when it finishes."
                )
            except (OSError, serial.SerialException, RuntimeError) as exc:
                print(f"[{ts()}] {r}: STOP failed - {exc}")

    def start_session(self) -> None:
        if not self.preflight():
            return
        assert self.rules is not None
        rules = self.rules
        print("\nApplying time and parameters ...")
        if not self.apply_params():
            return

        print(f"\n{summarize(rules)}\n")
        if input("Start session? [y/N] ").strip().lower() != "y":
            print("Not started.")
            return

        started: List[str] = []
        try:
            if rules.sync_start:
                for r in ROLES:  # back-to-back
                    expect_ack(self.get_link(r), "ACK START", "START")
                    started.append(r)
            else:
                for r in ROLES:
                    input(f"Press Enter to START {r} ...")
                    expect_ack(self.get_link(r), "ACK START", "START")
                    started.append(r)
        except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
            print(f"START failed: {exc}")
            self.send_stop(started)
            return

        print(f"\n[{ts()}] Session running. Type 's' + Enter to STOP, or Ctrl+C.\n")
        self.monitor(rules)

    def monitor(self, rules: Rules) -> None:
        pellets = {r: 0 for r in ROLES}
        reversals = {r: 0 for r in ROLES}
        bufs = {r: b"" for r in ROLES}
        active = set(ROLES)  # roles still running
        stop = rules.stop
        counts = pellets if stop.condition == "total_pellets" else reversals

        def summary() -> str:
            return " | ".join(
                f"{r}: {pellets[r]} pellets {reversals[r]} rev" for r in ROLES
            )

        def reached(role: str) -> bool:
            return (
                stop.condition != "none"
                and stop.value is not None
                and counts[role] >= stop.value
            )

        reason = "operator"
        try:
            while active:
                for r in list(active):
                    link = self.links[r]
                    assert link is not None
                    try:
                        waiting = link.ser.in_waiting
                        if waiting:
                            bufs[r] += link.ser.read(waiting)
                    except (OSError, serial.SerialException) as exc:
                        print(f"[{ts()}] {r}: LINK LOST ({exc})")
                        reason = f"link lost on {r}"
                        raise StopIteration
                    while b"\n" in bufs[r]:
                        raw, bufs[r] = bufs[r].split(b"\n", 1)
                        line = raw.decode("utf-8", errors="replace").strip()
                        if not line:
                            continue
                        if line.startswith("EVT LEFT") or line.startswith("EVT RIGHT"):
                            if "reward=1" in line:
                                pellets[r] += 1
                        elif line.startswith("EVT BLOCK_SWITCH"):
                            reversals[r] += 1
                        print(f"[{ts()}] {r}: {line}    ({summary()})")

                if stop.condition != "none":
                    if rules.sync_stop:
                        hit = (
                            all(reached(r) for r in ROLES)
                            if stop.scope == "each"
                            else any(reached(r) for r in ROLES)
                        )
                        if hit:
                            reason = f"rules ({stop.value} {stop.condition}, {stop.scope})"
                            break
                    else:
                        # No sync: each device stops by itself when it reaches the value.
                        for r in list(active):
                            if reached(r):
                                print(f"[{ts()}] {r}: stop condition reached")
                                self.send_stop([r])
                                active.discard(r)
                        if not active:
                            reason = "rules (all devices reached stop)"
                            break

                if select.select([sys.stdin], [], [], 0.1)[0]:
                    cmd = sys.stdin.readline().strip().lower()
                    if cmd in ("s", "stop"):
                        reason = "operator"
                        break
                    if cmd in ("", "status"):
                        print(f"[{ts()}] {summary()}")
        except StopIteration:
            pass
        except KeyboardInterrupt:
            print()
            reason = "operator (Ctrl+C)"

        print(f"\n[{ts()}] Stopping: {reason}")
        self.send_stop(sorted(active))
        print(f"[{ts()}] Final: {summary()}")
        print("SD card CSV on each FED remains the scientific record.\n")

    # ---- main menu -----------------------------------------------------

    def menu(self) -> None:
        self.load_bindings()
        self.reload_rules()
        while True:
            print(
                "\n=== RPi-FED3 ===\n"
                "  1) Ports and bindings\n"
                "  2) Bind A      3) Bind B      4) Unbind A/B\n"
                "  5) Ping both   6) Identify A  7) Identify B\n"
                "  8) View rules  9) Reload rules  e) Edit rules\n"
                "  s) START session\n"
                "  q) Quit"
            )
            choice = input("> ").strip().lower()
            try:
                if choice == "1":
                    self.show_ports()
                elif choice == "2":
                    self.bind("A")
                elif choice == "3":
                    self.bind("B")
                elif choice == "4":
                    which = input("Unbind which (A/B)? ").strip().upper()
                    if which in ROLES:
                        self.unbind(which)
                elif choice == "5":
                    self.ping_all()
                elif choice == "6":
                    self.identify_menu("A")
                elif choice == "7":
                    self.identify_menu("B")
                elif choice == "8":
                    self.view_rules()
                elif choice == "9":
                    self.reload_rules()
                elif choice == "e":
                    self.edit()
                elif choice == "s":
                    self.start_session()
                elif choice in ("q", "quit", "exit"):
                    break
                elif choice:
                    print("Unknown choice.")
            except (KeyboardInterrupt, EOFError):
                print()
                break
            except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
                print(f"Error: {exc}")
        self.close_all()


def main() -> int:
    ap = argparse.ArgumentParser(description="RPi-FED3 dual-FED controller")
    ap.add_argument(
        "--rules",
        type=Path,
        default=DEFAULT_RULES_PATH,
        help=f"Rules YAML (default: {DEFAULT_RULES_PATH})",
    )
    args = ap.parse_args()
    Controller(args.rules).menu()
    return 0


if __name__ == "__main__":
    sys.exit(main())
