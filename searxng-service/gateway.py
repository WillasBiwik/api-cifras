"""Authenticated, bounded search-only gateway for the unmodified official SearXNG."""
import collections
import hmac
import json
import os
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = "http://127.0.0.1:8080"
TOKEN = os.environ.get("REPERTORIO_SEARCH_TOKEN", "")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
LOCK = threading.Lock()
CALLS = collections.deque()
SLOTS = threading.BoundedSemaphore(2)
MAX_BYTES = 512 * 1024

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        # Avoid recording search terms or credentials.
        pass

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        if self.path == "/health":
            try:
                with OPENER.open(UPSTREAM + "/healthz", timeout=2) as response:
                    if response.status != 200:
                        raise ValueError("upstream")
                return self.send_json(200, {"status": "healthy"})
            except (OSError, ValueError):
                return self.send_json(503, {"status": "starting"})
        if not hmac.compare_digest(
            self.headers.get("Authorization", "").encode(),
            ("Bearer " + TOKEN).encode(),
        ):
            return self.send_json(401, {"error": "unauthorized"})
        parts = urllib.parse.urlsplit(self.path)
        if parts.path != "/search" or len(parts.query) > 1000:
            return self.send_json(404, {"error": "not_found"})
        args = urllib.parse.parse_qs(parts.query)
        raw = args.get("q", [""])[0]
        if not raw or len(raw) > 300:
            return self.send_json(400, {"error": "invalid_query"})
        query = " ".join("".join(c if c.isalnum() else " " for c in raw).split())
        if not query:
            return self.send_json(400, {"error": "invalid_query"})
        with LOCK:
            now = time.monotonic()
            while CALLS and now - CALLS[0] >= 60:
                CALLS.popleft()
            if len(CALLS) >= 12:
                return self.send_json(429, {"error": "rate_limit"})
            CALLS.append(now)
        if not SLOTS.acquire(blocking=False):
            return self.send_json(429, {"error": "busy"})
        try:
            url = UPSTREAM + "/search?" + urllib.parse.urlencode({
                "q": query, "format": "json", "language": "pt-BR", "categories": "general",
                "safesearch": "1"
            })
            with OPENER.open(url, timeout=13) as response:
                data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("large response")
            result = json.loads(data)
            if not isinstance(result.get("results"), list):
                raise ValueError("invalid response")
            # Return metadata only: no page text, snippets, cached lyrics or tab content.
            output = []
            for item in result["results"][:30]:
                if not isinstance(item, dict):
                    continue
                link = item.get("url")
                title = item.get("title")
                if isinstance(link, str) and isinstance(title, str):
                    output.append({"link": link[:1500], "title": title[:250]})
            return self.send_json(200, {"provider": "searxng", "results": output})
        except (OSError, ValueError, TypeError, AttributeError):
            return self.send_json(502, {"error": "upstream_unavailable"})
        finally:
            SLOTS.release()

def main():
    if len(TOKEN) < 32 or len(os.environ.get("SEARXNG_SECRET", "")) < 32:
        raise SystemExit("Required server secrets are missing")
    child = subprocess.Popen(["/usr/local/searxng/entrypoint.sh"], cwd="/usr/local/searxng")
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), Handler)
    server.timeout = 0.5
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while not stopping and child.poll() is None:
            server.handle_request()
    finally:
        server.server_close()
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    if not stopping:
        raise SystemExit(child.returncode or 1)

if __name__ == "__main__":
    main()
