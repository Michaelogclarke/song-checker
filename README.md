# Song checker

Checks whether a song is playing on UK radio, using data from [radio-biz.uk](https://radio-biz.uk).
That site shows the "now playing" info for about 1,300 stations and keeps 7 days of play history for each.

You only need Python 3. Nothing to install.

## Easiest: the web page

```bash
python3 song_checker.py serve
```

A page opens at http://localhost:8000. Enter the song title (and artist), pick stations from the
dropdown, choose how far back to search, and press **Check**. Your choices are saved for next time.

- **Right now only** works with every station and takes about 5 seconds.
- **History** (today, 2 days or 7 days) searches each chosen station's history.
  A handful of stations over 7 days takes about 10 seconds. Up to 60 stations can be picked.

## Command line

```bash
# Is it on anywhere right now? (all stations)
python3 song_checker.py now --title "Song Title" --artist "Artist"

# Last 7 days on chosen stations (slugs or parts of names, comma-separated)
python3 song_checker.py history --title "Song Title" --stations "capital london,heart,q radio" --days 7

# Every station's history (about 15–20 minutes for 7 days)
python3 song_checker.py history --title "Song Title" --days 7 --csv plays.csv

# Keep checking every 3 minutes and log each play to plays.csv
python3 song_checker.py watch --title "Song Title" --artist "Artist"

# List all stations and their slugs
python3 song_checker.py stations
```

To avoid typing the song every time, create `config.json` next to the script:

```json
{ "title": "Song Title", "artist": "Artist", "stations": ["capital-london", "heart-london"] }
```

## Limits

- It can only see stations that publish what they're playing. About a third of stations don't.
- Matching ignores capitals, accents and punctuation. "Title - Artist", "Artist - Title" and
  "Title by Artist" all match. Adding the artist avoids false matches with other songs of the same name.
- If radio-biz.uk changes its website, the script may need updating.
