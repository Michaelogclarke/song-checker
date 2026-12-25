"""Local web page for song_checker: pick stations from a dropdown and check.

Run:  python3 song_checker.py serve      (then open http://localhost:8000)

The page can't read radio-biz.uk directly from the browser (the site doesn't
allow other sites to read its data), so this small server does the fetching.
Locally it only listens on your own computer (127.0.0.1). On Render it uses the
PORT the host gives it; set APP_PASSWORD there to require a password.
"""

from __future__ import annotations

import base64
import hmac
import json
import os
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import charts
import song_checker as sc

HERE = os.path.dirname(os.path.abspath(__file__))
_cache: dict = {"stations": None, "areas": [], "at": 0.0}
_area_cache: dict[tuple[str, str], tuple[float, list[str]]] = {}
_lock = threading.Lock()
# Limit how many checks run at once, so a busy (public) server stays polite to radio-biz.uk.
_busy = threading.BoundedSemaphore(int(os.environ.get("MAX_CONCURRENT_CHECKS", "3")))
# Optional password: set APP_PASSWORD (e.g. on Render) to keep strangers out.
PASSWORD = os.environ.get("APP_PASSWORD", "")


def _refresh():
    if not _cache["stations"] or time.time() - _cache["at"] > 6 * 3600:
        _cache["stations"], _cache["areas"] = sc.load_catalogue()
        _cache["at"] = time.time()


def stations() -> dict[str, str]:
    with _lock:
        _refresh()
        return _cache["stations"]


def areas() -> list[dict]:
    with _lock:
        _refresh()
        return _cache["areas"]


def area(kind: str, slug: str) -> list[str]:
    """Station slugs in a region or town (cached for 6 hours)."""
    hit = _area_cache.get((kind, slug))
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    if not any(a["kind"] == kind and a["slug"] == slug for a in areas()):
        raise ValueError("Unknown region.")
    slugs = sc.area_stations(kind, slug)
    _area_cache[(kind, slug)] = (time.time(), slugs)
    return slugs


# Running and recent searches, so the page can show a live countdown.
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
WORKERS = 8
# Biggest history search allowed (stations × days). 1,500 pages is roughly 3 minutes.
MAX_PAGES = int(os.environ.get("MAX_HISTORY_PAGES", "1500"))
# Starting guess for seconds per history page (per worker); updated from each finished search.
_speed = {"seconds_per_page": 1.1}


def prepare(body: dict) -> dict:
    """Check the request and return what the search needs (raises ValueError if it's not valid)."""
    title = (body.get("title") or "").strip()
    artist = (body.get("artist") or "").strip() or None
    if not title:
        raise ValueError("Enter a song title.")
    all_st = stations()
    chosen = [s for s in body.get("stations") or [] if s in all_st] or list(all_st)
    days = max(0, min(int(body.get("days") or 0), 8))
    if days > 0 and len(chosen) * days > MAX_PAGES:
        raise ValueError(f"That search is too big ({len(chosen)} stations × {days} days). "
                         f"For {days} day(s), pick up to {MAX_PAGES // days} stations, or search fewer days.")
    return {"matcher": sc.Matcher(title, artist), "chosen": chosen,
            "picked": {s: all_st[s] for s in chosen}, "days": days}


def run_check(req: dict, job: dict) -> dict:
    matcher, chosen, picked, days = req["matcher"], req["chosen"], req["picked"], req["days"]
    started = time.time()

    job.update(phase="now")
    playing = sc.now_playing(chosen)
    now_rows = [{"station": picked[s], "slug": s, "text": t, "seen": ts, "link": sc.station_url(s),
                 "match": matcher(t)} for s, (t, ts) in playing.items()]
    now_rows.sort(key=lambda r: (not r["match"], r["station"].lower()))

    plays = []
    if days > 0:
        job.update(phase="history", history_started=time.time())

        def progress(done, total, found):
            job.update(done=done, total=total, found=found)

        plays = sc.search_history(matcher, picked, chosen, days, workers=WORKERS, on_progress=progress)
        if job["total"] >= 20:  # learn how fast this server really is, for better first guesses
            measured = (time.time() - job["history_started"]) / job["total"] * WORKERS
            _speed["seconds_per_page"] = 0.7 * _speed["seconds_per_page"] + 0.3 * measured

    return {
        "checked": len(chosen),
        "reporting": len(playing),
        "on_air": [r for r in now_rows if r["match"]],
        # Only send everything that's playing when the list is short enough to be useful.
        "now_playing": now_rows if len(chosen) <= 100 else [],
        "plays": plays,
        "seconds": round(time.time() - started, 1),
    }


