"""A tiny service for the local container deployment scenario (docs/release/SCENARIOS.md). GET /health answers 200 with the version; built with BAD=1 it answers 500, which is how
the scenario shows a bad release being caught and rolled back. It needs nothing but the standard library and writes no files."""
import http.server
import os

VERSION = os.environ.get("VERSION", "dev")
BAD = os.environ.get("BAD") == "1"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        sick = BAD and self.path == "/health"
        body = f"{'unhealthy' if sick else 'ok'} {VERSION}\n".encode()
        self.send_response(500 if sick else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
