#!/usr/bin/env python3
"""
RPi-FED3 web UI: bind/identify FEDs, edit rules, start/stop and monitor a session.

  python3 app.py                 # http://<pi-address>:8080
  python3 app.py --port 8000 --rules ../rules/active.yaml

No authentication: run on a trusted lab network only.

Author: Matt Gaidica (gaidica@wustl.edu), Neurotech Hub
"""

from __future__ import annotations

import argparse
import atexit
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from git_ops import git_pull, git_status_summary
from manager import Manager, UserError
from rules_loader import DEFAULT_RULES_PATH

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(manager: Manager) -> Flask:
    app = Flask(__name__, static_folder=None)

    def ok(**extra):
        return jsonify({"ok": True, **extra})

    def fail(message, status=400, **extra):
        return jsonify({"ok": False, "error": message, **extra}), status

    def body() -> dict:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    @app.errorhandler(UserError)
    def handle_user_error(exc):
        return fail(str(exc), 409)

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/api/state")
    def state():
        return jsonify(manager.snapshot())

    @app.get("/api/events")
    def events():
        since = request.args.get("since", default=0, type=int)
        return jsonify({"events": manager.events_since(since)})

    # ---- devices ----
    @app.post("/api/bind/identify")
    def bind_identify():
        d = body()
        ack = manager.bind_identify(d.get("role", ""), d.get("port", ""))
        return ok(ack=ack)

    @app.post("/api/bind/confirm")
    def bind_confirm():
        d = body()
        manager.bind_confirm(d.get("role", ""), d.get("port", ""))
        return ok()

    @app.post("/api/bind/cancel")
    def bind_cancel():
        manager.bind_cancel(body().get("role", ""))
        return ok()

    @app.post("/api/unbind")
    def unbind():
        manager.unbind(body().get("role", ""))
        return ok()

    @app.post("/api/identify")
    def identify():
        ack = manager.identify(body().get("role", ""))
        return ok(ack=ack)

    @app.post("/api/ping")
    def ping():
        return ok(result=manager.ping_all())

    # ---- rules ----
    @app.post("/api/rules/reload")
    def rules_reload():
        good = manager.reload_rules()
        return ok(valid=good, problems=manager.rules_problems)

    @app.post("/api/rules")
    def rules_save():
        problems = manager.save_rules_form(request.get_json(silent=True))
        if problems:
            return fail("Rules not saved", 422, problems=problems)
        return ok()

    # ---- session ----
    @app.post("/api/start")
    def start():
        manager.start()
        return ok()

    @app.post("/api/stop")
    def stop():
        manager.request_stop()
        return ok()

    # ---- git ----
    @app.get("/api/git/status")
    def git_status():
        return jsonify(git_status_summary())

    @app.post("/api/git/pull")
    def git_pull_route():
        if manager.state != "idle":
            return fail(f"Cannot git pull while session is {manager.state}", 409)
        try:
            result = git_pull()
        except Exception as exc:  # noqa: BLE001
            return fail(f"git pull failed: {exc}", 500)
        if not result.get("ok"):
            return fail(result.get("output") or "git pull failed", 400, **result)

        # Pick up template/tooling changes that only affect rules reload.
        manager.reload_rules()
        manager.log(
            "info",
            "git pull: "
            + (
                f"updated {result.get('before')} → {result.get('after')}"
                if result.get("changed")
                else "already up to date"
            ),
        )
        if result.get("restart_required"):
            manager.log(
                "warn",
                "Code changed — restart the web app (Desktop icon or Ctrl+C and relaunch) to load it.",
            )
        return jsonify(result)

    return app


def main() -> None:
    ap = argparse.ArgumentParser(description="RPi-FED3 web UI")
    ap.add_argument("--host", default="0.0.0.0", help="bind address (default 0.0.0.0)")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--rules", type=Path, default=DEFAULT_RULES_PATH)
    args = ap.parse_args()

    manager = Manager(args.rules)
    atexit.register(manager.close_all)
    app = create_app(manager)
    print(f"RPi-FED3 web UI on http://{args.host}:{args.port}  (rules: {args.rules})")
    print("No authentication - use on a trusted network only.")
    app.run(host=args.host, port=args.port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
