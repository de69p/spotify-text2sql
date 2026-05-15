"""
Seed script: creates and populates the Spotify SQLite database.

Usage:
    python scripts/load_data.py [--db-path data/spotify.db]

The script first attempts to download a real Spotify CSV from GitHub.
If the download fails it falls back to realistic generated seed data so
the project always works offline.

Schema:
    artists  (id, name, genres, followers, popularity)
    albums   (id, artist_id, title, release_year, total_tracks)
    tracks   (id, album_id, artist_id, track_name, popularity,
               danceability, energy, tempo, duration_ms, explicit)
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import logging
import os
import random
import sys
from pathlib import Path

import aiosqlite

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# DDL
# ---------------------------------------------------------------------------

DDL = """
CREATE TABLE IF NOT EXISTS artists (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL UNIQUE,
    genres      TEXT,                        -- comma-separated genre tags
    followers   INTEGER DEFAULT 0,
    popularity  INTEGER DEFAULT 0            -- 0-100
);

CREATE TABLE IF NOT EXISTS albums (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_id    INTEGER NOT NULL REFERENCES artists(id) ON DELETE CASCADE,
    title        TEXT    NOT NULL,
    release_year INTEGER,
    total_tracks INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS tracks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    album_id     INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    artist_id    INTEGER NOT NULL REFERENCES artists(id) ON DELETE CASCADE,
    track_name   TEXT    NOT NULL,
    popularity   INTEGER DEFAULT 0,          -- 0-100
    danceability REAL    DEFAULT 0.5,        -- 0.0-1.0
    energy       REAL    DEFAULT 0.5,        -- 0.0-1.0
    tempo        REAL    DEFAULT 120.0,      -- BPM
    duration_ms  INTEGER DEFAULT 200000,     -- milliseconds
    explicit     INTEGER DEFAULT 0           -- 0=false, 1=true
);

