"""Catalog integrity tests for app/data/songs.json."""

from __future__ import annotations

import json

from app.config import GENRES, SONGS_FILE
from app.models import SongRecord


def test_songs_catalog_schema_and_balance() -> None:
    assert SONGS_FILE.exists(), f"Missing catalog file: {SONGS_FILE}"
    raw = json.loads(SONGS_FILE.read_text(encoding="utf-8"))
    assert isinstance(raw, list)

    songs = [SongRecord.model_validate(item) for item in raw]
    ids = [s.id for s in songs]
    yt_ids = [s.youtube_id for s in songs]

    assert len(ids) == len(set(ids)), "Duplicate song IDs found in songs.json"
    assert len(yt_ids) == len(set(yt_ids)), "Duplicate YouTube IDs found in songs.json"

    valid_genres = {g for g in GENRES if g != "all"}
    counts: dict[str, int] = {g: 0 for g in valid_genres}
    for song in songs:
        assert song.genre in valid_genres, f"Invalid genre '{song.genre}' on {song.id}"
        counts[song.genre] += 1

    for genre_id, count in counts.items():
        assert count >= 10, f"Genre '{genre_id}' should have at least 10 songs for Classic 10 mode, got {count}"
