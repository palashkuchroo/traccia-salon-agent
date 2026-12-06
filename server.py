"""
A small local web chat for the salon agent.

    .venv/bin/python server.py        then open http://localhost:8810

Uses only Python's built-in http.server. Every chat message still goes
through run_agent(), so it is traced to traces.jsonl like the CLI runs.
"""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import agent
from traccia import force_flush

PORT = int(os.getenv("PORT", "8810"))
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")


def bookings_list():
    rows = [{"date": d, "time": t, "name": n} for (d, t), n in agent.bookings.items()]
    return sorted(rows, key=lambda r: (r["date"], r["time"]))


class Handler(BaseHTTPRequestHandler):
    def send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            with open(PAGE, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/bookings":
            self.send_json({"bookings": bookings_list(), "services": agent.SERVICES})
        else:
            self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        if self.path != "/api/chat":
            return self.send_json({"error": "not found"}, 404)
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            message = str(data.get("message", "")).strip()[:1000]
            history = [
                {"role": m["role"], "content": str(m["content"])[:2000]}
                for m in data.get("history", [])[-12:]
                if m.get("role") in ("user", "assistant")
            ]
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.send_json({"error": "bad request"}, 400)
        if not message:
            return self.send_json({"error": "empty message"}, 400)

        try:
            reply = agent.run_agent(message, history)
        except Exception as e:  # show the error in the chat instead of crashing the server
            return self.send_json({"error": f"{type(e).__name__}: {e}"}, 502)
        finally:
            force_flush()
        self.send_json({"reply": reply, "bookings": bookings_list()})

    def log_message(self, fmt, *args):
        print("  ", self.command, self.path, args[1] if len(args) > 1 else "")


if __name__ == "__main__":
    print(f"Glow Salon agent running at http://localhost:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