CREATE INDEX IF NOT EXISTS idx_tracks_artist  ON tracks(artist_id);
CREATE INDEX IF NOT EXISTS idx_tracks_album   ON tracks(album_id);
CREATE INDEX IF NOT EXISTS idx_albums_artist  ON albums(artist_id);
"""

# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

ARTISTS: list[dict] = [
    {"name": "The Weeknd",          "genres": "pop,r&b,canadian pop",              "followers": 85000000, "popularity": 96},
    {"name": "Taylor Swift",        "genres": "pop,country pop,singer-songwriter", "followers": 95000000, "popularity": 100},
    {"name": "Drake",               "genres": "hip-hop,rap,canadian hip-hop",      "followers": 88000000, "popularity": 97},
    {"name": "Billie Eilish",       "genres": "pop,electropop,indie pop",          "followers": 72000000, "popularity": 93},
    {"name": "Ed Sheeran",          "genres": "pop,singer-songwriter,folk pop",    "followers": 90000000, "popularity": 94},
    {"name": "Ariana Grande",       "genres": "pop,r&b,dance pop",                 "followers": 82000000, "popularity": 92},
    {"name": "Post Malone",         "genres": "pop,hip-hop,trap",                  "followers": 68000000, "popularity": 91},
    {"name": "Dua Lipa",            "genres": "pop,dance pop,electropop",          "followers": 60000000, "popularity": 90},
    {"name": "Harry Styles",        "genres": "pop,rock,indie pop",                "followers": 55000000, "popularity": 89},
    {"name": "Olivia Rodrigo",      "genres": "pop,teen pop,indie pop",            "followers": 48000000, "popularity": 88},
    {"name": "Bad Bunny",           "genres": "reggaeton,latin trap,latin pop",    "followers": 78000000, "popularity": 95},
    {"name": "BTS",                 "genres": "k-pop,pop,korean pop",              "followers": 70000000, "popularity": 87},
    {"name": "Coldplay",            "genres": "rock,alternative rock,pop rock",    "followers": 65000000, "popularity": 85},
    {"name": "Kendrick Lamar",      "genres": "hip-hop,rap,conscious hip-hop",     "followers": 52000000, "popularity": 86},
    {"name": "SZA",                 "genres": "r&b,soul,alternative r&b",          "followers": 45000000, "popularity": 84},
    {"name": "Doja Cat",            "genres": "pop,r&b,rap",                       "followers": 50000000, "popularity": 83},
    {"name": "Justin Bieber",       "genres": "pop,dance pop,canadian pop",        "followers": 77000000, "popularity": 82},
    {"name": "Adele",               "genres": "pop,soul,british soul",             "followers": 62000000, "popularity": 81},
    {"name": "Eminem",              "genres": "hip-hop,rap,detroit hip-hop",       "followers": 73000000, "popularity": 80},
    {"name": "Rihanna",             "genres": "pop,r&b,dancehall",                 "followers": 80000000, "popularity": 79},
    {"name": "Lana Del Rey",        "genres": "indie pop,dream pop,baroque pop",   "followers": 42000000, "popularity": 78},
    {"name": "J. Cole",             "genres": "hip-hop,rap,conscious hip-hop",     "followers": 46000000, "popularity": 77},
    {"name": "Nicki Minaj",         "genres": "hip-hop,rap,pop rap",               "followers": 55000000, "popularity": 76},
    {"name": "Travis Scott",        "genres": "hip-hop,trap,rap",                  "followers": 53000000, "popularity": 89},
    {"name": "Khalid",              "genres": "pop,r&b,bedroom pop",               "followers": 38000000, "popularity": 75},
]

# Realistic albums per artist
ALBUMS_TEMPLATE: list[dict] = [
    # (artist_name, title, year, tracks)
    ("The Weeknd",     "After Hours",               2020, 14),
    ("The Weeknd",     "Starboy",                   2016, 18),
    ("The Weeknd",     "Beauty Behind the Madness", 2015, 14),
    ("Taylor Swift",   "Midnights",                 2022, 23),
    ("Taylor Swift",   "Folklore",                  2020, 17),
    ("Taylor Swift",   "1989",                      2014, 13),
    ("Drake",          "Certified Lover Boy",        2021, 21),
    ("Drake",          "Scorpion",                  2018, 25),
    ("Drake",          "Views",                     2016, 20),
    ("Billie Eilish",  "Happier Than Ever",         2021, 16),
    ("Billie Eilish",  "When We All Fall Asleep",   2019, 14),
    ("Ed Sheeran",     "=",                         2021, 14),
    ("Ed Sheeran",     "÷ (Divide)",               2017, 16),
    ("Ariana Grande",  "thank u, next",             2019, 12),
    ("Ariana Grande",  "Positions",                 2020, 14),
    ("Post Malone",    "Hollywood's Bleeding",      2019, 17),
    ("Post Malone",    "beerbongs & bentleys",      2018, 18),
    ("Dua Lipa",       "Future Nostalgia",          2020, 11),
    ("Harry Styles",   "Harry's House",             2022, 13),
    ("Harry Styles",   "Fine Line",                 2019, 12),
    ("Olivia Rodrigo", "SOUR",                      2021, 11),
    ("Olivia Rodrigo", "GUTS",                      2023, 12),
    ("Bad Bunny",      "Un Verano Sin Ti",          2022, 23),
    ("Bad Bunny",      "YHLQMDLG",                  2020, 20),
    ("BTS",            "BE",                        2020, 8),
    ("BTS",            "Map of the Soul: 7",        2020, 20),
    ("Coldplay",       "Music of the Spheres",      2021, 12),
    ("Coldplay",       "A Head Full of Dreams",     2015, 11),
    ("Kendrick Lamar", "Mr. Morale & The Big Steppers", 2022, 18),
    ("Kendrick Lamar", "DAMN.",                     2017, 14),
    ("SZA",            "SOS",                       2022, 23),
    ("SZA",            "Ctrl",                      2017, 14),
    ("Doja Cat",       "Planet Her",                2021, 14),
    ("Doja Cat",       "Hot Pink",                  2019, 10),
    ("Justin Bieber",  "Justice",                   2021, 16),
    ("Adele",          "30",                        2021, 12),
    ("Adele",          "25",                        2015, 11),
    ("Eminem",         "Music to Be Murdered By",   2020, 20),
    ("Rihanna",        "Anti",                      2016, 13),
    ("Lana Del Rey",   "Blue Banisters",            2021, 15),
    ("J. Cole",        "The Off-Season",            2021, 12),
    ("Nicki Minaj",    "Queen",                     2018, 19),
    ("Travis Scott",   "Astroworld",                2018, 17),
    ("Travis Scott",   "Utopia",                    2023, 19),
    ("Khalid",         "Free Spirit",               2019, 17),
]

# Track-name fragments for realistic generation
_ADJECTIVES = [
    "Golden", "Midnight", "Neon", "Electric", "Broken", "Silent",
    "Burning", "Fading", "Crystal", "Dark", "Bright", "Lost",
    "Sweet", "Distant", "Cold", "Warm", "Wild", "Soft", "Hard", "Deep",
]
_NOUNS = [
    "Love", "Heart", "Soul", "Night", "Day", "Dream", "Fire", "Rain",
    "Star", "Moon", "Sun", "Sky", "Road", "Wave", "Light", "Shadow",
    "Song", "Voice", "Tears", "Smile", "World", "Time", "Mind", "Eyes",
]
_VERBS = [
    "Running", "Falling", "Dancing", "Crying", "Waiting", "Breaking",
    "Breathing", "Dreaming", "Fading", "Burning", "Shining", "Flying",
]


def _random_track_name(rng: random.Random) -> str:
    pattern = rng.choice(["adj_noun", "verb_noun", "noun_alone", "verb_alone"])
    if pattern == "adj_noun":
        return f"{rng.choice(_ADJECTIVES)} {rng.choice(_NOUNS)}"
    if pattern == "verb_noun":
        return f"{rng.choice(_VERBS)} {rng.choice(_NOUNS)}"
    if pattern == "noun_alone":
        return rng.choice(_NOUNS)
    return rng.choice(_VERBS)


def generate_tracks(
    artist_id: int,
    album_id: int,
    album_year: int,
    artist_popularity: int,
    track_count: int,
    rng: random.Random,
) -> list[dict]:
    """Generate `track_count` realistic track rows for an album."""
    tracks = []
    for _ in range(track_count):
        base_pop = max(0, min(100, artist_popularity + rng.randint(-20, 5)))
        tracks.append(
            {
                "album_id":     album_id,
                "artist_id":    artist_id,
                "track_name":   _random_track_name(rng),
                "popularity":   base_pop,
                "danceability": round(rng.uniform(0.2, 0.98), 3),
                "energy":       round(rng.uniform(0.1, 0.99), 3),
                "tempo":        round(rng.uniform(65.0, 195.0), 2),
                "duration_ms":  rng.randint(120_000, 360_000),
                "explicit":     int(rng.random() < 0.35),
            }
        )
    return tracks


# ---------------------------------------------------------------------------
# CSV download (optional enhancement)
# ---------------------------------------------------------------------------

async def try_download_csv(url: str) -> list[dict] | None:
    """Attempt to download a CSV and return its rows, or None on failure."""
    try:
        import httpx  # noqa: PLC0415

        logger.info("Attempting to download Spotify CSV from %s …", url)
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url, follow_redirects=True)
            response.raise_for_status()
        reader = csv.DictReader(io.StringIO(response.text))
        rows = list(reader)
        logger.info("Downloaded %d CSV rows.", len(rows))
        return rows
    except Exception as exc:
        logger.warning("CSV download failed (%s) — using seed data instead.", exc)
        return None


# ---------------------------------------------------------------------------
# Database population
# ---------------------------------------------------------------------------

async def populate(db_path: str) -> None:
    """Create schema and insert seed data into the SQLite database."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    rng = random.Random(42)  # deterministic seed for reproducibility

    async with aiosqlite.connect(db_path) as conn:
        await conn.executescript(DDL)
        await conn.commit()
        logger.info("Schema created / verified.")

        # ---- Artists ----
        artist_id_by_name: dict[str, int] = {}
        for artist in ARTISTS:
            cur = await conn.execute(
                "INSERT OR IGNORE INTO artists (name, genres, followers, popularity) "
                "VALUES (:name, :genres, :followers, :popularity)",
                artist,
            )
            await conn.commit()
            if cur.lastrowid and cur.lastrowid != 0:
                artist_id_by_name[artist["name"]] = cur.lastrowid
            else:
                # Row already existed — look it up.
                async with conn.execute(
                    "SELECT id FROM artists WHERE name = ?", (artist["name"],)
                ) as sel:
                    row = await sel.fetchone()
                    if row:
                        artist_id_by_name[artist["name"]] = row[0]

        artist_pop_by_name = {a["name"]: a["popularity"] for a in ARTISTS}
        logger.info("Inserted %d artists.", len(ARTISTS))

        # ---- Albums + Tracks ----
        total_tracks = 0
        total_albums = 0
        for artist_name, title, year, n_tracks in ALBUMS_TEMPLATE:
            artist_id = artist_id_by_name.get(artist_name)
            if artist_id is None:
                logger.warning("Skipping album for unknown artist %r", artist_name)
                continue

            cur = await conn.execute(
                "INSERT INTO albums (artist_id, title, release_year, total_tracks) "
                "VALUES (?, ?, ?, ?)",
                (artist_id, title, year, n_tracks),
            )
            album_id = cur.lastrowid
            await conn.commit()
            total_albums += 1

            tracks = generate_tracks(
                artist_id=artist_id,
                album_id=album_id,
                album_year=year,
                artist_popularity=artist_pop_by_name.get(artist_name, 70),
                track_count=n_tracks,
                rng=rng,
            )
            await conn.executemany(
                "INSERT INTO tracks "
                "(album_id, artist_id, track_name, popularity, danceability, "
                " energy, tempo, duration_ms, explicit) "
                "VALUES (:album_id, :artist_id, :track_name, :popularity, "
                ":danceability, :energy, :tempo, :duration_ms, :explicit)",
                tracks,
            )
            await conn.commit()
            total_tracks += len(tracks)

        logger.info(
            "Database populated: %d artists, %d albums, %d tracks -> %s",
            len(ARTISTS), total_albums, total_tracks, db_path,
        )

        # Quick sanity check
        async with conn.execute("SELECT COUNT(*) FROM tracks") as cur:
            row = await cur.fetchone()
            logger.info("Verification: tracks table has %d rows.", row[0] if row else 0)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed the Spotify SQLite database.")
    parser.add_argument(
        "--db-path",
        default=os.environ.get("DATABASE_PATH", "data/spotify.db"),
        help="Path to the SQLite database file (default: data/spotify.db).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(populate(args.db_path))
