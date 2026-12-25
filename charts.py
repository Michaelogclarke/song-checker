"""Top 10 charts from radio play history: most-played songs, Christmas songs, or non-Christmas songs.

Stations publish "now playing" text in many formats ("Artist - Title", "Title by Artist",
"Now Playing: ...", ads, station jingles). This module turns that text into songs, counts
plays, and spots Christmas songs.
"""

from __future__ import annotations

import re
from collections import defaultdict

from song_checker import norm

# ---------------------------------------------------------------- Christmas songs

# Words that almost always mean a Christmas song when they appear in the title or artist.
CHRISTMAS_WORDS = re.compile(
    r"\b(christmas\w*|xmas\w*|x mas|santa|sleigh|jingle|mistletoe|reindeer|rudolph|snowman|frosty|"
    r"noel|nowell|yule|yuletide|navidad|bethlehem|nativity|manger|carol of|carols|wenceslas|"
    r"herald angels|little drummer boy|silent night|holy night|deck the hall|let it snow|"
    r"winter wonderland|holly|feliz|elf|elves|north pole|stocking|tinsel|chestnuts|"
    r"merry|o come all ye|joy to the world|first noel|gaudete|ding dong merrily|"
    r"winter|presents?|naughty|marshmallow|unwrap\w*|dulce jubilo|time of (the )?year|snow(ing|flakes?)?|"
    r"december|wrapped in|under the tree|kris kringle|st nick|saint nick|angels we have heard)\b"
)

# Well-known Christmas songs whose titles don't contain a Christmas word.
CHRISTMAS_TITLES = {norm(t) for t in """
Stay Another Day
2000 Miles
One More Sleep
My Only Wish
My Only Wish (This Year)
Stop The Cavalry
Time For Change
One I've Been Missing
Saviour's Day
Fairytale Of New York
Walking In The Air
Underneath The Tree
Under The Tree
Baby It's Cold Outside
Sleigh Ride
It's The Most Wonderful Time Of The Year
Most Wonderful Time Of The Year
A Spaceman Came Travelling
Mary's Boy Child
Mary's Boy Child Oh My Lord
Little Saint Nick
Do You Hear What I Hear
Peace On Earth
In The Bleak Midwinter
A Winter's Tale
December Will Be Magic Again
When A Child Is Born
Pipes Of Peace
Wonderful Dream
A Wonderful Dream
Cold December Night
Dominick The Donkey
Dominick The Italian Christmas Donkey
Buy Me Presents
This Time Of Year
Grown-Up Christmas List
The Little Drummer Boy
Sweater Weather Christmas
Must Be Santa
Wrapped In Red
What If
Two Front Teeth
Do They Know
Snow Is Falling
White Winter Hymnal
Lonely Pup
Coventry Carol
Away In A Manger
Hark The Herald Angels Sing
O Little Town Of Bethlehem
Once In Royal David's City
God Rest Ye Merry Gentlemen
Good King Wenceslas
The Holly And The Ivy
Gabriel's Message
Last Christmas
Snowman
Cozy Little Christmas
River
Shake Up Christmas
Christmas Lights
Happy Xmas
Mele Kalikimaka
Ave Maria
Auld Lang Syne
""".strip().splitlines()} - {norm("River"), norm("Ave Maria"), norm("Auld Lang Syne")}
# (River, Ave Maria and Auld Lang Syne are left out on purpose: they're played all year.)


# Songs that match a winter word but are played all year round.
NOT_CHRISTMAS_TITLES = {norm(t) for t in """
Snow
Snow (Hey Oh)
December 1963
December, 1963 (Oh, What A Night)
Oh What A Night
Winter
Winter Song
A Hazy Shade Of Winter
Hazy Shade Of Winter
Wake Me Up When September Ends
Presents
Snowblind
Kiss Me Through The Phone
""".strip().splitlines()}


def is_christmas(artist: str, title: str) -> bool:
    t = norm(title)
    base = norm(re.sub(r"\s*[\(\[,].*$", "", title))  # without "(Remastered)", "[Live]", ", 1963…"
    if t in NOT_CHRISTMAS_TITLES or base in NOT_CHRISTMAS_TITLES:
        return False
    if t in CHRISTMAS_TITLES or base in CHRISTMAS_TITLES:
        return True
    a = norm(artist)
    return bool(CHRISTMAS_WORDS.search(t)) or "christmas" in a or "xmas" in a


# ---------------------------------------------------------------- turning "now playing" text into songs

