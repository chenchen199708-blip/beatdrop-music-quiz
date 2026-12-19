"""Song catalog loader and smart question/distractor generator."""

from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path

from app.config import GENRES, SONGS_FILE
from app.models import OptionId, QuestionOption, SongRecord

OPTION_IDS: tuple[OptionId, ...] = ("a", "b", "c", "d")


class CatalogError(RuntimeError):
    """Raised when the song catalog cannot satisfy a quiz request."""


class SongRepository:
    def __init__(self, songs: list[SongRecord]) -> None:
        if len(songs) < 4:
            raise CatalogError("Song catalog must contain at least 4 songs.")
        self._songs: list[SongRecord] = songs
        self._by_id: dict[str, SongRecord] = {song.id: song for song in songs}
        self._by_genre: dict[str, list[SongRecord]] = {}
        for song in songs:
            self._by_genre.setdefault(song.genre, []).append(song)

    @classmethod
    def from_file(cls, path: Path = SONGS_FILE) -> SongRepository:
        raw_text = path.read_text(encoding="utf-8")
        raw_items = json.loads(raw_text)
        songs = [SongRecord.model_validate(item) for item in raw_items]
        return cls(songs)

    @property
    def total_count(self) -> int:
        return len(self._songs)

    def get_by_id(self, song_id: str) -> SongRecord | None:
        return self._by_id.get(song_id)

    def genre_counts(self) -> dict[str, int]:
        counts = {"all": len(self._songs)}
        for genre_id in GENRES:
            if genre_id != "all":
                counts[genre_id] = len(self._by_genre.get(genre_id, []))
        return counts

    def pick_question(
        self,
        *,
        genre: str,
        exclude_ids: list[str] | None = None,
        rng: random.Random | None = None,
    ) -> tuple[SongRecord, list[QuestionOption], OptionId, bool]:
        """Pick a target song and 4 shuffled options prioritizing same-genre distractors.

        Returns:
            (target_song, options, correct_option_id, cycle_reset)
        """
        if genre not in GENRES:
            raise CatalogError(f"Unknown genre: {genre}")

        generator = rng if rng is not None else random
        pool = list(self._songs) if genre == "all" else list(self._by_genre.get(genre, []))
        if not pool:
            raise CatalogError(f"No songs available for genre '{genre}'.")

        exclude_list = exclude_ids or []
        exclude_set = set(exclude_list)
        candidates = [song for song in pool if song.id not in exclude_set]

        cycle_reset = False
        if not candidates:
            # Endless survival friendly reset: only avoid the last few songs just played
            recent_ids = set(exclude_list[-3:]) if len(pool) > 3 else set(exclude_list[-1:])
            candidates = [song for song in pool if song.id not in recent_ids] or pool
            cycle_reset = True

        target = generator.choice(candidates)
        distractors = self._pick_distractors(target, generator)

        combined: list[tuple[SongRecord, bool]] = [(target, True)] + [
            (song, False) for song in distractors
        ]
        generator.shuffle(combined)

        options: list[QuestionOption] = []
        correct_option_id: OptionId = "a"
        for opt_id, (song, is_answer) in zip(OPTION_IDS, combined, strict=True):
            options.append(QuestionOption(id=opt_id, title=song.title, artist=song.artist))
            if is_answer:
                correct_option_id = opt_id

        return target, options, correct_option_id, cycle_reset

    def _pick_distractors(
        self,
        target: SongRecord,
        generator: random.Random,
    ) -> list[SongRecord]:
        """Select 3 distractors, strongly preferring songs from the same genre."""
        selected: list[SongRecord] = []
        used_ids = {target.id}
        used_titles = {target.title.strip().lower()}

        same_genre_pool = [
            s
            for s in self._by_genre.get(target.genre, [])
            if s.id not in used_ids and s.title.strip().lower() not in used_titles
        ]
        # Prefer different artists within the same genre first for cleaner options
        diff_artist = [s for s in same_genre_pool if s.artist.strip().lower() != target.artist.strip().lower()]
        same_artist = [s for s in same_genre_pool if s.artist.strip().lower() == target.artist.strip().lower()]

        for bucket in (diff_artist, same_artist):
            shuffled = list(bucket)
            generator.shuffle(shuffled)
            for song in shuffled:
                if len(selected) == 3:
                    return selected
                title_key = song.title.strip().lower()
                if song.id not in used_ids and title_key not in used_titles:
                    selected.append(song)
                    used_ids.add(song.id)
                    used_titles.add(title_key)

        # Fallback to other genres only if the target genre has fewer than 3 distractors
        if len(selected) < 3:
            other_pool = [
                s
                for s in self._songs
                if s.id not in used_ids and s.title.strip().lower() not in used_titles
            ]
            generator.shuffle(other_pool)
            for song in other_pool:
                if len(selected) == 3:
                    break
                selected.append(song)
                used_ids.add(song.id)
                used_titles.add(song.title.strip().lower())

        if len(selected) < 3:
            raise CatalogError("Not enough distinct songs to generate 4 options.")

        return selected


@lru_cache(maxsize=1)
def get_repository() -> SongRepository:
    """Cached singleton repository loaded from app/data/songs.json."""
    return SongRepository.from_file(SONGS_FILE)
