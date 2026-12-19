"""Unit tests for song import CLI helper functions."""

from __future__ import annotations

from scripts.import_songs import extract_youtube_id, guess_artist_title, next_song_id


def test_extract_youtube_id_variants() -> None:
    assert extract_youtube_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://youtu.be/bu7nU9Mhpyo?si=abc") == "bu7nU9Mhpyo"
    assert extract_youtube_id("https://youtube.com/shorts/ZRtdQ81jPUQ") == "ZRtdQ81jPUQ"
    assert extract_youtube_id("https://music.youtube.com/watch?v=SX_ViT4Ra7k") == "SX_ViT4Ra7k"
    assert extract_youtube_id("https://example.com/not-youtube") is None
    assert extract_youtube_id("short") is None


def test_guess_artist_title_and_next_id() -> None:
    artist, title = guess_artist_title("Official髭男dism - Pretender [Official Video]")
    assert artist == "Official髭男dism"
    assert title == "Pretender"

    existing = [{"id": "mando-001"}, {"id": "mando-012"}, {"id": "kpop-005"}]
    assert next_song_id(existing, "mandopop") == "mando-013"
    assert next_song_id(existing, "western") == "west-001"
