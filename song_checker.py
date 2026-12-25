#!/usr/bin/env python3
"""Check whether a song is being played on UK radio, using radio-biz.uk.

radio-biz.uk lists ~1,300 stations and records the "now playing" text that
stations broadcast, keeping about 7 days of play history per station.

Commands:
  now      Scan every station right now (fast: ~15 requests).
  history  Search each station's play history for the last N days (slower).
  watch    Keep scanning every few minutes and log every new play to a CSV.
  serve    Open a web page with a station dropdown (easiest way to use it).
  stations List every station and its slug.
  regions  List regions and towns for --region.
  top      Top 10 most-played songs on some stations (--christmas for Christmas songs).

Examples:
  python3 song_checker.py serve
  python3 song_checker.py history --title "Song" --stations "capital,heart london" --days 7
  python3 song_checker.py history --title "Song" --region "kent,sussex" --days 7
  python3 song_checker.py top --stations "downtown radio" --christmas
  python3 song_checker.py now --title "Song Title" --artist "Artist Name"
  python3 song_checker.py history --title "Song Title" --days 7
  python3 song_checker.py watch --title "Song Title" --interval 5

Only the Python standard library is used: no installs needed.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

BASE = "https://radio-biz.uk"
USER_AGENT = "song-checker/1.0 (personal airplay checker)"
BATCH = 100  # the site's history.php accepts up to 100 stations per request
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


# ---------------------------------------------------------------- HTTP

def http_get(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def http_post_json(url: str, payload: dict, timeout: int = 30) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def retry(fn, *args, attempts: int = 3):
    for i in range(attempts):
        try:
            return fn(*args)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if i == attempts - 1:
                raise
            time.sleep(2 ** i)


# ---------------------------------------------------------------- stations

AREA_KINDS = ("region", "city")  # the site's groupings we offer as "regions"


def load_catalogue() -> tuple[dict[str, str], list[dict]]:
    """Return ({slug: station name}, [regions and towns]) from the radio-biz.uk homepage."""
    page = retry(http_get, BASE + "/")
    return parse_stations(page), parse_areas(page)


def parse_areas(page: str) -> list[dict]:
    """Regions (e.g. Kent, Scotland) and towns/cities, with how many stations each has."""
    areas, seen = [], set()
    pattern = (r'data-facet-taxonomy="(%s)" data-facet-slug="([^"]+)"[^>]*>([^<]+)<span>(\d+)'
               % "|".join(AREA_KINDS))
    for kind, slug, name, count in re.findall(pattern, page):
        if (kind, slug) not in seen:
            seen.add((kind, slug))
            areas.append({"kind": kind, "slug": slug, "name": html.unescape(name).strip(), "count": int(count)})
    return areas


def area_stations(kind: str, slug: str) -> list[str]:
    """Every station slug in one region or town, using the site's own catalogue API (30 per page)."""
    if kind not in AREA_KINDS or not re.fullmatch(r"[a-z0-9-]+", slug):
        raise ValueError("Unknown region.")
    found: list[str] = []
    offset, total = 0, None
    while total is None or offset < total:
        data = retry(http_post_json, BASE + "/api.php?action=catalog",
                     {"path": f"/{kind}/{slug}/", "facets": "", "offset": offset, "limit": 30,
                      "city": "", "query": "", "slugs": None})
        if not data.get("ok"):
            raise ValueError(data.get("message") or "radio-biz.uk didn't return that region.")
        page_slugs = list(dict.fromkeys(re.findall(r'data-slug="([^"]+)"', data.get("html") or "")))
        total = int(data.get("total") or 0)
        if not page_slugs:
            break
        found.extend(s for s in page_slugs if s not in found)
        offset += len(page_slugs)
        if offset > 3000:  # safety stop
            break
    return found


def load_stations() -> dict[str, str]:
    """Return {slug: station name} from the station catalogue on the homepage."""
    return parse_stations(retry(http_get, BASE + "/"))


def parse_stations(page: str) -> dict[str, str]:
    stations: dict[str, str] = {}
    for m in re.finditer(r'\{"slug":"([^"]+)","name":"((?:[^"\\]|\\.)*)"', page):
        slug = m.group(1)
        name = json.loads('"' + m.group(2) + '"')
        stations.setdefault(slug, name)
    if not stations:
        sys.exit("Could not read the station list from radio-biz.uk (site layout may have changed).")
    return stations


# ---------------------------------------------------------------- matching

def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


