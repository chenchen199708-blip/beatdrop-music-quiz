"""Pydantic schemas for BeatDrop Music Quiz API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DifficultyId = Literal["easy", "normal", "hard"]
ModeId = Literal["classic", "survival", "guess_artist"]
QuizType = Literal["song", "artist"]
OptionId = Literal["a", "b", "c", "d"]


class SongRecord(BaseModel):
    id: str = Field(..., min_length=2)
    title: str = Field(..., min_length=1)
    artist: str = Field(..., min_length=1)
    genre: str = Field(..., min_length=1)
    youtube_id: str = Field(..., pattern=r"^[A-Za-z0-9_-]{11}$")
    start_sec: int = Field(default=30, ge=0, le=3600)
    year: int | None = Field(default=None, ge=1900, le=2100)
    tags: list[str] = Field(default_factory=list)


class GenreMeta(BaseModel):
    id: str
    label: str
    subtitle: str
    accent: str
    song_count: int


class ArtistMeta(BaseModel):
    id: str
    label: str
    genre: str
    genre_label: str
    accent: str
    song_count: int
    is_marquee: bool = False


class DifficultyMeta(BaseModel):
    id: str
    label: str
    clip_sec: int
    time_limit_sec: int
    multiplier: float
    description: str


class ModeMeta(BaseModel):
    id: str
    label: str
    description: str
    total_questions: int | None = None
    initial_lives: int | None = None


class MetaResponse(BaseModel):
    app_name: str = "BeatDrop"
    total_songs: int
    genres: list[GenreMeta]
    artists: list[ArtistMeta] = Field(default_factory=list)
    difficulties: list[DifficultyMeta]
    modes: list[ModeMeta]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    song_count: int
    genres: dict[str, int]
    custom_secret_configured: bool


class QuestionRequest(BaseModel):
    genre: str = Field(default="all")
    artist: str | None = Field(default=None)
    quiz_type: QuizType = Field(default="song")
    difficulty: DifficultyId = Field(default="normal")
    exclude_ids: list[str] = Field(default_factory=list, max_length=10000)


class QuestionOption(BaseModel):
    id: OptionId
    title: str
    artist: str


class QuestionResponse(BaseModel):
    song_ref: str
    genre: str
    genre_label: str
    artist_filter: str | None = None
    quiz_type: QuizType = "song"
    youtube_id: str
    start_sec: int
    clip_sec: int
    time_limit_sec: int
    difficulty: DifficultyId
    options: list[QuestionOption]
    round_token: str
    cycle_reset: bool = False


class AnswerRequest(BaseModel):
    round_token: str = Field(..., min_length=10)
    selected_option_id: OptionId | None = None
    elapsed_ms: int = Field(default=0, ge=0, le=120000)
    current_streak: int = Field(default=0, ge=0, le=1000)


class ScoreBreakdown(BaseModel):
    base: int
    speed_bonus: int
    combo_bonus: int
    multiplier: float
    total: int


class SongReveal(BaseModel):
    id: str
    title: str
    artist: str
    genre: str
    genre_label: str
    youtube_id: str
    youtube_url: str
    start_sec: int
    year: int | None = None


class AnswerResponse(BaseModel):
    is_correct: bool
    timed_out: bool
    correct_option_id: OptionId
    selected_option_id: OptionId | None
    points_earned: int
    new_streak: int
    breakdown: ScoreBreakdown
    song: SongReveal
