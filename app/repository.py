"""Song catalog loader and smart question/distractor generator."""

from __future__ import annotations

import json
import random
from collections import Counter
from functools import lru_cache
from pathlib import Path

from app.config import GENRES, MARQUEE_ARTISTS, MIN_FEATURED_ARTIST_SONGS, SONGS_FILE
from app.models import ArtistMeta, OptionId, QuestionOption, SongRecord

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
        self._by_artist: dict[str, list[SongRecord]] = {}
        for song in songs:
            self._by_genre.setdefault(song.genre, []).append(song)
            self._by_artist.setdefault(song.artist, []).append(song)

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

    def has_artist(self, artist: str) -> bool:
        return artist in self._by_artist

    def featured_artists(self, min_songs: int = MIN_FEATURED_ARTIST_SONGS) -> list[ArtistMeta]:
        marquee_order = {name: idx for idx, name in enumerate(MARQUEE_ARTISTS)}
        items: list[ArtistMeta] = []
        for artist_name, artist_songs in self._by_artist.items():
            if len(artist_songs) < min_songs:
                continue
            primary_genre = Counter(s.genre for s in artist_songs).most_common(1)[0][0]
            genre_spec = GENRES.get(primary_genre, GENRES["all"])
            items.append(
                ArtistMeta(
                    id=artist_name,
                    label=artist_name,
                    genre=primary_genre,
                    genre_label=genre_spec.label,
                    accent=genre_spec.accent,
                    song_count=len(artist_songs),
                    is_marquee=artist_name in marquee_order,
                )
            )
        items.sort(
            key=lambda a: (
                0 if a.is_marquee else 1,
                marquee_order.get(a.id, 999),
                -a.song_count,
                a.label.lower(),
            )
        )
        return items

    def pick_question(
        self,
        *,
        genre: str,
        artist: str | None = None,
        quiz_type: str = "song",
        exclude_ids: list[str] | None = None,
        rng: random.Random | None = None,
    ) -> tuple[SongRecord, list[QuestionOption], OptionId, bool]:
        """Pick a target song and 4 shuffled options.

        Supports:
        - Standard genre song quiz (same-genre distractors, preferring different artists)
        - Artist/Band showcase (artist is set: all 4 options are songs by that same artist/band)
        - Guess Artist/Band mode (quiz_type == 'artist': 4 distinct artists, no song title spoiler)

        Returns:
            (target_song, options, correct_option_id, cycle_reset)
        """
        generator = rng if rng is not None else random

        if artist:
            if quiz_type == "artist":
                raise CatalogError("指定歌手／樂團專場僅支援猜歌名模式。")
            pool = list(self._by_artist.get(artist, []))
            if len(pool) < 4:
                raise CatalogError(f"歌手／樂團「{artist}」曲目不足 4 首，無法組成專場題目。")
        else:
            if genre not in GENRES:
                raise CatalogError(f"Unknown genre: {genre}")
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

        if quiz_type == "artist":
            distractors = self._pick_artist_distractors(target, generator)
        elif artist:
            distractors = self._pick_same_artist_distractors(target, pool, generator)
        else:
            distractors = self._pick_distractors(target, generator)

        combined: list[tuple[SongRecord, bool]] = [(target, True)] + [
            (song, False) for song in distractors
        ]
        generator.shuffle(combined)

        options: list[QuestionOption] = []
        correct_option_id: OptionId = "a"
        for opt_id, (song, is_answer) in zip(OPTION_IDS, combined, strict=True):
            if quiz_type == "artist":
                genre_spec = GENRES.get(song.genre)
                genre_label = genre_spec.label if genre_spec else song.genre
                options.append(QuestionOption(id=opt_id, title=song.artist, artist=genre_label))
            else:
                options.append(QuestionOption(id=opt_id, title=song.title, artist=song.artist))
            if is_answer:
                correct_option_id = opt_id

        return target, options, correct_option_id, cycle_reset

    def _pick_same_artist_distractors(
        self,
        target: SongRecord,
        artist_pool: list[SongRecord],
        generator: random.Random,
    ) -> list[SongRecord]:
        """Select 3 distinct distractors from the SAME artist/band for Artist Showcase."""
        selected: list[SongRecord] = []
        used_ids = {target.id}
        used_titles = {target.title.strip().lower()}

        same_artist_candidates = list(artist_pool)
        generator.shuffle(same_artist_candidates)
        for song in same_artist_candidates:
            if len(selected) == 3:
                return selected
            title_key = song.title.strip().lower()
            if song.id not in used_ids and title_key not in used_titles:
                selected.append(song)
                used_ids.add(song.id)
                used_titles.add(title_key)

        # Fallback only if artist has fewer than 4 distinct titles
        if len(selected) < 3:
            fallback = list(self._by_genre.get(target.genre, [])) + list(self._songs)
            generator.shuffle(fallback)
            for song in fallback:
                if len(selected) == 3:
                    break
                title_key = song.title.strip().lower()
                if song.id not in used_ids and title_key not in used_titles:
                    selected.append(song)
                    used_ids.add(song.id)
                    used_titles.add(title_key)

        if len(selected) < 3:
            raise CatalogError("Not enough distinct songs to generate 4 options.")

        return selected

    def _pick_artist_distractors(
        self,
        target: SongRecord,
        generator: random.Random,
    ) -> list[SongRecord]:
        """Select 3 distinct distractor artists/bands, preferring the same genre."""
        selected: list[SongRecord] = []
        used_artists = {target.artist.strip().lower()}

        same_genre_pool = list(self._by_genre.get(target.genre, []))
        generator.shuffle(same_genre_pool)
        for song in same_genre_pool:
            if len(selected) == 3:
                return selected
            artist_key = song.artist.strip().lower()
            if artist_key not in used_artists:
                selected.append(song)
                used_artists.add(artist_key)

        if len(selected) < 3:
            other_pool = list(self._songs)
            generator.shuffle(other_pool)
            for song in other_pool:
                if len(selected) == 3:
                    break
                artist_key = song.artist.strip().lower()
                if artist_key not in used_artists:
                    selected.append(song)
                    used_artists.add(artist_key)

        if len(selected) < 3:
            raise CatalogError("Not enough distinct artists to generate 4 options.")

        return selected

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
                title_key = song.title.strip().lower()
                if song.id not in used_ids and title_key not in used_titles:
                    selected.append(song)
                    used_ids.add(song.id)
                    used_titles.add(title_key)

        if len(selected) < 3:
            raise CatalogError("Not enough distinct songs to generate 4 options.")

        return selected


@lru_cache(maxsize=1)
def get_repository() -> SongRepository:
    """Cached singleton repository loaded from app/data/songs.json."""
    return SongRepository.from_file(SONGS_FILE)