class Matcher:
    def __init__(self, title: str, artist: str | None):
        self.title = norm(title)
        self.artist = norm(artist) if artist else ""
        if not self.title:
            sys.exit("Please give a song title.")

    def __call__(self, played: str) -> bool:
        p = " " + norm(played) + " "
        if " " + self.title + " " not in p:
            return False
        return not self.artist or (" " + self.artist + " ") in p


# ---------------------------------------------------------------- now playing

def now_playing(slugs: list[str]) -> dict[str, tuple[str, int]]:
    """Return {slug: (now playing text, unix time observed)}."""
    out: dict[str, tuple[str, int]] = {}
    batches = [slugs[i:i + BATCH] for i in range(0, len(slugs), BATCH)]

    def fetch(batch):
        return retry(http_post_json, BASE + "/history.php", {"stations": batch})

    with ThreadPoolExecutor(max_workers=4) as pool:
        for data in pool.map(fetch, batches):
            tracks = data.get("tracks") or {}
            obs = data.get("observations") or {}
            for slug, text in tracks.items():
                if isinstance(text, str) and text.strip():
                    out[slug] = (html.unescape(text.strip()), int(obs.get(slug) or 0))
    return out


# ---------------------------------------------------------------- history

ROW = re.compile(r'<li><time datetime="([^"]+)">[^<]*</time><span>(.*?)</span></li>', re.S)


def station_history_day(slug: str, day: str) -> list[tuple[str, str]]:
    """Return [(iso time, text)] for one station on one date (YYYY-MM-DD)."""
    try:
        page = retry(http_get, f"{BASE}/radio/{slug}/history/{day}")
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return []
        raise
    return [(t, html.unescape(re.sub(r"<[^>]+>", "", s)).strip()) for t, s in ROW.findall(page)]


# ---------------------------------------------------------------- output

def fmt_time(value) -> str:
    try:
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(value, timezone.utc)
        else:
            dt = datetime.fromisoformat(value)
        return dt.astimezone().strftime("%a %d %b %Y %H:%M")
    except (ValueError, OSError):
        return str(value)


def station_url(slug: str) -> str:
    return f"{BASE}/radio/{slug}/history"


def append_csv(path: str, rows: list[dict]) -> None:
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["played_at_utc", "station", "slug", "now_playing", "link"])
        if new:
            w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- commands

def cmd_now(args, matcher, stations) -> int:
    print(f"Checking {len(stations)} stations on radio-biz.uk right now…")
    playing = now_playing(list(stations))
    hits = [(s, t, ts) for s, (t, ts) in playing.items() if matcher(t)]
    print(f"{len(playing)} stations are reporting what they're playing.\n")
    if not hits:
        print("Not playing anywhere right now.")
        return 1
    for slug, text, ts in sorted(hits, key=lambda h: stations.get(h[0], h[0]).lower()):
        print(f"ON AIR: {stations.get(slug, slug)}  —  {text}  (seen {fmt_time(ts)})")
        print(f"        {station_url(slug)}")
    return 0


def eta(seconds: float) -> str:
    seconds = max(2, round(seconds * 1.1))
    return f"{seconds} seconds" if seconds < 90 else f"{round(seconds / 60)} minutes"


def search_history(matcher, stations, slugs, n_days, workers=6, progress=False,
                   on_progress=None) -> list[dict]:
    """Search play history. on_progress(done, total, plays_found) is called after each page."""
    today = datetime.now(timezone.utc).date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(max(1, min(n_days, 8)))]
    jobs = [(s, d) for s in slugs for d in days]
    if progress:
        print(f"Searching {len(slugs)} station(s) × {len(days)} day(s) = {len(jobs)} pages "
              f"(about {eta(len(jobs) / workers)})…", flush=True)
    hits: list[dict] = []
    done = 0
    started = time.time()
    if on_progress:
        on_progress(0, len(jobs), 0)

    def work(job):
        slug, day = job
        try:
            return slug, station_history_day(slug, day)
        except Exception:
            return slug, []

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for slug, rows in pool.map(work, jobs):
            done += 1
            for when, text in rows:
                if matcher(text):
                    hits.append({"played_at_utc": when, "station": stations.get(slug, slug),
                                 "slug": slug, "now_playing": text, "link": station_url(slug)})
            if on_progress:
                on_progress(done, len(jobs), len(hits))
            if progress and (done % 50 == 0 or done == len(jobs)):
                pct = 100 * done // len(jobs)
                left = (time.time() - started) / done * (len(jobs) - done)
                left_txt = f", about {eta(left)} left" if done < len(jobs) else ""
                line = f"{pct}% ({done}/{len(jobs)} pages), {len(hits)} plays found{left_txt}"
                if sys.stderr.isatty():
                    print(f"\r  {line}\033[K", end="", file=sys.stderr, flush=True)
                elif done % 500 == 0 or done == len(jobs):
                    print(f"  {line}", file=sys.stderr, flush=True)
    if progress and sys.stderr.isatty():
        print(file=sys.stderr)
    # de-duplicate (same station+time can appear on adjacent day pages)
    uniq = {(h["slug"], h["played_at_utc"]): h for h in hits}
    return sorted(uniq.values(), key=lambda h: h["played_at_utc"], reverse=True)


