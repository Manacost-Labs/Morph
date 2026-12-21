"""Small HTTP service. Uncertain decks go to a queue file that `discover` reads later.

GET  /detect?code=...        one deck
POST /detect {"codes": []}   up to 100 decks
GET  /health                 version of the knowledge and counters
"""
from __future__ import annotations

import json
import signal
import sys
import threading
import time
from collections import Counter, OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .deckcode import DeckCodeError
from .engine import Detector
from .review import ReviewQueue
from .store import Store

MAX_BODY = 64 * 1024
MAX_CODES = 100
MAX_CODE_LENGTH = 1000
CACHE = 5000
RELOAD_EVERY = 5.0


class Service:
    """Holds the current detector and swaps in a new one when the data files change."""

    def __init__(self, store: Store | None = None, queue: Path | None = None):
        self.store = store or Store()
        self.lock = threading.Lock()
        self.counts: Counter[str] = Counter()
        self._load()
        self.queue = ReviewQueue(queue, self._view) if queue else None

    def _view(self, code: str):
        try:
            return self.detector.view_code(code)
        except DeckCodeError:
            return None

    def _stamp(self):
        return tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in self.store.files())

    def _load(self) -> None:
        stamp = self._stamp()
        detector, number = Detector(self.store), self.store.version()
        self.stamp, self.detector, self.version = stamp, detector, number
        self.cache: OrderedDict[str, dict] = OrderedDict()
        self.checked = time.monotonic()

    def _refresh(self) -> None:
        if time.monotonic() - self.checked < RELOAD_EVERY:
            return
        self.checked = time.monotonic()
        stamp = self._stamp()
        if stamp == self.stamp:
            return
        try:
            self._load()
        except Exception as error:  # keep answering with the last good knowledge
            self.stamp = stamp
            self.counts["failed_reloads"] += 1
            print(f"reload failed, keeping version {self.version}: {error}", file=sys.stderr)

    def detect(self, code: str) -> dict:
        with self.lock:
            self._refresh()
            answer = self.cache.get(code)
            if answer is None:
                try:
                    view = self.detector.view_code(code)
                    answer = self.detector.detect_view(view).to_dict()
                except DeckCodeError as error:
                    self.counts["bad_codes"] += 1
                    return {"error": str(error)}
                self.cache[code] = answer
                if len(self.cache) > CACHE:
                    self.cache.popitem(last=False)
                if self.queue and answer["needs_review"]:
                    self.queue.add(code, view, answer["archetype"])
            self.counts["decks"] += 1
            self.counts[f"confidence_{answer['confidence']}"] += 1
            return answer

    def health(self) -> dict:
        with self.lock:
            self._refresh()
            return {"ok": True, "version": self.version, "queue": len(self.queue.seen) if self.queue else 0,
                    "counts": dict(self.counts + (self.queue.counts if self.queue else Counter()))}


def handler(service: Service):
    class Handler(BaseHTTPRequestHandler):
        timeout = 15

        def _send(self, status: int, value) -> None:
            body = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/health":
                return self._send(200, service.health())
            if url.path != "/detect":
                return self._send(404, {"error": "not found"})
            code = parse_qs(url.query).get("code", [""])[0].replace(" ", "+")
            if not code or len(code) > MAX_CODE_LENGTH:
                return self._send(400, {"error": "pass a deck code in ?code="})
            answer = service.detect(code)
            self._send(400 if "error" in answer else 200, answer)

        def do_POST(self):
            if urlsplit(self.path).path != "/detect":
                return self._send(404, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                length = 0
            if not 0 < length <= MAX_BODY:
                self.close_connection = True
                return self._send(413 if length > MAX_BODY else 400, {"error": f"body must be 1..{MAX_BODY} bytes"})
            try:
                codes = json.loads(self.rfile.read(length))["codes"]
            except (ValueError, KeyError, TypeError):
                return self._send(400, {"error": 'send {"codes": ["..."]}'})
            if (not isinstance(codes, list) or not 0 < len(codes) <= MAX_CODES
                    or not all(isinstance(c, str) and len(c) <= MAX_CODE_LENGTH for c in codes)):
                return self._send(400, {"error": f"codes must be a list of 1..{MAX_CODES} strings"})
            self._send(200, {"version": service.version, "results": [service.detect(c) for c in codes]})

        def log_message(self, *args):
            pass

    return Handler


def serve(host: str, port: int, queue: Path | None) -> None:
    service = Service(queue=queue)
    server = ThreadingHTTPServer((host, port), handler(service))
    print(f"knowledge {service.version}, listening on http://{host}:{server.server_port}", flush=True)
    # As the main process of a container we get SIGTERM on stop and must react to it ourselves.
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
