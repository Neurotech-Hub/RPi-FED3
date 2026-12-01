#!/usr/bin/env python3
"""
Basic USB-serial tester for RPi-Bandit FED3 sketches.

Examples:
  python3 fed_tester.py list
  python3 fed_tester.py test --port /dev/ttyACM0 --role A
  python3 fed_tester.py test --port-a /dev/ttyACM0 --port-b /dev/ttyACM1
  python3 fed_tester.py feed --port /dev/ttyACM0
  python3 fed_tester.py feed --port-a /dev/ttyACM0 --port-b /dev/ttyACM1
  python3 fed_tester.py repl --port /dev/ttyACM0 --role A

Commands:
  list  — show serial ports
  test  — automated HELLO / SET / GET smoke test
  feed  — trigger pellet dispense (motor / USB stress)
  repl  — interactive shell (Read–Eval–Print Loop): type protocol lines
          (PING, STATUS, FEED, SET …) and see replies; quit with quit/exit/q
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Iterable, List, Optional

from fed_serial import (
    DEFAULT_TIMEOUT_S,
    FEED_DONE_TIMEOUT_S,
    FedLink,
    discover_ports,
    expect_ack,
    open_fed,
    read_until,
    send,
    set_time_cmd,
    serial,
    list_ports,
)


def cmd_list(_: argparse.Namespace) -> int:
    ports = list(list_ports.comports())
    if not ports:
        print("No serial ports found.")
        return 1
    print(f"{'DEVICE':<40} {'DESC':<32} VID:PID")
    print("-" * 90)
    for p in ports:
        vidpid = ""
        if p.vid is not None and p.pid is not None:
            vidpid = f"{p.vid:04x}:{p.pid:04x}"
        print(f"{p.device:<40} {(p.description or '')[:32]:<32} {vidpid}")
    print()
    likely = discover_ports()
    if likely:
        print("Likely FED/Feather candidates:")
        for d in likely:
            print(f"  {d}")
    return 0


def smoke_one(link: FedLink, mirrored: bool = False) -> None:
    """HELLO, PING, SET_TIME, SET params, STATUS, GET — do not START session."""
    tag = link.role
    print(f"\n=== FED {tag} @ {link.port} ===")

    hello = expect_ack(link, "ACK HELLO", f"HELLO {tag}")
    print(f"  {hello}")

    pong = expect_ack(link, "PONG", "PING")
    print(f"  {pong}")

    cmd = set_time_cmd()
    ack_time = expect_ack(link, "ACK SET_TIME", cmd)
    print(f"  {ack_time}  (Pi local)")

    # Independent defaults; optional mirror for role B
    if mirrored and tag.upper() == "B":
        left, right = 20, 80
    else:
        left, right = 80, 20

    for key, val in (
        ("prob_left", left),
        ("prob_right", right),
        ("pelletsToSwitch", 30),
        ("timeoutIncorrect", 10),
        ("allowBlockRepeat", 0),
    ):
        ack = expect_ack(link, "ACK SET", f"SET {key} {val}")
        print(f"  {ack}")

    send(link.ser, "STATUS")
    status = read_until(link.ser, "STATUS", timeout_s=DEFAULT_TIMEOUT_S)
    if status is None:
        raise TimeoutError(f"[{tag}] no STATUS reply")
    print(f"  {status}")

    got = expect_ack(link, "GET prob_left", "GET prob_left")
    print(f"  {got}")
    expected = str(left)
    if not got.endswith(expected):
        raise RuntimeError(f"[{tag}] expected prob_left={expected}, got {got!r}")

    print(f"  OK — variable readback matches ({expected})")


def cmd_test(args: argparse.Namespace) -> int:
    unique = resolve_ports(args)
    if not unique:
        print(
            "No ports specified. Use --port / --port-a / --port-b, or --auto.\n"
            "Run `fed_tester.py list` to see devices.",
            file=sys.stderr,
        )
        return 2

    links: List[FedLink] = []
    try:
        for role, port in unique:
            print(f"Opening {port} as role {role} …")
            links.append(open_fed(port, role))

        for link in links:
            smoke_one(link, mirrored=args.mirror)

        print("\nAll smoke tests passed.")
        if args.start:
            print("\nSending START (Ctrl+C to stop listening) …")
            for link in links:
                ack = expect_ack(link, "ACK START", "START")
                print(f"  [{link.role}] {ack}")
            try:
                while True:
                    for link in links:
                        raw = link.ser.readline()
                        if raw:
                            line = raw.decode("utf-8", errors="replace").strip()
                            if line:
                                print(f"  [{link.role}] {line}")
                    time.sleep(0.01)
            except KeyboardInterrupt:
                print("\nStopping …")
                for link in links:
                    try:
                        ack = expect_ack(link, "ACK STOP", "STOP")
                        print(f"  [{link.role}] {ack}")
                    except Exception as exc:  # noqa: BLE001
                        print(f"  [{link.role}] STOP failed: {exc}", file=sys.stderr)
        return 0
    except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    finally:
        for link in links:
            link.close()


def resolve_ports(args: argparse.Namespace) -> List[tuple]:
    """Build [(role, port), ...] from common CLI flags."""
    ports: List[tuple] = []
    if getattr(args, "port", None):
        ports.append((getattr(args, "role", None) or "A", args.port))
    if getattr(args, "port_a", None):
        ports.append(("A", args.port_a))
    if getattr(args, "port_b", None):
        ports.append(("B", args.port_b))

    if not ports:
        candidates = discover_ports()
        if getattr(args, "auto", False) and candidates:
            if len(candidates) >= 2:
                ports = [("A", candidates[0]), ("B", candidates[1])]
                print(f"Auto-selected:\n  A -> {candidates[0]}\n  B -> {candidates[1]}")
            else:
                ports = [("A", candidates[0])]
                print(f"Auto-selected:\n  A -> {candidates[0]}")
        else:
            return []

    seen = set()
    unique: List[tuple] = []
    for role, port in ports:
        if port in seen:
            continue
        seen.add(port)
        unique.append((role, port))
    return unique


def cmd_feed(args: argparse.Namespace) -> int:
    """Trigger FEED on one or two FEDs to stress USB / hub current."""
    ports = resolve_ports(args)
    if not ports:
        print(
            "No ports specified. Use --port / --port-a / --port-b, or --auto.\n"
            "Run `fed_tester.py list` to see devices.",
            file=sys.stderr,
        )
        return 2

    links: List[FedLink] = []
    try:
        for role, port in ports:
            print(f"Opening {port} as role {role} …")
            links.append(open_fed(port, role))

        for link in links:
            print(f"\n=== FEED {link.role} @ {link.port} ===")
            hello = expect_ack(link, "ACK HELLO", f"HELLO {link.role}")
            print(f"  {hello}")
            print("  Sending FEED (ACK first, then motor; remove pellet or wait) …")
            ack = expect_ack(link, "ACK FEED", "FEED", timeout_s=DEFAULT_TIMEOUT_S)
            print(f"  {ack}  — motor should be running; watch hub for overcurrent")
            done = read_until(link.ser, "EVT FEED", timeout_s=FEED_DONE_TIMEOUT_S)
            if done is None:
                raise TimeoutError(
                    f"[{link.role}] no EVT FEED within {FEED_DONE_TIMEOUT_S:.0f}s "
                    "(USB drop, jam, or pellet still in well)"
                )
            print(f"  {done}  — dispense cycle finished, link still up")

        print("\nFEED test(s) completed without serial drop.")
        return 0
    except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        print(
            "If the hub LED tripped or the port vanished, motor current likely exceeded USB budget.",
            file=sys.stderr,
        )
        return 1
    finally:
        for link in links:
            link.close()


def cmd_repl(args: argparse.Namespace) -> int:
    """
    REPL = Read–Eval–Print Loop: interactive serial prompt for one FED.

    After HELLO, each line you type is sent as a protocol command; replies are
    printed until you type quit / exit / q (or Ctrl+C / Ctrl+D).
    """
    port = args.port or (discover_ports()[0] if discover_ports() else None)
    if not port:
        print("No port available.", file=sys.stderr)
        return 2
    role = args.role or "A"
    link = open_fed(port, role)
    print(
        f"Connected {port} as {role}. "
        "REPL: type protocol lines (PING, STATUS, FEED, …), or quit."
    )
    try:
        expect_ack(link, "ACK HELLO", f"HELLO {role}")
        while True:
            try:
                line = input(f"{role}> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                continue
            if line.lower() in {"quit", "exit", "q"}:
                break
            send(link.ser, line)
            # Drain a few lines of response
            end = time.monotonic() + args.timeout
            while time.monotonic() < end:
                raw = link.ser.readline()
                if not raw:
                    if link.ser.in_waiting == 0:
                        break
                    continue
                print(raw.decode("utf-8", errors="replace").rstrip())
                end = time.monotonic() + 0.3  # brief settle for multi-line
        return 0
    except (OSError, serial.SerialException, TimeoutError, RuntimeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    finally:
        link.close()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="RPi-Bandit FED3 serial tester")
    sub = p.add_subparsers(dest="command", required=True)

    list_p = sub.add_parser("list", help="List serial ports")
    list_p.set_defaults(func=cmd_list)

    test_p = sub.add_parser("test", help="Smoke-test one or two FEDs")
    test_p.add_argument("--port", help="Single port")
    test_p.add_argument("--role", default="A", help="Role when using --port (default A)")
    test_p.add_argument("--port-a", help="Port for FED A")
    test_p.add_argument("--port-b", help="Port for FED B")
    test_p.add_argument(
        "--auto",
        action="store_true",
        help="Pick likely Feather/ACM ports automatically",
    )
    test_p.add_argument(
        "--mirror",
        action="store_true",
        help="Set B to mirrored probs (20/80) instead of 80/20",
    )
    test_p.add_argument(
        "--start",
        action="store_true",
        help="After smoke test, START and print EVT lines until Ctrl+C",
    )
    test_p.set_defaults(func=cmd_test)

    feed_p = sub.add_parser(
        "feed",
        help="Trigger pellet dispense (motor current / USB hub stress test)",
    )
    feed_p.add_argument("--port", help="Single port")
    feed_p.add_argument("--role", default="A", help="Role when using --port (default A)")
    feed_p.add_argument("--port-a", help="Port for FED A")
    feed_p.add_argument("--port-b", help="Port for FED B")
    feed_p.add_argument(
        "--auto",
        action="store_true",
        help="Pick likely CDC ports automatically",
    )
    feed_p.set_defaults(func=cmd_feed)

    repl_p = sub.add_parser(
        "repl",
        help="Interactive serial shell (REPL: type protocol lines to one FED)",
    )
    repl_p.add_argument("--port", help="Serial port")
    repl_p.add_argument("--role", default="A")
    repl_p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    repl_p.set_defaults(func=cmd_repl)

    return p


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