# ---- charts (top 10 / top 100 songs and Christmas songs)
_chart_cache: dict[tuple, tuple[float, list[dict]]] = {}


def prepare_chart(body: dict) -> dict:
    all_st = stations()
    chosen = [s for s in body.get("stations") or [] if s in all_st]
    if not chosen:
        raise ValueError("Choose a station (or some stations) for the chart.")
    days = max(1, min(int(body.get("days") or 7), 8))
    if len(chosen) * days > MAX_PAGES:
        raise ValueError(f"That chart is too big ({len(chosen)} stations × {days} days). "
                         f"For {days} day(s), pick up to {MAX_PAGES // days} stations, or fewer days.")
    limit = max(5, min(int(body.get("limit") or 10), 100))
    return {"run": run_chart, "chosen": chosen, "picked": {s: all_st[s] for s in chosen},
            "days": days, "limit": limit}


def run_chart(req: dict, job: dict) -> dict:
    """Read every play on the chosen stations, then rank songs three ways at once."""
    started = time.time()
    key = (tuple(sorted(req["chosen"])), req["days"])
    hit = _chart_cache.get(key)
    if hit and time.time() - hit[0] < 600:  # history barely changes in 10 minutes
        entries = hit[1]
        job.update(done=job["total"], phase="history")
    else:
        job.update(phase="history", history_started=time.time())

        def progress(done, total, found):
            job.update(done=done, total=total, found=found)

        entries = sc.search_history(lambda text: True, req["picked"], req["chosen"], req["days"],
                                    workers=WORKERS, on_progress=progress)
        for old in [k for k, v in _chart_cache.items() if time.time() - v[0] > 600]:
            del _chart_cache[old]
        _chart_cache[key] = (time.time(), entries)
    return {
        "stations": [req["picked"][s] for s in req["chosen"]],
        "days": req["days"],
        "limit": req["limit"],
        "charts": {mode: charts.build_chart(entries, mode, req["limit"])
                   for mode in ("all", "christmas", "no-christmas")},
        "seconds": round(time.time() - started, 1),
    }


def start_job(req: dict) -> str:
    job_id = secrets.token_urlsafe(9)
    pages = len(req["chosen"]) * req["days"]
    job = {"state": "queued", "phase": "queued", "done": 0, "total": pages, "found": 0,
           "kind": "chart" if req.get("run") is run_chart else "check",
           "created": time.time(), "history_started": None, "result": None, "error": None}
    with _jobs_lock:
        for old in [k for k, j in _jobs.items() if time.time() - j["created"] > 900]:
            del _jobs[old]
        _jobs[job_id] = job

    def worker():
        if not _busy.acquire(timeout=300):
            job.update(state="error", error="The checker is busy right now. Try again in a minute.")
            return
        try:
            job.update(state="running")
            job["result"] = req.get("run", run_check)(req, job)
            job["state"] = "done"
        except Exception as e:
            job.update(state="error", error=f"Problem talking to radio-biz.uk: {e}")
        finally:
            _busy.release()

    threading.Thread(target=worker, daemon=True).start()
    return job_id


