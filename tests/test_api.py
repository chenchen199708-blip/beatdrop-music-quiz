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


def test_easy_mode_full_flow_and_scoring() -> None:
    meta = client.get("/api/meta").json()
    easy_spec = next(d for d in meta["difficulties"] if d["id"] == "easy")
    assert easy_spec["clip_sec"] == 15
    assert easy_spec["time_limit_sec"] == 15
    assert easy_spec["multiplier"] == 1.0

    # Simulate a 10-question Classic Easy run without duplicate songs
    exclude_ids: list[str] = []
    last_question = None
    for _ in range(10):
        q_resp = client.post(
            "/api/question",
            json={"genre": "all", "difficulty": "easy", "exclude_ids": exclude_ids},
        )
        assert q_resp.status_code == 200
        q = q_resp.json()
        assert q["difficulty"] == "easy"
        assert q["clip_sec"] == 15
        assert q["time_limit_sec"] == 15
        assert q["song_ref"] not in exclude_ids
        assert len(q["options"]) == 4
        assert len({o["title"].strip().lower() for o in q["options"]}) == 4
        exclude_ids.append(q["song_ref"])
        last_question = q

    assert last_question is not None
    payload = verify_round_token(last_question["round_token"])
    assert payload.difficulty == "easy"
    assert payload.time_limit_sec == 15

    # Fast correct answer (3s / 15s -> 80% remaining -> 400 speed bonus, streak 0 -> 1)
    ans_fast = client.post(
        "/api/answer",
        json={
            "round_token": last_question["round_token"],
            "selected_option_id": payload.correct_option_id,
            "elapsed_ms": 3000,
            "current_streak": 0,
        },
    ).json()
    assert ans_fast["is_correct"] is True
    assert ans_fast["timed_out"] is False
    assert ans_fast["new_streak"] == 1
    assert ans_fast["breakdown"] == {
        "base": 500,
        "speed_bonus": 400,
        "combo_bonus": 0,
        "multiplier": 1.0,
        "total": 900,
    }
    assert ans_fast["points_earned"] == 900

    # Combo cap at 500 + boundary elapsed_ms = 15000 (0 speed bonus)
    ans_combo_boundary = client.post(
        "/api/answer",
        json={
            "round_token": last_question["round_token"],
            "selected_option_id": payload.correct_option_id,
            "elapsed_ms": 15000,
            "current_streak": 7,
        },
    ).json()
    assert ans_combo_boundary["is_correct"] is True
    assert ans_combo_boundary["new_streak"] == 8
    assert ans_combo_boundary["breakdown"] == {
        "base": 500,
        "speed_bonus": 0,
        "combo_bonus": 500,
        "multiplier": 1.0,
        "total": 1000,
    }

    # Timeout in Easy mode
    ans_timeout = client.post(
        "/api/answer",
        json={
            "round_token": last_question["round_token"],
            "selected_option_id": None,
            "elapsed_ms": 15000,
            "current_streak": 3,
        },
    ).json()
    assert ans_timeout["is_correct"] is False
    assert ans_timeout["timed_out"] is True
    assert ans_timeout["points_earned"] == 0
    assert ans_timeout["new_streak"] == 0


def test_featured_artists_and_showcase_quiz() -> None:
    meta = client.get("/api/meta").json()
    artists = meta["artists"]
    assert len(artists) >= 15

    artist_map = {a["id"]: a for a in artists}
    for marquee in ("五月天 Mayday", "周杰倫 Jay Chou", "BTS", "BABYMONSTER"):
        assert marquee in artist_map, f"Missing marquee artist: {marquee}"
        assert artist_map[marquee]["song_count"] >= 15
        assert artist_map[marquee]["is_marquee"] is True

    # Verify Artist Showcase draws 10 unique songs and all 4 options belong to that same artist
    for target_artist in ("五月天 Mayday", "周杰倫 Jay Chou", "BTS", "BABYMONSTER"):
        exclude_ids: list[str] = []
        for _ in range(10):
            resp = client.post(
                "/api/question",
                json={
                    "genre": "all",
                    "artist": target_artist,
                    "quiz_type": "song",
                    "difficulty": "normal",
                    "exclude_ids": exclude_ids,
                },
            )
            assert resp.status_code == 200
            q = resp.json()
            assert q["artist_filter"] == target_artist
            assert q["quiz_type"] == "song"
            assert q["song_ref"] not in exclude_ids
            assert len(q["options"]) == 4
            assert len({o["title"].strip().lower() for o in q["options"]}) == 4
            assert all(o["artist"] == target_artist for o in q["options"])
            exclude_ids.append(q["song_ref"])

    # Verify artist showcase endless cycle reset
    repo = get_repository()
    bm_ids = [s.id for s in repo._by_artist["BABYMONSTER"]]  # noqa: SLF001
    reset_resp = client.post(
        "/api/question",
        json={
            "genre": "all",
            "artist": "BABYMONSTER",
            "quiz_type": "song",
            "difficulty": "hard",
            "exclude_ids": bm_ids,
        },
    )
    assert reset_resp.status_code == 200
    assert reset_resp.json()["cycle_reset"] is True


def test_guess_artist_mode_and_error_guards() -> None:
    repo = get_repository()
    for genre_id in ("all", "mandopop", "kpop", "acg_jpop", "western", "indie_rock"):
        resp = client.post(
            "/api/question",
            json={
                "genre": genre_id,
                "quiz_type": "artist",
                "difficulty": "normal",
                "exclude_ids": [],
            },
        )
        assert resp.status_code == 200
        q = resp.json()
        assert q["quiz_type"] == "artist"
        assert q["artist_filter"] is None
        assert len(q["options"]) == 4
        # All 4 options must be distinct artists (stored in option.title), with genre label in option.artist
        option_artists = [o["title"].strip().lower() for o in q["options"]]
        assert len(set(option_artists)) == 4

        payload = verify_round_token(q["round_token"])
        song = repo.get_by_id(payload.song_id)
        assert song is not None
        correct_opt = next(o for o in q["options"] if o["id"] == payload.correct_option_id)
        assert correct_opt["title"] == song.artist
        # Ensure song title is NOT leaked in the artist subtitle
        assert song.title.strip().lower() not in correct_opt["artist"].strip().lower()

        ans = client.post(
            "/api/answer",
            json={
                "round_token": q["round_token"],
                "selected_option_id": payload.correct_option_id,
                "elapsed_ms": 2500,
                "current_streak": 1,
            },
        )
        assert ans.status_code == 200
        ans_data = ans.json()
        assert ans_data["is_correct"] is True
        assert ans_data["song"]["artist"] == song.artist
        assert ans_data["song"]["title"] == song.title

    # Unknown artist -> 400
    bad_artist = client.post(
        "/api/question",
        json={"genre": "all", "artist": "NonExistentBandXYZ", "difficulty": "easy"},
    )
    assert bad_artist.status_code == 400

    # Artist showcase + guess_artist quiz_type -> 422
    incompatible = client.post(
        "/api/question",
        json={"genre": "all", "artist": "BTS", "quiz_type": "artist", "difficulty": "easy"},
    )
    assert incompatible.status_code == 422


def test_index_html_served() -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "BeatDrop" in resp.text
