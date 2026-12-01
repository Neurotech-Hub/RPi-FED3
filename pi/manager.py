"""
Session/device manager for the web UI.

Owns serial links, A/B bindings, rules, and the running session (monitor thread).
No terminal I/O: everything is exposed through methods that app.py calls.
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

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
from rules_loader import (
    DEFAULT_RULES_PATH,
    Rules,
    RulesError,
    ensure_active_rules,
    form_to_rules,
    load_rules,
    rules_to_form,
    save_rules,
    summarize,
)

STOP_ACK_TIMEOUT_S = 15.0  # FED may be mid-Feed(); STOP stays queued on the serial line
SERIAL_ERRORS = (OSError, serial.SerialException, TimeoutError, RuntimeError)


class UserError(Exception):
    """Operator-facing problem (bad state, device failure, ...)."""


class Manager:
    def __init__(self, rules_path: Path = DEFAULT_RULES_PATH):
        try:
            self.rules_path = ensure_active_rules(rules_path)
        except FileNotFoundError:
            self.rules_path = rules_path
        self.rules: Optional[Rules] = None
        self.rules_problems: List[str] = []

        try:
            self.bindings: Dict[str, Optional[str]] = load_devices()
        except ValueError:
            self.bindings = {r: None for r in ROLES}
        self.links: Dict[str, Optional[FedLink]] = {r: None for r in ROLES}
        self.confirmed: Dict[str, bool] = {r: False for r in ROLES}  # identified since launch
        self.pending: Dict[str, Optional[str]] = {r: None for r in ROLES}  # awaiting confirm
        self.pending_links: Dict[str, Optional[FedLink]] = {r: None for r in ROLES}

        self.cmd_lock = threading.RLock()  # serializes serial commands
        self.state_lock = threading.Lock()  # guards events / counters / state
        self.state = "idle"  # idle | starting | running | stopping
        self.stop_reason = ""
        self.started_at: Optional[float] = None
        self.stop_requested = threading.Event()
        self.thread: Optional[threading.Thread] = None

        self.events: Deque[dict] = deque(maxlen=3000)
        self._next_id = 1
        self.pellets = {r: 0 for r in ROLES}
        self.reversals = {r: 0 for r in ROLES}

        self.reload_rules()

    # ---- logging -------------------------------------------------------

    def log(self, kind: str, text: str, role: str = "") -> None:
        with self.state_lock:
            self.events.append(
                {
                    "id": self._next_id,
                    "t": time.strftime("%H:%M:%S"),
                    "kind": kind,  # info | evt | warn
                    "role": role,
                    "text": text,
                }
            )
            self._next_id += 1

    def events_since(self, since: int) -> List[dict]:
        with self.state_lock:
            return [e for e in self.events if e["id"] > since]

    # ---- helpers -------------------------------------------------------

    def _require_idle(self) -> None:
        if self.state != "idle":
            raise UserError(f"Session is {self.state}; stop it first.")

    def _check_role(self, role: str) -> str:
        role = (role or "").upper()
        if role not in ROLES:
            raise UserError("Role must be A or B.")
        return role

    def candidates(self) -> List[str]:
        return [by_id_path(p) for p in discover_ports()]

    def _drop_link(self, role: str) -> None:
        link = self.links.get(role)
        if link is not None:
            try:
                link.close()
            except Exception:  # noqa: BLE001
                pass
        self.links[role] = None
        self.confirmed[role] = False

    def _drop_pending(self, role: str) -> None:
        link = self.pending_links.get(role)
        if link is not None:
            try:
                link.close()
            except Exception:  # noqa: BLE001
                pass
        self.pending_links[role] = None
        self.pending[role] = None

    def close_all(self) -> None:
        self.stop_requested.set()
        if self.thread is not None:
            self.thread.join(timeout=STOP_ACK_TIMEOUT_S + 5)
        with self.cmd_lock:
            for r in ROLES:
                self._drop_link(r)
                self._drop_pending(r)

    def _get_link(self, role: str) -> FedLink:
        port = self.bindings.get(role)
        if not port:
            raise UserError(f"Role {role} is not bound.")
        link = self.links.get(role)
        if link is not None and link.ser.is_open and link.port == port:
            return link
        self._drop_link(role)
        self.log("info", f"Opening {port}", role)
        try:
            link = open_fed(port, role)
        except SERIAL_ERRORS as exc:
            raise UserError(f"Cannot open {port}: {exc}") from exc
        self.links[role] = link
        return link

    @staticmethod
    def _hello(link: FedLink, role: str) -> str:
        ack = expect_ack(link, "ACK HELLO", f"HELLO {role}")
        m = re.search(r"role=(\S+)", ack)
        got = m.group(1) if m else "?"
        if got != role:
            raise RuntimeError(f"device answered role={got}, expected {role}")
        return ack

    # ---- binding / identify / ping --------------------------------------

    def bind_identify(self, role: str, port: str) -> str:
        """Step 1 of binding: open the port and send HELLO so the FED flashes blue."""
        role = self._check_role(role)
        with self.cmd_lock:
            self._require_idle()
            if port not in self.candidates():
                raise UserError("That port is not a detected FED device (refresh the list).")
            for other in ROLES:
                if other != role and self.bindings[other] == port:
                    raise UserError(f"That port is already bound to {other}. Unbind {other} first.")
            self._drop_pending(role)
            link: Optional[FedLink] = None
            try:
                link = open_fed(port, role)
                ack = self._hello(link, role)
            except SERIAL_ERRORS as exc:
                if link is not None:
                    try:
                        link.close()
                    except Exception:  # noqa: BLE001
                        pass
                raise UserError(f"Could not talk to device: {exc}") from exc
            self.pending_links[role] = link
            self.pending[role] = port
            self.log("info", f"Bind {role}: {ack} - confirm the BLUE-flashing FED is the one you want", role)
            return ack

    def bind_confirm(self, role: str, port: str) -> None:
        """Step 2: operator confirmed the flashing FED; persist the binding."""
        role = self._check_role(role)
        with self.cmd_lock:
            self._require_idle()
            if self.pending.get(role) != port or self.pending_links.get(role) is None:
                raise UserError("Nothing to confirm for that role; run Identify first.")
            self._drop_link(role)
            self.links[role] = self.pending_links[role]
            self.pending_links[role] = None
            self.pending[role] = None
            self.bindings[role] = port
            self.confirmed[role] = True
            save_devices(self.bindings)
            self.log("info", f"Bound {role} -> {port}", role)

    def bind_cancel(self, role: str) -> None:
        role = self._check_role(role)
        with self.cmd_lock:
            self._drop_pending(role)
            self.log("info", f"Bind {role} cancelled", role)

    def unbind(self, role: str) -> None:
        role = self._check_role(role)
        with self.cmd_lock:
            self._require_idle()
            self._drop_link(role)
            self._drop_pending(role)
            self.bindings[role] = None
            save_devices(self.bindings)
            self.log("info", f"Unbound {role}", role)

    def identify(self, role: str) -> str:
        role = self._check_role(role)
        with self.cmd_lock:
            self._require_idle()
            try:
                ack = self._hello(self._get_link(role), role)
            except SERIAL_ERRORS as exc:
                self._drop_link(role)
                raise UserError(f"Identify {role} failed: {exc}") from exc
            self.confirmed[role] = True
            self.log("info", f"{ack} (device should flash BLUE and beep)", role)
            return ack

    def ping_all(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        with self.cmd_lock:
            self._require_idle()
            for r in ROLES:
                if not self.bindings[r]:
                    out[r] = {"ok": False, "error": "unbound"}
                    continue
                try:
                    link = self._get_link(r)
                    t0 = time.monotonic()
                    expect_ack(link, "PONG", "PING")
                    ms = round((time.monotonic() - t0) * 1000)
                    out[r] = {"ok": True, "ms": ms}
                    self.log("info", f"PONG ({ms} ms)", r)
                except (UserError, *SERIAL_ERRORS) as exc:
                    self._drop_link(r)
                    out[r] = {"ok": False, "error": str(exc)}
                    self.log("warn", f"Ping failed: {exc}", r)
        return out

    # ---- rules ---------------------------------------------------------

    def reload_rules(self) -> bool:
        try:
            self.rules = load_rules(self.rules_path)
            self.rules_problems = []
            return True
        except RulesError as exc:
            self.rules_problems = exc.problems
            # keep last good rules, if any
            return False

    def save_rules_form(self, form: Any) -> List[str]:
        """Validate and write rules from the web editor. Returns problems ([] on success)."""
        self._require_idle()
        rules, problems = form_to_rules(form)
        if rules is None:
            return problems
        save_rules(rules, self.rules_path)
        self.reload_rules()
        self.log("info", "Rules saved")
        return []

    # ---- session -------------------------------------------------------

    def start(self) -> None:
        """Preflight, apply time/params, START both, then run the monitor thread."""
        with self.cmd_lock:
            self._require_idle()
            self.reload_rules()  # pick up on-disk edits; refuse to run on invalid rules
            if self.rules is None or self.rules_problems:
                raise UserError("Rules file has errors; fix and reload before starting.")
            for r in ROLES:
                if not self.bindings[r]:
                    raise UserError(f"Role {r} is not bound.")
            rules = self.rules
            self.state = "starting"
            started: List[str] = []
            with self.state_lock:
                self.pellets = {r: 0 for r in ROLES}
                self.reversals = {r: 0 for r in ROLES}
                self.events.clear()
            try:
                self.log("info", "Pre-flight: identify + ping both devices")
                for r in ROLES:
                    link = self._get_link(r)
                    ack = self._hello(link, r)
                    t0 = time.monotonic()
                    expect_ack(link, "PONG", "PING")
                    self.confirmed[r] = True
                    self.log("info", f"{ack} ({round((time.monotonic() - t0) * 1000)} ms)", r)
                for r in ROLES:
                    link = self._get_link(r)
                    expect_ack(link, "ACK SET_TIME", set_time_cmd())
                    for key, val in rules.initial[r].items():
                        expect_ack(link, "ACK SET", f"SET {key} {int(val) if isinstance(val, bool) else val}")
                    self.log("info", "Time and parameters applied", r)
                self.stop_requested.clear()
                for r in ROLES:  # START sent back-to-back, each waiting for its ACK
                    expect_ack(self._get_link(r), "ACK START", "START")
                    started.append(r)
            except (UserError, *SERIAL_ERRORS) as exc:
                self.log("warn", f"Start failed: {exc}")
                self._send_stop(started)
                self.state = "idle"
                raise UserError(f"Start failed: {exc}") from exc

            self.started_at = time.time()
            self.stop_reason = ""
            self.state = "running"
            self.log("info", "Session running")
            self.thread = threading.Thread(target=self._monitor, args=(rules,), daemon=True)
            self.thread.start()

    def request_stop(self) -> None:
        if self.state == "starting":
            raise UserError("Session is still starting; try again in a moment.")
        if self.state != "running":
            raise UserError("No session is running.")
        self.stop_reason = "operator"
        self.stop_requested.set()

    def _send_stop(self, roles: List[str]) -> None:
        for r in roles:
            link = self.links.get(r)
            if link is None:
                continue
            try:
                expect_ack(link, "ACK STOP", "STOP", timeout_s=STOP_ACK_TIMEOUT_S)
                self.log("info", "STOP acknowledged", r)
            except TimeoutError:
                self.log(
                    "warn",
                    "No STOP ack yet (device busy, e.g. dispensing). STOP is queued and applies when it finishes.",
                    r,
                )
            except SERIAL_ERRORS as exc:
                self.log("warn", f"STOP failed: {exc}", r)

    def _monitor(self, rules: Rules) -> None:
        stop = rules.stop
        counts = self.pellets if stop.condition == "total_pellets" else self.reversals
        bufs = {r: b"" for r in ROLES}
        active = set(ROLES)

        def reached(role: str) -> bool:
            return (
                stop.condition != "none"
                and stop.value is not None
                and counts[role] >= stop.value
            )

        reason = "operator"
        try:
            while active and not self.stop_requested.is_set():
                for r in list(active):
                    link = self.links[r]
                    try:
                        waiting = link.ser.in_waiting  # type: ignore[union-attr]
                        if waiting:
                            bufs[r] += link.ser.read(waiting)  # type: ignore[union-attr]
                    except (OSError, serial.SerialException, AttributeError) as exc:
                        self.log("warn", f"LINK LOST ({exc})", r)
                        reason = f"link lost on {r}"
                        raise StopIteration
                    while b"\n" in bufs[r]:
                        raw, bufs[r] = bufs[r].split(b"\n", 1)
                        line = raw.decode("utf-8", errors="replace").strip()
                        if not line:
                            continue
                        with self.state_lock:
                            if line.startswith(("EVT LEFT", "EVT RIGHT")) and "reward=1" in line:
                                self.pellets[r] += 1
                            elif line.startswith("EVT BLOCK_SWITCH"):
                                self.reversals[r] += 1
                        self.log("evt", line, r)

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
                        for r in list(active):
                            if reached(r):
                                self.log("info", "Stop condition reached", r)
                                self._send_stop([r])
                                active.discard(r)
                        if not active:
                            reason = "rules (all devices reached stop)"
                            break
                time.sleep(0.05)
        except StopIteration:
            pass
        except Exception as exc:  # noqa: BLE001 - never leave the session stuck "running"
            reason = f"monitor error: {exc}"
            self.log("warn", reason)

        if self.stop_requested.is_set() and not reason.startswith(("link", "rules", "monitor")):
            reason = self.stop_reason or "operator"
        with self.cmd_lock:
            self.state = "stopping"
            self.stop_reason = reason
            self.log("info", f"Stopping: {reason}")
            self._send_stop(sorted(active))
            self.log("info", "Session ended. SD card CSV on each FED remains the scientific record.")
            self.state = "idle"

    # ---- snapshot for the UI -----------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        cands = self.candidates()
        with self.state_lock:
            pellets = dict(self.pellets)
            reversals = dict(self.reversals)
            last_id = self._next_id - 1
        devices = {}
        for r in ROLES:
            port = self.bindings[r]
            present = bool(port) and port in cands
            devices[r] = {
                "port": port,
                "present": present,
                "identified": self.confirmed[r],
                "pending_port": self.pending[r],
                "pellets": pellets[r],
                "reversals": reversals[r],
            }
        return {
            "state": self.state,
            "stop_reason": self.stop_reason,
            "started_at": self.started_at,
            "last_event_id": last_id,
            "candidates": [{"path": p, "stable": is_by_id(p)} for p in cands],
            "devices": devices,
            "rules": {
                "path": str(self.rules_path),
                "ok": self.rules is not None and not self.rules_problems,
                "problems": self.rules_problems,
                "summary": summarize(self.rules) if self.rules else None,
                "form": rules_to_form(self.rules) if self.rules else None,
                "loaded": self.rules is not None,
            },
        }