def job_status(job: dict) -> dict:
    """What the page needs to draw the progress bar and countdown."""
    out = {k: job[k] for k in ("state", "phase", "done", "total", "found", "error")}
    remaining_pages = max(0, job["total"] - job["done"])
    guess = _speed["seconds_per_page"] / WORKERS
    rate = guess
    if job["history_started"] and job["done"] >= WORKERS:
        measured = (time.time() - job["history_started"]) / job["done"]
        # Early pages are noisy, so trust the measured speed more as the search goes on.
        trust = min(1.0, job["done"] / max(1, 0.3 * job["total"]))
        rate = trust * measured + (1 - trust) * guess
    # +3s for the "right now" scan at the start of a song check, if it hasn't happened yet
    extra = 3 if job["phase"] in ("queued", "now") and job.get("kind") != "chart" else 0
    out["seconds_left"] = round(remaining_pages * rate + extra, 1) if job["state"] != "done" else 0
    if job["state"] == "done":
        out["result"] = job["result"]
    return out


class Handler(BaseHTTPRequestHandler):
    cfg: dict = {}

    def _send(self, code: int, body: bytes, ctype: str):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser closed the page or reloaded mid-request

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _authorised(self) -> bool:
        if not PASSWORD:
            return True
        header = self.headers.get("Authorization", "")
        if header.startswith("Basic "):
            try:
                _, _, given = base64.b64decode(header[6:]).decode().partition(":")
                if hmac.compare_digest(given.encode(), PASSWORD.encode()):
                    return True
            except ValueError:
                pass
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Song checker"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_HEAD(self):
        self._send(200, b"", "text/plain")

    def do_GET(self):
        if self.path == "/healthz":
            return self._send(200, b"ok", "text/plain")
        if not self._authorised():
            return
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif self.path.startswith("/api/job/"):
            job = _jobs.get(self.path.rsplit("/", 1)[-1])
            if not job:
                return self._json(404, {"error": "That search has expired. Please run it again."})
            self._json(200, job_status(job))
        elif self.path.startswith("/api/area/"):
            parts = self.path.split("/")
            try:
                kind, slug = parts[3], parts[4]
                known = stations()
                self._json(200, {"stations": [s for s in area(kind, slug) if s in known]})
            except (IndexError, ValueError) as e:
                self._json(404, {"error": str(e) or "Unknown region."})
            except Exception as e:
                self._json(502, {"error": f"Couldn't load that region from radio-biz.uk: {e}"})
        elif self.path == "/api/stations":
            try:
                st = stations()
                self._json(200, {
                    "stations": [{"slug": s, "name": n} for s, n in sorted(st.items(), key=lambda x: x[1].lower())],
                    "defaults": {k: self.cfg.get(k) for k in ("title", "artist", "stations", "regions")},
                    "areas": areas(),
                    "max_pages": MAX_PAGES,
                    "seconds_per_page": _speed["seconds_per_page"] / WORKERS,
                })
            except Exception as e:
                self._json(502, {"error": f"Couldn't load stations from radio-biz.uk: {e}"})
        else:
            self._send(404, b"Not found", "text/plain")

    def do_POST(self):
        if not self._authorised():
            return
        handlers = {"/api/check": prepare, "/api/chart": prepare_chart}
        if self.path not in handlers:
            return self._send(404, b"Not found", "text/plain")
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 100_000)
            req = handlers[self.path](json.loads(self.rfile.read(n) or b"{}"))
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        except Exception as e:
            return self._json(502, {"error": f"Problem talking to radio-biz.uk: {e}"})
        job_id = start_job(req)
        self._json(202, {"job": job_id, **job_status(_jobs[job_id])})

    def log_message(self, *a):  # keep the terminal quiet
        pass


def serve(args, cfg: dict) -> int:
    Handler.cfg = cfg
    # On Render (and similar hosts) the PORT variable is set and we must listen on all interfaces.
    port = int(os.environ.get("PORT") or args.port)
    host = args.host or ("0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    server = ThreadingHTTPServer((host, port), Handler)
    url = f"http://localhost:{port}"
    print(f"Song checker is running at {url} (listening on {host}:{port}). Ctrl+C to stop.", flush=True)
    if os.environ.get("PORT"):
        args.no_browser = True
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0
