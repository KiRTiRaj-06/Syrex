"""Authenticated loopback bridge for the SYREX browser extension.

Only the desktop application can enqueue actions. Browser pages cannot submit
commands. Browser metadata and pending actions are held in memory only.
"""
from __future__ import annotations

import hmac
import json
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core import ROOT, Reply, SyrexError, Cancelled

PORT = 11436
OPERATIONS = {"open_chatgpt", "new_chat", "write_prompt", "send_prompt",
              "find_page", "search_site", "write_search", "page_info"}


def pairing_token():
    path = ROOT / ".browser_token"
    try:
        token = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        token = secrets.token_hex(32)
        try:
            with path.open("x", encoding="ascii") as output:
                output.write(token)
        except FileExistsError:
            token = path.read_text(encoding="ascii").strip()
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        raise SyrexError("The browser pairing file is invalid. Rebuild the extension setup.")
    return token


class BrowserBridge:
    def __init__(self, port=PORT, token=None):
        self.port = port
        self.token = token or pairing_token()
        self.server = None
        self.lock = threading.RLock()
        self.clients = {}
        self.pending = {}

    def start(self):
        if self.server is not None:
            return
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(5)

            def log_message(self, *_):
                pass

            def origin_ok(self):
                origin = self.headers.get("Origin", "")
                if not origin:
                    return True
                parsed = urllib.parse.urlsplit(origin)
                return (parsed.scheme in ("chrome-extension", "moz-extension")
                        and bool(parsed.hostname) and not parsed.path and not parsed.query
                        and not parsed.fragment and not parsed.username and not parsed.password)

            def send_json(self, status, payload):
                data = json.dumps(payload).encode()
                self.send_response(status)
                if self.origin_ok() and self.headers.get("Origin"):
                    self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
                    self.send_header("Vary", "Origin")
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def allowed(self, auth=True):
                if self.headers.get("Host") != f"127.0.0.1:{bridge.port}" or not self.origin_ok():
                    self.send_json(403, {"error": "Forbidden origin or host"})
                    return False
                expected = "Bearer " + bridge.token
                if auth and not hmac.compare_digest(self.headers.get("Authorization", ""), expected):
                    self.send_json(401, {"error": "Pairing required"})
                    return False
                return True

            def do_OPTIONS(self):
                if not self.allowed(auth=False):
                    return
                self.send_response(204)
                if self.headers.get("Origin"):
                    self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                if self.allowed():
                    self.send_json(200 if self.path == "/health" else 404,
                                   {"name": "SYREX", "protocol": 1} if self.path == "/health" else {})

            def do_POST(self):
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 50000:
                        raise ValueError("Invalid request size")
                    raw = self.rfile.read(length)
                    # Drain the bounded request before rejecting it, avoiding a
                    # Windows TCP reset that can hide the intended 401/403 response.
                    if not self.allowed():
                        return
                    body = json.loads(raw)
                    if not isinstance(body, dict):
                        raise ValueError("Invalid JSON object")
                    self.send_json(200, bridge.handle(self.path, body))
                except (ValueError, TypeError, KeyError, TimeoutError) as exc:
                    self.send_json(400, {"error": str(exc)})

        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        except OSError as exc:
            raise SyrexError("Browser control could not start. Close any earlier SYREX window and restart.") from exc
        self.port = self.server.server_port
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def handle(self, path, body):
        now = time.monotonic()
        client_id = body.get("client_id")
        if not isinstance(client_id, str) or not 1 <= len(client_id) <= 100:
            raise ValueError("Invalid client identifier")
        with self.lock:
            if path == "/poll":
                tab = body.get("tab") or {}
                if not isinstance(tab, dict):
                    raise ValueError("Invalid tab")
                focus = body.get("focused_at", 0)
                if not isinstance(focus, (float, int)) or not 0 <= focus <= time.time()*1000 + 60000:
                    raise ValueError("Invalid focus timestamp")
                self.clients[client_id] = {
                    "seen": now, "focused_at": focus,
                    "label": str(body.get("label", "Browser"))[:80],
                    "tab": {"id": tab.get("id"), "url": str(tab.get("url", ""))[:4096],
                            "title": str(tab.get("title", ""))[:200]},
                }
                for task in self.pending.values():
                    if task["client_id"] == client_id and not task["delivered"] and task["expires"] > now:
                        task["delivered"] = True
                        return {"task": {k: task[k] for k in ("id", "operation", "value", "target")}}
                return {"task": None}
            if path in ("/result", "/authorize"):
                task = self.pending.get(body.get("id"))
                valid = bool(task and task["client_id"] == client_id and task["expires"] > now
                             and not task["cancel"].is_set() and not task["event"].is_set())
                if path == "/authorize":
                    return {"allowed": valid}
                if not valid:
                    return {"accepted": False}
                result = body.get("result")
                if not isinstance(result, dict) or not isinstance(result.get("text"), str):
                    raise ValueError("Invalid result")
                task["result"] = {"ok": result.get("ok") is True, "text": result["text"][:12000]}
                tab = body.get("tab")
                if isinstance(tab, dict) and client_id in self.clients:
                    self.clients[client_id]["tab"] = {"id": tab.get("id"), "url": str(tab.get("url", ""))[:4096],
                                                       "title": str(tab.get("title", ""))[:200]}
                    self.clients[client_id]["seen"] = now
                task["event"].set()
                return {"accepted": True}
            raise ValueError("Unsupported endpoint")

    def current_client(self):
        active = [(key, item) for key, item in self.clients.items()
                  if time.monotonic() - item["seen"] < 8]
        if not active:
            raise SyrexError("Enable the SYREX Browser Link extension first. Click Browser setup for instructions.")
        active.sort(key=lambda pair: pair[1]["focused_at"], reverse=True)
        if len(active) > 1 and active[0][1]["focused_at"] == active[1][1]["focused_at"]:
            raise SyrexError("Select the browser you want by clicking its SYREX extension icon and Use this tab.")
        return active[0]

    def status(self):
        with self.lock:
            try:
                _, item = self.current_client()
                return "Browser linked · " + item["label"]
            except SyrexError:
                return "Browser link · Setup needed"

    def perform(self, operation, value, cancel, timeout=20):
        if operation not in OPERATIONS:
            raise SyrexError("Unsupported browser action.")
        if cancel.is_set():
            raise Cancelled("Stopped before the browser action.")
        if self.server is None:
            raise SyrexError("Browser control is not running. Restart SYREX and check Browser setup.")
        with self.lock:
            client_id, client = self.current_client()
            task = {"id": secrets.token_hex(16), "operation": operation, "value": value,
                    "target": dict(client["tab"]), "client_id": client_id,
                    "expires": time.monotonic()+timeout, "event": threading.Event(),
                    "cancel": cancel, "delivered": False, "result": None}
            self.pending[task["id"]] = task
        try:
            while not task["event"].wait(0.05):
                if cancel.is_set():
                    raise Cancelled("Browser action stopped. An action already applied to the page cannot be undone.")
                if time.monotonic() >= task["expires"]:
                    raise SyrexError("The browser did not confirm the action. Check the page before retrying.")
            result = task["result"]
            if not result["ok"]:
                raise SyrexError(result["text"])
            return Reply(result["text"])
        finally:
            with self.lock:
                self.pending.pop(task["id"], None)

    def close(self):
        with self.lock:
            for task in self.pending.values():
                task["cancel"].set()
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