def pick_stations(args, stations, areas=None) -> dict[str, str]:
    """Narrow the station list with --stations and/or --region (comma-separated)."""
    if not getattr(args, "stations", None) and not getattr(args, "region", None):
        return stations
    chosen = {}
    for w in [w.strip() for w in (getattr(args, "region", None) or "").split(",") if w.strip()]:
        area = next((a for a in areas or [] if a["slug"] == w or norm(a["name"]) == norm(w)), None) or \
               next((a for a in areas or [] if norm(w) in norm(a["name"])), None)
        if not area:
            print(f"warning: no region or town matches '{w}' (run `regions` to list them)", file=sys.stderr)
            continue
        slugs = area_stations(area["kind"], area["slug"])
        print(f"{area['name']}: {len(slugs)} stations", file=sys.stderr)
        chosen.update({s: stations.get(s, s) for s in slugs})
    wanted = [w.strip() for w in (getattr(args, "stations", None) or "").split(",") if w.strip()]
    for w in wanted:
        found = {s: n for s, n in stations.items() if s == w} or \
                {s: n for s, n in stations.items() if norm(w) in norm(n)}
        if not found:
            print(f"warning: no station matches '{w}'", file=sys.stderr)
        chosen.update(found)
    if not chosen:
        sys.exit("No stations matched. Run `python3 song_checker.py stations` or `regions` to list them.")
    return chosen


def cmd_regions(args, matcher, areas) -> int:
    for kind, label in (("region", "Regions"), ("city", "Towns and cities")):
        print(f"\n{label}:")
        for a in sorted((a for a in areas if a["kind"] == kind), key=lambda a: a["name"].lower()):
            print(f"  {a['slug']:32} {a['name']} ({a['count']})")
    return 0


def cmd_stations(args, matcher, stations) -> int:
    for slug, name in sorted(stations.items(), key=lambda x: x[1].lower()):
        print(f"{slug:45} {name}")
    return 0


def cmd_history(args, matcher, stations) -> int:
    if args.all_stations or getattr(args, "stations", None):
        slugs = list(stations)
    else:
        # Only stations that report song info have useful history.
        slugs = list(now_playing(list(stations)))
    hits = search_history(matcher, stations, slugs, args.days, args.workers, progress=True)
    if not hits:
        print(f"\nNo plays found in the last {min(max(args.days, 1), 8)} day(s).")
        return 1
    print(f"\nFound {len(hits)} play(s) on {len({h['slug'] for h in hits})} station(s):\n")
    for h in hits:
        print(f"{fmt_time(h['played_at_utc'])}  {h['station']}  —  {h['now_playing']}")
    if args.csv:
        append_csv(args.csv, hits)
        print(f"\nSaved to {args.csv}")
    return 0


def cmd_top(args, matcher, stations) -> int:
    import charts  # imported here: charts.py itself imports from this file
    mode = "christmas" if args.christmas else "no-christmas" if args.no_christmas else "all"
    entries = search_history(lambda text: True, stations, list(stations), args.days, args.workers, progress=True)
    c = charts.build_chart(entries, mode, args.limit)
    label = {"all": "songs", "christmas": "Christmas songs", "no-christmas": "songs (not Christmas)"}[mode]
    where = next(iter(stations.values())) if len(stations) == 1 else f"{len(stations)} stations"
    print(f"\nTop {args.limit} {label} on {where}, last {args.days} day(s): "
          f"{c['total_plays']} plays, {c['different_songs']} songs, {c['christmas_share']}% Christmas\n")
    if not c["songs"]:
        print("No songs found.")
        return 1
    for s in c["songs"]:
        print(f"{s['rank']:>3}. {s['plays']:>4} plays  {s['title']} — {s['artist']}")
    return 0


