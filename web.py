"""Local web page for song_checker: pick stations from a dropdown and check.

Run:  python3 song_checker.py serve      (then open http://localhost:8000)

The page can't read radio-biz.uk directly from the browser (the site doesn't
allow other sites to read its data), so this small server does the fetching.
It only listens on your own computer (127.0.0.1).
"""

from __future__ import annotations

import json
import os
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import song_checker as sc

HERE = os.path.dirname(os.path.abspath(__file__))
_cache: dict = {"stations": None, "at": 0.0}
_lock = threading.Lock()


def stations() -> dict[str, str]:
    with _lock:
        if not _cache["stations"] or time.time() - _cache["at"] > 6 * 3600:
            _cache["stations"] = sc.load_stations()
            _cache["at"] = time.time()
        return _cache["stations"]


def check(body: dict) -> dict:
    title = (body.get("title") or "").strip()
    artist = (body.get("artist") or "").strip() or None
    if not title:
        raise ValueError("Enter a song title.")
    matcher = sc.Matcher(title, artist)
    all_st = stations()
    chosen = [s for s in body.get("stations") or [] if s in all_st] or list(all_st)
    picked = {s: all_st[s] for s in chosen}
    started = time.time()

    playing = sc.now_playing(chosen)
    now_rows = [{"station": picked[s], "slug": s, "text": t, "seen": ts, "link": sc.station_url(s),
                 "match": matcher(t)} for s, (t, ts) in playing.items()]
    now_rows.sort(key=lambda r: (not r["match"], r["station"].lower()))

    days = int(body.get("days") or 0)
    plays = []
    if days > 0:
        if len(chosen) > 60:
            raise ValueError(f"Pick 60 stations or fewer to search history ({len(chosen)} picked). "
                             "Searching every station takes several minutes; use the command line for that.")
        plays = sc.search_history(matcher, picked, chosen, days, workers=8)

    return {
        "checked": len(chosen),
        "reporting": len(playing),
        "on_air": [r for r in now_rows if r["match"]],
        # Only send everything that's playing when the list is short enough to be useful.
        "now_playing": now_rows if len(chosen) <= 60 else [],
        "plays": plays,
        "seconds": round(time.time() - started, 1),
    }


class Handler(BaseHTTPRequestHandler):
    cfg: dict = {}

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif self.path == "/api/stations":
            try:
                st = stations()
                self._json(200, {
                    "stations": [{"slug": s, "name": n} for s, n in sorted(st.items(), key=lambda x: x[1].lower())],
                    "defaults": {k: self.cfg.get(k) for k in ("title", "artist", "stations")},
                })
            except Exception as e:
                self._json(502, {"error": f"Couldn't load stations from radio-biz.uk: {e}"})
        else:
            self._send(404, b"Not found", "text/plain")

    def do_POST(self):
        if self.path != "/api/check":
            return self._send(404, b"Not found", "text/plain")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            self._json(200, check(json.loads(self.rfile.read(n) or b"{}")))
        except ValueError as e:
            self._json(400, {"error": str(e)})
        except Exception as e:
            self._json(502, {"error": f"Problem talking to radio-biz.uk: {e}"})

    def log_message(self, *a):  # keep the terminal quiet
        pass


def serve(args, cfg: dict) -> int:
    Handler.cfg = cfg
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://localhost:{args.port}"
    print(f"Song checker is running at {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0
