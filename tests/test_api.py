"""Automated API, token, scoring, and smart-distractor tests for BeatDrop."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.config import DIFFICULTIES, GENRES
from app.repository import get_repository
from app.token import create_round_token, verify_round_token
from main import app

client = TestClient(app)


def test_health_and_meta() -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    health_data = health.json()
    assert health_data["status"] == "ok"
    assert health_data["song_count"] >= 32

    meta = client.get("/api/meta")
    assert meta.status_code == 200
    meta_data = meta.json()
    assert meta_data["app_name"] == "BeatDrop"
    assert meta_data["total_songs"] == health_data["song_count"]
    assert {g["id"] for g in meta_data["genres"]} == set(GENRES.keys())
    assert {d["id"] for d in meta_data["difficulties"]} == set(DIFFICULTIES.keys())


def test_question_uses_same_genre_distractors() -> None:
    repo = get_repository()
    for genre_id in ("mandopop", "acg_jpop", "western", "kpop", "classic_retro", "indie_rock"):
        resp = client.post(
            "/api/question",
            json={"genre": genre_id, "difficulty": "normal", "exclude_ids": []},
        )
        assert resp.status_code == 200
        q = resp.json()
        assert q["genre"] == genre_id
        assert len(q["options"]) == 4
        assert len({o["title"] for o in q["options"]}) == 4

        # Verify all 4 options belong to the same genre
        same_genre_titles = {
            song.title
            for song in repo._by_genre[genre_id]  # noqa: SLF001
        }
        for option in q["options"]:
            assert option["title"] in same_genre_titles


def test_question_respects_exclude_and_cycles_cleanly() -> None:
    repo = get_repository()
    mando_ids = [s.id for s in repo._by_genre["mandopop"]]  # noqa: SLF001

    # Exclude all except one
    partial_exclude = mando_ids[:-1]
    resp = client.post(
        "/api/question",
        json={"genre": "mandopop", "difficulty": "easy", "exclude_ids": partial_exclude},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["song_ref"] == mando_ids[-1]
    assert data["cycle_reset"] is False

    # Exclude all -> should gracefully reset cycle for endless survival
    resp_full = client.post(
        "/api/question",
        json={"genre": "mandopop", "difficulty": "easy", "exclude_ids": mando_ids},
    )
    assert resp_full.status_code == 200
    data_full = resp_full.json()
    assert data_full["cycle_reset"] is True
    assert data_full["song_ref"] in mando_ids


def test_answer_correct_wrong_and_timeout_scoring() -> None:
    q_resp = client.post(
        "/api/question",
        json={"genre": "all", "difficulty": "hard", "exclude_ids": []},
    )
    assert q_resp.status_code == 200
    q = q_resp.json()
    payload = verify_round_token(q["round_token"])

    # Correct fast answer with existing streak = 2 (new streak = 3 -> +200 combo)
    ans_ok = client.post(
        "/api/answer",
        json={
            "round_token": q["round_token"],
            "selected_option_id": payload.correct_option_id,
            "elapsed_ms": 2000,
            "current_streak": 2,
        },
    )
    assert ans_ok.status_code == 200
    ok_data = ans_ok.json()
    assert ok_data["is_correct"] is True
    assert ok_data["timed_out"] is False
    assert ok_data["new_streak"] == 3
    assert ok_data["breakdown"]["base"] == 500
    assert ok_data["breakdown"]["speed_bonus"] == 400  # 8s / 10s * 500
    assert ok_data["breakdown"]["combo_bonus"] == 200
    assert ok_data["breakdown"]["multiplier"] == 1.5
    assert ok_data["points_earned"] == round((500 + 400 + 200) * 1.5)
    assert ok_data["song"]["youtube_id"] == q["youtube_id"]

    # Wrong answer resets streak & gives 0 points
    wrong_opt = next(opt["id"] for opt in q["options"] if opt["id"] != payload.correct_option_id)
    ans_wrong = client.post(
        "/api/answer",
        json={
            "round_token": q["round_token"],
            "selected_option_id": wrong_opt,
            "elapsed_ms": 3000,
            "current_streak": 5,
        },
    )
    assert ans_wrong.status_code == 200
    wrong_data = ans_wrong.json()
    assert wrong_data["is_correct"] is False
    assert wrong_data["timed_out"] is False
    assert wrong_data["new_streak"] == 0
    assert wrong_data["points_earned"] == 0

    # Timeout answer
    ans_timeout = client.post(
        "/api/answer",
        json={
            "round_token": q["round_token"],
            "selected_option_id": None,
            "elapsed_ms": 10000,
            "current_streak": 4,
        },
    )
    assert ans_timeout.status_code == 200
    timeout_data = ans_timeout.json()
    assert timeout_data["is_correct"] is False
    assert timeout_data["timed_out"] is True
    assert timeout_data["points_earned"] == 0
    assert timeout_data["new_streak"] == 0


def test_tampered_and_expired_tokens_rejected() -> None:
    q_resp = client.post(
        "/api/question",
        json={"genre": "all", "difficulty": "normal", "exclude_ids": []},
    )
    token = q_resp.json()["round_token"]
    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")

    resp_tampered = client.post(
        "/api/answer",
        json={
            "round_token": tampered,
            "selected_option_id": "a",
            "elapsed_ms": 1000,
            "current_streak": 0,
        },
    )
    assert resp_tampered.status_code == 400

    expired_token = create_round_token(
        song_id="mando-001",
        correct_option_id="a",
        difficulty="normal",
        time_limit_sec=12,
        now=int(time.time()) - 3600,
    )
    resp_expired = client.post(
        "/api/answer",
        json={
            "round_token": expired_token,
            "selected_option_id": "a",
            "elapsed_ms": 1000,
            "current_streak": 0,
        },
    )
    assert resp_expired.status_code == 400


def test_index_html_served() -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "BeatDrop" in resp.text
