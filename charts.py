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

# 100 well-known Christmas songs whose titles don't contain a Christmas word, so the keywords above
# would miss them. "Title | Artist" means only that artist's song counts: other songs with the
# same title (Cher's "Believe", Celine Dion's "The Power Of Love") are played all year.
KNOWN_CHRISTMAS_SONGS = """
2000 Miles
A Child Is Born
A Spaceman Came Travelling
Adeste Fideles
Angels From The Realms Of Glory
Baby It's Cold Outside
Believe | Josh Groban
Better Days | Goo Goo Dolls
Breath Of Heaven
Bring A Torch Jeanette Isabella
Candlelight Carol
Candy Cane Lane
Children Go Where I Send Thee
Count Your Blessings Instead Of Sheep
Coventry Carol
Dance Of The Sugar Plum Fairy
Do You Hear What I Hear
Dominick The Donkey
Don't Let The Bells End
Fairytale Of New York
Gabriel's Message
Gloucestershire Wassail
Go Tell It On The Mountain
Happy Holiday
Here We Come A-Wassailing
Ho Ho Ho
Home For The Holidays
Huron Carol
I Saw Three Ships
I'll Be Home | Meghan Trainor
Il Est Ne
In The Bleak Midwinter
Infant Holy Infant Lowly
It Came Upon The Midnight Clear
Jesus Christ The Apple Tree
Keeping The Dream Alive
Let There Be Peace On Earth
Light Of The Stable
Linus And Lucy
Little Donkey
Little Town | Cliff Richard
Lo How A Rose E'er Blooming
Lonely Pup
Mary Did You Know
Mary Had A Baby
Mary's Boy Child
Masters In This Hall
Mele Kalikimaka
My Only Wish
O Come O Come Emmanuel
O Tannenbaum
Of The Father's Love Begotten
Once In Royal David's City
One I've Been Missing
One More Sleep
Past Three O'Clock
Patapan
Peace On Earth
Personent Hodie
Pipes Of Peace
Pretty Paper
Ring Out Solstice Bells
Rise Up Shepherd And Follow
River | Ellie Goulding
River | Joni Mitchell
Saviour's Day
Shepherd's Pipe Carol
Silver And Gold
Silver Bells
Somewhere In My Memory
Stay Another Day
Star Carol
Stille Nacht
Stop The Cavalry
Sussex Carol
Sweet Little Jesus Boy
The Angel Gabriel
The Boar's Head Carol
The Cherry Tree Carol
The Chipmunk Song
The Man With All The Toys
The Most Wonderful Day Of The Year
The Power Of Love | Frankie Goes To Hollywood
The Power Of Love | Gabrielle Aplin
The Season's Upon Us
This One's For The Children | New Kids On The Block
Time For Change
Tomorrow Shall Be My Dancing Day
Underneath The Tree
Unto Us A Child Is Born
Up On The Housetop
Walking In The Air
We Three Kings
Wexford Carol
What Child Is This
What If | Kate Winslet
When A Child Is Born
While Shepherds Watched Their Flocks
Wonderful Dream
You're A Mean One Mr Grinch

""".strip().splitlines()

def _title_key(title: str) -> str:
    """Normalised title without a leading "A" or "The" ("A Wonderful Dream" = "Wonderful Dream")."""
    return re.sub(r"^(a|the) ", "", norm(title))


CHRISTMAS_TITLES: set[str] = set()                   # any artist
CHRISTMAS_BY_ARTIST: dict[str, set[str]] = {}        # title -> artists it counts for
for _line in KNOWN_CHRISTMAS_SONGS:
    _title, _, _artist = (p.strip() for p in _line.partition("|"))
    if _artist:
        CHRISTMAS_BY_ARTIST.setdefault(_title_key(_title), set()).add(norm(_artist))
    else:
        CHRISTMAS_TITLES.add(_title_key(_title))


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
    base = norm(re.sub(r"\s*[\(\[,/].*$", "", title))  # without "(Remastered)", "[Live]", ", 1963…", "/ Oh My Lord"
    if t in NOT_CHRISTMAS_TITLES or base in NOT_CHRISTMAS_TITLES:
        return False
    keys = (_title_key(title), _title_key(re.sub(r"\s*[\(\[,/].*$", "", title)))
    if any(k in CHRISTMAS_TITLES for k in keys):
        return True
    a = norm(artist)
    for title_key in keys:
        if any(who in a for who in CHRISTMAS_BY_ARTIST.get(title_key, ())):
            return True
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
