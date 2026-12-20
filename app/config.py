"""Application configuration, game constants, and runtime settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
SONGS_FILE = BASE_DIR / "data" / "songs.json"
STATIC_DIR = ROOT_DIR / "static"

DEFAULT_DEV_SECRET = "beatdrop-dev-secret-change-in-vercel-env"
TOKEN_TTL_SECONDS = 600  # 10 minutes
CLASSIC_TOTAL_QUESTIONS = 10
SURVIVAL_INITIAL_LIVES = 3
MIN_FEATURED_ARTIST_SONGS = 10

MARQUEE_ARTISTS: tuple[str, ...] = (
    "五月天 Mayday",
    "周杰倫 Jay Chou",
    "BTS",
    "BABYMONSTER",
)


@dataclass(frozen=True)
class DifficultySpec:
    id: str
    label: str
    clip_sec: int
    time_limit_sec: int
    multiplier: float
    description: str


@dataclass(frozen=True)
class GenreSpec:
    id: str
    label: str
    subtitle: str
    accent: str


@dataclass(frozen=True)
class ModeSpec:
    id: str
    label: str
    description: str
    total_questions: int | None = None
    initial_lives: int | None = None


DIFFICULTIES: dict[str, DifficultySpec] = {
    "easy": DifficultySpec(
        id="easy",
        label="簡單",
        clip_sec=15,
        time_limit_sec=15,
        multiplier=1.0,
        description="15 秒片段・15 秒作答・×1.0 倍率",
    ),
    "normal": DifficultySpec(
        id="normal",
        label="普通",
        clip_sec=10,
        time_limit_sec=12,
        multiplier=1.25,
        description="10 秒片段・12 秒作答・×1.25 倍率",
    ),
    "hard": DifficultySpec(
        id="hard",
        label="困難",
        clip_sec=5,
        time_limit_sec=10,
        multiplier=1.5,
        description="5 秒副歌・10 秒作答・×1.5 倍率",
    ),
}

GENRES: dict[str, GenreSpec] = {
    "all": GenreSpec(
        id="all",
        label="全部混合",
        subtitle="All Genres Mix",
        accent="#00F5D4",
    ),
    "mandopop": GenreSpec(
        id="mandopop",
        label="華語流行",
        subtitle="Mandopop Classics & Hits",
        accent="#FF2E93",
    ),
    "acg_jpop": GenreSpec(
        id="acg_jpop",
        label="日系動漫",
        subtitle="J-POP & Anime Themes",
        accent="#7B61FF",
    ),
    "western": GenreSpec(
        id="western",
        label="歐美流行",
        subtitle="Global Pop & Rock",
        accent="#00BBF9",
    ),
    "kpop": GenreSpec(
        id="kpop",
        label="K-POP",
        subtitle="Korean Pop Anthems",
        accent="#F15BB5",
    ),
    "classic_retro": GenreSpec(
        id="classic_retro",
        label="經典懷舊",
        subtitle="80s–00s Timeless Gold",
        accent="#FFB703",
    ),
    "indie_rock": GenreSpec(
        id="indie_rock",
        label="獨立搖滾",
        subtitle="Indie Bands & Alt Rock",
        accent="#38B000",
    ),
}

MODES: dict[str, ModeSpec] = {
    "classic": ModeSpec(
        id="classic",
        label="經典 10 題",
        description="一局 10 題限時搶答，越快答對＋連擊分數越高",
        total_questions=CLASSIC_TOTAL_QUESTIONS,
    ),
    "survival": ModeSpec(
        id="survival",
        label="無盡生存",
        description="3 顆愛心挑戰極限，答錯或超時扣血直到 Game Over",
        initial_lives=SURVIVAL_INITIAL_LIVES,
    ),
    "guess_artist": ModeSpec(
        id="guess_artist",
        label="猜歌手／樂團",
        description="10 題聽音辨識主唱歌手或樂團，選項不劇透歌名！",
        total_questions=CLASSIC_TOTAL_QUESTIONS,
    ),
}


def get_secret_key() -> bytes:
    """Return HMAC signing key from environment or local dev fallback."""
    secret = os.getenv("QUIZ_SECRET_KEY", "").strip() or DEFAULT_DEV_SECRET
    return secret.encode("utf-8")


def is_custom_secret_configured() -> bool:
    """Indicate whether QUIZ_SECRET_KEY is explicitly configured."""
    return bool(os.getenv("QUIZ_SECRET_KEY", "").strip())
