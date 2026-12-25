# Song checker

Checks whether a song is playing on UK radio, using data from [radio-biz.uk](https://radio-biz.uk).
That site shows the "now playing" info for about 1,300 stations and keeps 7 days of play history for each.

You only need Python 3. Nothing to install.

## Easiest: the web page

```bash
python3 song_checker.py serve
```

A page opens at http://localhost:8000. Enter the song title (and artist), then choose where to look:

- **Region or town**: tap England, Scotland, Wales or Northern Ireland, or type to search
  99 regions and 185 towns (Kent, Yorkshire, Glasgow…). Each one adds all of its stations;
  add as many as you like and remove them again with ×.
- **Stations**: add or remove single stations, with a search box.

Choose how far back to search and press **Check**. Your choices are saved for next time.

- **Right now only** works with every station and takes about 5 seconds.
- **History** (today, 2 days or 7 days) searches each chosen station's history. The page shows
  how long it will take before you start, then a live countdown with a progress bar.
  A search can be up to about 3 minutes long, for example about 210 stations over 7 days, or
  every station for today only. Hosts can change the limit with `MAX_HISTORY_PAGES`
  (default 1500 pages).

### Top charts (top 10 and top 100)

Below the song finder, **Top charts** shows the most-played songs on a station, worked out
from its play history (today, 2 days or 7 days). It starts on Downtown Radio, but you can type
any station, or tick "Use my selected stations" to chart a whole region.

- **Top 10 songs**, **🎄 Top 10 Christmas songs**, **Top 100 songs** and
  **🎄 Top 100 Christmas songs** buttons, plus a **Not Christmas** tab, which is handy in
  December when Christmas songs take over. Top 100 lists are compact: tap a title to look it up.
- **Find where else this is playing** copies a song into the song finder.

Christmas songs are recognised from their titles in two ways:

- **Keywords** such as "Christmas", "Santa", "snow" or "mistletoe".
- **A list of 100 known Christmas songs** whose titles don't give them away, such as
  "Stay Another Day", "2000 Miles", "Fairytale Of New York" and "Walking In The Air".
  Some entries only count for one artist, because the title is also an everyday song:
  Frankie Goes To Hollywood's "The Power Of Love" counts, but Celine Dion's doesn't.

The odd song may still land in the wrong list. Both lists are in `charts.py`
(`KNOWN_CHRISTMAS_SONGS`, one song per line, `Title | Artist` to limit it to one artist).

## Hosting on Render

The repo includes a `render.yaml`, so Render can set everything up for you:

1. Sign in at [render.com](https://render.com) and connect your GitHub account.
2. Click **New → Blueprint**, pick this repository, and choose the branch.
3. Render asks for `APP_PASSWORD`. Type a password to keep the page private, or leave it
   blank to make it public. When you open the site, the browser asks for a username
   (anything works) and that password.
4. Click **Apply**. After a minute you get a link like `https://song-checker-xxxx.onrender.com`.

To set it up by hand instead, create a **Web Service** with build command `true` and
start command `python3 song_checker.py serve`.

On the free plan the site sleeps after 15 minutes without visitors. The first visit after
that takes about 30–60 seconds to wake it. `watch` mode doesn't run on Render: the web page
only checks when you press the button.

## Command line

```bash
# Is it on anywhere right now? (all stations)
python3 song_checker.py now --title "Song Title" --artist "Artist"

# Last 7 days on chosen stations (slugs or parts of names, comma-separated)
python3 song_checker.py history --title "Song Title" --stations "capital london,heart,q radio" --days 7

# Last 7 days on every station in some regions or towns
python3 song_checker.py history --title "Song Title" --region "kent,glasgow" --days 7

# Every station's history (about 15–20 minutes for 7 days)
python3 song_checker.py history --title "Song Title" --days 7 --csv plays.csv

# Top 10 songs on a station (or --region), optionally Christmas songs only
python3 song_checker.py top --stations "downtown radio" --days 7
python3 song_checker.py top --stations "downtown radio" --christmas
python3 song_checker.py top --stations "downtown radio" --christmas --limit 100

# Keep checking every 3 minutes and log each play to plays.csv
python3 song_checker.py watch --title "Song Title" --artist "Artist"

# List all stations, or all regions and towns
python3 song_checker.py stations
python3 song_checker.py regions
```

To avoid typing the song every time, create `config.json` next to the script:

```json
{ "title": "Song Title", "artist": "Artist", "regions": ["kent"], "stations": ["capital-london"] }
```

## Limits

- It can only see stations that publish what they're playing. About a third of stations don't.
- Matching ignores capitals, accents and punctuation. "Title - Artist", "Artist - Title" and
  "Title by Artist" all match. Adding the artist avoids false matches with other songs of the same name.
- If radio-biz.uk changes its website, the script may need updating.
