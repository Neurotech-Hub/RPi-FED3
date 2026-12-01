"""
Shared USB-serial helpers for RPi-Bandit FED3 sketches.

Used by fed_tester.py and the web UI (manager.py).
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from typing import List, Optional

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    print("Missing dependency: pyserial. Install with:", file=sys.stderr)
    print("  pip3 install -r requirements.txt", file=sys.stderr)
    sys.exit(1)

BAUD = 9600
DEFAULT_TIMEOUT_S = 2.0
FEED_DONE_TIMEOUT_S = 90.0  # Feed() may wait up to ~60s for pellet removal
SETTLE_S = 1.5  # Native USB CDC often resets on open


def set_time_cmd(when: Optional[time.struct_time] = None) -> str:
    """Build SET_TIME from the Pi's local wall clock (FED RTC stores lab-local time)."""
    lt = when if when is not None else time.localtime()
    return (
        f"SET_TIME {lt.tm_year} {lt.tm_mon} {lt.tm_mday} "
        f"{lt.tm_hour} {lt.tm_min} {lt.tm_sec}"
    )


@dataclass
class FedLink:
    role: str
    port: str
    ser: serial.Serial

    def close(self) -> None:
        if self.ser.is_open:
            self.ser.close()


def discover_ports() -> List[str]:
    """Return likely FED / Feather CDC ports (empty if none look right)."""
    ports = list(list_ports.comports())
    ranked: List[tuple] = []
    for p in ports:
        dev = p.device.lower()
        desc = f"{p.device} {p.description} {p.manufacturer or ''} {p.product or ''}".lower()
        if "bluetooth" in desc or "debug-console" in desc:
            continue
        score = 0
        if "adafruit" in desc or "feather" in desc or "fed" in desc:
            score += 10
        if "ttyacm" in dev or "usbmodem" in dev or "ttyusb" in dev:
            score += 5
        if score > 0:
            ranked.append((score, p.device))
    ranked.sort(key=lambda t: (-t[0], t[1]))
    return [d for _, d in ranked]


def by_id_path(device: str) -> str:
    """
    Prefer a stable /dev/serial/by-id/... path that resolves to `device`.
    Returns `device` unchanged if none exists (e.g. macOS or no by-id entry).
    """
    import os

    by_id_dir = "/dev/serial/by-id"
    if not os.path.isdir(by_id_dir):
        return device
    real = os.path.realpath(device)
    for name in sorted(os.listdir(by_id_dir)):
        path = os.path.join(by_id_dir, name)
        if os.path.realpath(path) == real:
            return path
    return device


def is_by_id(path: str) -> bool:
    return path.startswith("/dev/serial/by-id/")


def read_until(
    ser: serial.Serial,
    prefix: str,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> Optional[str]:
    """Read lines until one starts with prefix (or equals it as first token)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        if line.startswith(prefix) or line.split(" ", 1)[0] == prefix:
            return line
        # Ignore async EVT noise while waiting for ACK
        if line.startswith("EVT "):
            continue
    return None


def send(ser: serial.Serial, line: str) -> None:
    payload = (line.strip() + "\n").encode("utf-8")
    ser.write(payload)
    ser.flush()


def open_fed(port: str, role: str, timeout_s: float = DEFAULT_TIMEOUT_S) -> FedLink:
    ser = serial.Serial(
        port=port,
        baudrate=BAUD,
        timeout=0.2,
        write_timeout=2.0,
    )
    # Opening CDC often resets the MCU; wait for boot line / settle.
    time.sleep(SETTLE_S)
    ser.reset_input_buffer()
    ser.reset_output_buffer()
    return FedLink(role=role, port=port, ser=ser)


def expect_ack(link: FedLink, prefix: str, cmd: str, timeout_s: float = DEFAULT_TIMEOUT_S) -> str:
    send(link.ser, cmd)
    line = read_until(link.ser, prefix, timeout_s=timeout_s)
    if line is None:
        raise TimeoutError(f"[{link.role}] timeout waiting for {prefix!r} after {cmd!r}")
    if line.startswith("ERR"):
        raise RuntimeError(f"[{link.role}] {line}")
    return line
