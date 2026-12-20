"""FastAPI routes for BeatDrop Music Quiz."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.config import DIFFICULTIES, GENRES, MODES, is_custom_secret_configured
from app.models import (
    AnswerRequest,
    AnswerResponse,
    DifficultyMeta,
    GenreMeta,
    HealthResponse,
    MetaResponse,
    ModeMeta,
    QuestionRequest,
    QuestionResponse,
    SongReveal,
)
from app.repository import CatalogError, SongRepository, get_repository
from app.scoring import calculate_score
from app.token import InvalidRoundTokenError, create_round_token, verify_round_token

router = APIRouter(prefix="/api", tags=["quiz"])


@router.get("/health", response_model=HealthResponse)
def health_check(repo: SongRepository = Depends(get_repository)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        song_count=repo.total_count,
        genres=repo.genre_counts(),
        custom_secret_configured=is_custom_secret_configured(),
    )


@router.get("/meta", response_model=MetaResponse)
def get_meta(repo: SongRepository = Depends(get_repository)) -> MetaResponse:
    counts = repo.genre_counts()
    genres = [
        GenreMeta(
            id=spec.id,
            label=spec.label,
            subtitle=spec.subtitle,
            accent=spec.accent,
            song_count=counts.get(spec.id, 0),
        )
        for spec in GENRES.values()
    ]
    difficulties = [
        DifficultyMeta(
            id=spec.id,
            label=spec.label,
            clip_sec=spec.clip_sec,
            time_limit_sec=spec.time_limit_sec,
            multiplier=spec.multiplier,
            description=spec.description,
        )
        for spec in DIFFICULTIES.values()
    ]
    modes = [
        ModeMeta(
            id=spec.id,
            label=spec.label,
            description=spec.description,
            total_questions=spec.total_questions,
            initial_lives=spec.initial_lives,
        )
        for spec in MODES.values()
    ]
    return MetaResponse(
        total_songs=repo.total_count,
        genres=genres,
        artists=repo.featured_artists(),
        difficulties=difficulties,
        modes=modes,
    )


@router.post("/question", response_model=QuestionResponse)
def create_question(
    req: QuestionRequest,
    repo: SongRepository = Depends(get_repository),
) -> QuestionResponse:
    artist_filter = req.artist.strip() if req.artist else None
    if artist_filter:
        if not repo.has_artist(artist_filter):
            raise HTTPException(status_code=400, detail=f"找不到指定的歌手／樂團：{artist_filter}")
    elif req.genre not in GENRES:
        raise HTTPException(status_code=400, detail=f"不支援的曲風分類：{req.genre}")

    diff_spec = DIFFICULTIES[req.difficulty]
    try:
        song, options, correct_option_id, cycle_reset = repo.pick_question(
            genre=req.genre,
            artist=artist_filter,
            quiz_type=req.quiz_type,
            exclude_ids=req.exclude_ids,
        )
    except CatalogError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    round_token = create_round_token(
        song_id=song.id,
        correct_option_id=correct_option_id,
        difficulty=diff_spec.id,
        time_limit_sec=diff_spec.time_limit_sec,
    )
    genre_spec = GENRES.get(song.genre)

    return QuestionResponse(
        song_ref=song.id,
        genre=song.genre,
        genre_label=genre_spec.label if genre_spec else song.genre,
        artist_filter=artist_filter,
        quiz_type=req.quiz_type,
        youtube_id=song.youtube_id,
        start_sec=song.start_sec,
        clip_sec=diff_spec.clip_sec,
        time_limit_sec=diff_spec.time_limit_sec,
        difficulty=req.difficulty,
        options=options,
        round_token=round_token,
        cycle_reset=cycle_reset,
    )


@router.post("/answer", response_model=AnswerResponse)
def submit_answer(
    req: AnswerRequest,
    repo: SongRepository = Depends(get_repository),
) -> AnswerResponse:
    try:
        payload = verify_round_token(req.round_token)
    except InvalidRoundTokenError as exc:
        raise HTTPException(status_code=400, detail=f"無效或已過期的題目驗證碼：{exc}") from exc

    song = repo.get_by_id(payload.song_id)
    if song is None:
        raise HTTPException(status_code=404, detail="找不到對應的歌曲資料。")

    timed_out = req.selected_option_id is None
    is_correct = (not timed_out) and (req.selected_option_id == payload.correct_option_id)

    breakdown, new_streak = calculate_score(
        is_correct=is_correct,
        elapsed_ms=req.elapsed_ms,
        time_limit_sec=payload.time_limit_sec,
        current_streak=req.current_streak,
        difficulty=payload.difficulty,
    )

    genre_spec = GENRES.get(song.genre)
    reveal = SongReveal(
        id=song.id,
        title=song.title,
        artist=song.artist,
        genre=song.genre,
        genre_label=genre_spec.label if genre_spec else song.genre,
        youtube_id=song.youtube_id,
        youtube_url=f"https://www.youtube.com/watch?v={song.youtube_id}&t={song.start_sec}s",
        start_sec=song.start_sec,
        year=song.year,
    )

    return AnswerResponse(
        is_correct=is_correct,
        timed_out=timed_out,
        correct_option_id=payload.correct_option_id,  # type: ignore[arg-type]
        selected_option_id=req.selected_option_id,
        points_earned=breakdown.total,
        new_streak=new_streak,
        breakdown=breakdown,
        song=reveal,
    )
