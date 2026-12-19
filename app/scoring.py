"""Scoring rules for BeatDrop Music Quiz."""

from __future__ import annotations

from app.config import DIFFICULTIES
from app.models import ScoreBreakdown

BASE_POINTS = 500
MAX_SPEED_BONUS = 500
COMBO_STEP = 100
MAX_COMBO_BONUS = 500


def calculate_score(
    *,
    is_correct: bool,
    elapsed_ms: int,
    time_limit_sec: int,
    current_streak: int,
    difficulty: str,
) -> tuple[ScoreBreakdown, int]:
    """Return (ScoreBreakdown, new_streak) for a submitted answer."""
    diff_spec = DIFFICULTIES.get(difficulty, DIFFICULTIES["normal"])
    multiplier = diff_spec.multiplier

    if not is_correct:
        return (
            ScoreBreakdown(
                base=0,
                speed_bonus=0,
                combo_bonus=0,
                multiplier=multiplier,
                total=0,
            ),
            0,
        )

    limit_ms = max(1000, time_limit_sec * 1000)
    clamped_elapsed = max(0, min(elapsed_ms, limit_ms))
    remaining_ratio = max(0.0, 1.0 - (clamped_elapsed / limit_ms))

    speed_bonus = round(MAX_SPEED_BONUS * remaining_ratio)
    new_streak = max(0, current_streak) + 1
    combo_bonus = min(MAX_COMBO_BONUS, max(0, new_streak - 1) * COMBO_STEP)
    total = round((BASE_POINTS + speed_bonus + combo_bonus) * multiplier)

    return (
        ScoreBreakdown(
            base=BASE_POINTS,
            speed_bonus=speed_bonus,
            combo_bonus=combo_bonus,
            multiplier=multiplier,
            total=total,
        ),
        new_streak,
    )
