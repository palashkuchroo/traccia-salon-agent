"""
A small local web chat for the salon agent.

    .venv/bin/python server.py        then open http://localhost:8810

Uses only Python's built-in http.server. The same chat logic runs on Vercel
through api/index.py.
"""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import chat_api

PORT = int(os.getenv("PORT", "8810"))
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, kind="application/json"):
        if kind == "application/json":
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            with open(PAGE, "rb") as f:
                self.send(200, f.read(), "text/html; charset=utf-8")
        elif self.path == "/api":
            self.send(200, chat_api.info())
        else:
            self.send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api":
            return self.send(404, {"error": "not found"})
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self.send(400, {"error": "bad json"})
        self.send(*chat_api.chat(data))

    def log_message(self, fmt, *args):
        print("  ", self.command, self.path, args[1] if len(args) > 1 else "")


if __name__ == "__main__":
    print(f"Glow Salon agent running at http://localhost:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