def cmd_watch(args, matcher, stations) -> int:
    seen: set[tuple[str, int]] = set()
    print(f"Watching {len(stations)} stations every {args.interval} min. "
          f"Plays are logged to {args.csv}. Press Ctrl+C to stop.")
    while True:
        try:
            playing = now_playing(list(stations))
            new = []
            for slug, (text, ts) in playing.items():
                if matcher(text):
                    # One song can't play twice within 3 minutes; bucket to avoid duplicates.
                    key = (slug, ts // 600)
                    if key not in seen and (slug, ts // 600 - 1) not in seen:
                        seen.add(key)
                        new.append({"played_at_utc": datetime.fromtimestamp(ts, timezone.utc).isoformat(),
                                    "station": stations.get(slug, slug), "slug": slug,
                                    "now_playing": text, "link": station_url(slug)})
            stamp = datetime.now().strftime("%H:%M")
            for h in new:
                print(f"[{stamp}] ON AIR: {h['station']}  —  {h['now_playing']}\a")
            if new:
                append_csv(args.csv, new)
            else:
                print(f"[{stamp}] checked {len(playing)} stations, not playing right now", flush=True)
        except Exception as e:  # keep watching through network hiccups
            print(f"error: {e}", file=sys.stderr)
        time.sleep(args.interval * 60)


# ---------------------------------------------------------------- main

def main() -> int:
    cfg = {}
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg = json.load(f)

    p = argparse.ArgumentParser(description="Check if a song is being played on UK radio (via radio-biz.uk).")
    p.add_argument("--title", default=cfg.get("title"), help="song title (or set it in config.json)")
    p.add_argument("--artist", default=cfg.get("artist"), help="artist name (optional, makes matching stricter)")
    p.add_argument("--region", default=",".join(cfg.get("regions") or []) or None,
                   help="only check stations in these regions or towns (comma-separated), e.g. \"kent,glasgow\"")
    p.add_argument("--stations", default=",".join(cfg.get("stations") or []) or None,
                   help="only check these stations (comma-separated slugs or name parts)")
    # let --title/--artist go before or after the command
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--title", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    common.add_argument("--artist", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    common.add_argument("--region", default=argparse.SUPPRESS,
                        help="only stations in these regions or towns, e.g. \"kent,glasgow\"")
    common.add_argument("--stations", default=argparse.SUPPRESS,
                        help="only these stations: comma-separated slugs or name parts, e.g. \"capital,heart london\"")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("now", parents=[common], help="check every station right now")
    h = sub.add_parser("history", parents=[common], help="search the last N days of play history")
    h.add_argument("--days", type=int, default=7, help="days to search, 1-8 (default 7)")
    h.add_argument("--workers", type=int, default=6, help="parallel requests (default 6)")
    h.add_argument("--all-stations", action="store_true",
                   help="also search stations not reporting a song right now (slower)")
    h.add_argument("--csv", help="also save plays to this CSV file")
    w = sub.add_parser("watch", parents=[common], help="keep checking and log plays to a CSV")
    w.add_argument("--interval", type=float, default=3, help="minutes between checks (default 3)")
    w.add_argument("--csv", default="plays.csv", help="log file (default plays.csv)")
    t = sub.add_parser("top", parents=[common], help="top 10 most-played songs on some stations")
    t.add_argument("--days", type=int, default=7, help="days of history, 1-8 (default 7)")
    t.add_argument("--limit", type=int, default=10, help="how many songs (default 10)")
    t.add_argument("--christmas", action="store_true", help="Christmas songs only")
    t.add_argument("--no-christmas", action="store_true", help="leave Christmas songs out")
    t.add_argument("--workers", type=int, default=6, help="parallel requests (default 6)")
    sub.add_parser("stations", help="list every station and its slug")
    sub.add_parser("regions", help="list regions and towns you can use with --region")
    sv = sub.add_parser("serve", help="open the web page with a station dropdown")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    sv.add_argument("--host", help="address to listen on (default 127.0.0.1, or 0.0.0.0 when PORT is set)")
    args = p.parse_args()

    if args.cmd == "stations":
        return cmd_stations(args, None, load_stations())
    if args.cmd == "regions":
        return cmd_regions(args, None, load_catalogue()[1])
    if args.cmd == "serve":
        from web import serve
        return serve(args, cfg)
    if args.cmd == "top":
        if not getattr(args, "stations", None) and not getattr(args, "region", None):
            p.error('top needs --stations or --region, e.g. --stations "downtown radio"')
        all_stations, areas = load_catalogue()
        return cmd_top(args, None, pick_stations(args, all_stations, areas))
    if not args.title:
        p.error("give --title \"Song Title\" (and ideally --artist), or put them in config.json")
    matcher = Matcher(args.title, args.artist)
    all_stations, areas = load_catalogue()
    stations = pick_stations(args, all_stations, areas)

    cmd = args.cmd or "now"
    try:
        return {"now": cmd_now, "history": cmd_history, "watch": cmd_watch}[cmd](args, matcher, stations)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