PREFIX = re.compile(r"^\s*(now playing|now on air|on air|playing now|now)\s*[:\-–]\s*", re.I)
SEP = re.compile(r"\s+[-–—|]\s+")
NOT_SONGS = re.compile(
    r"\b(news|weather|travel|traffic|advert|adbreak|commercial|sponsor|jingle (id|bed)|station id|"
    r"podcast|phone ?in|competition|www\.|\.co\.uk|\.com|call us|text us|listen live|"
    r"breakfast|drivetime|the [a-z]+ show|mission christmas|cash for kids)\b", re.I)


def split_song(text: str) -> tuple[str, str] | None:
    """Return (artist, title) or None if the text doesn't look like a song."""
    text = PREFIX.sub("", text or "").strip().strip("|").strip()
    if not text or len(text) > 140 or NOT_SONGS.search(text):
        return None
    m = re.match(r"^(.+?)\s+by\s+(.+)$", text, re.I)  # "Title by Artist"
    if m and not SEP.search(text):
        title, artist = m.group(1), m.group(2)
    else:
        parts = SEP.split(text, maxsplit=1)
        if len(parts) != 2:
            return None
        artist, title = parts
    artist, title = artist.strip(" .-|"), title.strip(" .-|")
    if not artist or not title or len(norm(title)) < 2 or not re.search(r"[A-Za-z]", title):
        return None
    return artist, title


def _key(artist: str, title: str) -> str:
    # Merge "Wham" / "Wham!" and "Pogues ft. Kirsty MacColl" / "The Pogues feat. ..." under one song.
    a = norm(artist)
    a = re.sub(r"^the ", "", a)
    a = re.split(r" (?:ft|feat|featuring|and|with|x|vs) ", a)[0]
    t = norm(re.sub(r"\s*[\(\[].*?[\)\]]", "", title)) or norm(title)
    return f"{a}|{t}"


def _nice(text: str) -> str:
    """Tidy SHOUTING CAPS into Title Case; leave mixed case alone."""
    return text.title() if text.isupper() and len(text) > 3 else text


def build_chart(entries: list[dict], mode: str = "all", limit: int = 10) -> dict:
    """entries: dicts with played_at_utc, slug, station, now_playing.

    mode: "all", "christmas" (Christmas songs only) or "no-christmas".
    """
    songs: dict[str, dict] = {}
    last_seen: dict[tuple[str, str], str] = {}
    counted = skipped = 0
    for e in sorted(entries, key=lambda e: e["played_at_utc"]):
        parsed = split_song(e["now_playing"])
        if not parsed:
            skipped += 1
            continue
        artist, title = parsed
        key = _key(artist, title)
        flipped = _key(title, artist)  # some stations write "Title - Artist"
        if key not in songs and flipped in songs:
            key = flipped
            artist, title = songs[key]["artist"], songs[key]["title"]
        # Some stations log the same play twice a minute apart: count it once.
        prev = last_seen.get((e["slug"], key))
        last_seen[(e["slug"], key)] = e["played_at_utc"]
        if prev and _minutes_between(prev, e["played_at_utc"]) < 8:
            continue
        counted += 1
        s = songs.get(key)
        if not s:
            s = songs[key] = {"artist": _nice(artist), "title": _nice(title), "plays": 0,
                              "stations": defaultdict(int), "last_played": e["played_at_utc"],
                              "christmas": is_christmas(artist, title)}
        s["plays"] += 1
        s["stations"][e["station"]] += 1
        s["last_played"] = max(s["last_played"], e["played_at_utc"])

    pool = list(songs.values())
    christmas_plays = sum(s["plays"] for s in pool if s["christmas"])
    if mode == "christmas":
        pool = [s for s in pool if s["christmas"]]
    elif mode == "no-christmas":
        pool = [s for s in pool if not s["christmas"]]
    pool.sort(key=lambda s: s["last_played"], reverse=True)               # ties: most recent first
    pool.sort(key=lambda s: (s["plays"], len(s["stations"])), reverse=True)

    top = []
    for rank, s in enumerate(pool[:limit], 1):
        top.append({
            "rank": rank, "artist": s["artist"], "title": s["title"], "plays": s["plays"],
            "christmas": s["christmas"], "last_played": s["last_played"],
            "stations": sorted(s["stations"].items(), key=lambda x: -x[1]),
        })
    return {
        "mode": mode, "songs": top,
        "total_plays": counted, "different_songs": len(songs),
        "christmas_share": round(100 * christmas_plays / counted) if counted else 0,
        "not_songs": skipped,
    }


def _minutes_between(a: str, b: str) -> float:
    from datetime import datetime
    try:
        return abs((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()) / 60
    except ValueError:
        return 999
