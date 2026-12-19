"""Validate app/data/songs.json schema, uniqueness, and optional live YouTube embeddability.

Usage:
    python scripts/validate_songs.py
    python scripts/validate_songs.py --check-online
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import GENRES, SONGS_FILE
from app.models import SongRecord

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@dataclass
class OnlineCheckResult:
    song: SongRecord
    ok: bool
    status: str
    yt_title: str = ""
    detail: str = ""


def check_youtube_embeddable(
    youtube_id: str,
    timeout: float = 10.0,
    deep_watch: bool = False,
) -> tuple[bool, str, str, str]:
    """Check YouTube oEmbed availability (and optional watch-page age-gate/embed status)."""
    watch_url = f"https://www.youtube.com/watch?v={youtube_id}"
    oembed_url = (
        "https://www.youtube.com/oembed?"
        + urllib.parse.urlencode({"url": watch_url, "format": "json"})
    )

    yt_title = ""
    try:
        req = urllib.request.Request(oembed_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False, "OEMBED_HTTP_ERR", "", f"HTTP {resp.status}"
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            yt_title = str(data.get("title", "")).strip()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, "EMBED_BLOCKED", "", f"oEmbed HTTP {exc.code} (禁止嵌入)"
        if exc.code in (400, 404):
            return False, "NOT_FOUND", "", f"oEmbed HTTP {exc.code} (影片不存在或已設私人)"
        return False, "HTTP_ERROR", "", f"oEmbed HTTP {exc.code}"
    except Exception as exc:
        return False, "NETWORK_ERROR", "", str(exc)

    if not deep_watch:
        return True, "OK", yt_title, ""

    # Optional secondary check (recommended only for small batches to avoid YouTube watch 429)
    try:
        req2 = urllib.request.Request(
            watch_url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        with urllib.request.urlopen(req2, timeout=timeout) as resp2:
            html = resp2.read().decode("utf-8", errors="replace")
            status_match = re.search(r'"playabilityStatus":\{"status":"([A-Z_]+)"', html)
            if status_match and status_match.group(1) != "OK":
                return False, status_match.group(1), yt_title, f"播放狀態異常：{status_match.group(1)}（可能年齡限制或地區封鎖）"

            embed_match = re.search(r'"playableInEmbed":(true|false)', html)
            if embed_match and embed_match.group(1) == "false":
                return False, "EMBED_BLOCKED", yt_title, "影片擁有者停用外部網站嵌入 (playableInEmbed=false)"
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            return True, "OK_OEMBED_ONLY", yt_title, "oEmbed 通過（watch 限流略過）"
        return True, "OK_OEMBED_ONLY", yt_title, f"oEmbed 通過（watch HTTP {exc.code}）"
    except Exception:
        return True, "OK_OEMBED_ONLY", yt_title, "oEmbed 通過（播放狀態略過）"

    return True, "OK", yt_title, ""


def validate_offline(path: Path) -> tuple[list[SongRecord], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if not path.exists():
        return [], [f"找不到題庫檔案：{path}"], []

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [], [f"JSON 格式錯誤：{exc}"], []

    if not isinstance(raw, list):
        return [], ["songs.json 最外層必須是陣列 (list)。"], []

    valid_genres = {g for g in GENRES if g != "all"}
    songs: list[SongRecord] = []
    seen_ids: set[str] = set()
    seen_yt: set[str] = set()
    genre_counts: dict[str, int] = {g: 0 for g in valid_genres}

    for idx, item in enumerate(raw):
        try:
            song = SongRecord.model_validate(item)
        except Exception as exc:
            errors.append(f"第 {idx + 1} 筆資料格式錯誤：{exc}")
            continue

        if song.id in seen_ids:
            errors.append(f"重複的歌曲 ID：{song.id}")
        seen_ids.add(song.id)

        if song.youtube_id in seen_yt:
            errors.append(f"重複的 YouTube ID：{song.youtube_id}（{song.id}）")
        seen_yt.add(song.youtube_id)

        if song.genre not in valid_genres:
            errors.append(f"未知的曲風分類 '{song.genre}'（{song.id}），可用：{sorted(valid_genres)}")
        else:
            genre_counts[song.genre] += 1

        songs.append(song)

    for genre_id, count in genre_counts.items():
        if count < 4:
            errors.append(f"曲風 '{genre_id}' 僅有 {count} 首，至少需要 4 首才能組成四選一。")
        elif count < 10:
            warnings.append(f"曲風 '{genre_id}' 目前有 {count} 首，建議至少 10 首以確保經典模式不重複。")

    return songs, errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description="檢查 BeatDrop 音樂題庫（app/data/songs.json）完整性與 YouTube 嵌入狀態")
    parser.add_argument(
        "--file",
        type=Path,
        default=SONGS_FILE,
        help="題庫 JSON 檔案路徑（預設 app/data/songs.json）",
    )
    parser.add_argument(
        "--check-online",
        action="store_true",
        help="透過官方 YouTube oEmbed 連線檢查每首影片是否存在且允許嵌入",
    )
    parser.add_argument(
        "--deep-watch",
        action="store_true",
        help="額外抓取 watch 頁檢查年齡限制（僅建議小批曲目使用，避免觸發限流）",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=6,
        help="線上檢查的併發執行緒數量（預設 6）",
    )
    args = parser.parse_args()

    songs, errors, warnings = validate_offline(args.file)

    print(f"=== BeatDrop 題庫檢查：{args.file} ===")
    print(f"載入曲目數：{len(songs)}")

    genre_summary: dict[str, int] = {}
    for song in songs:
        genre_summary[song.genre] = genre_summary.get(song.genre, 0) + 1
    for genre_id, count in sorted(genre_summary.items()):
        label = GENRES[genre_id].label if genre_id in GENRES else genre_id
        print(f"  - {genre_id} ({label}): {count} 首")

    for w in warnings:
        print(f"[警告] {w}")

    if errors:
        print("\n[失敗] 離線結構檢查未通過：")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("[通過] 離線結構與去重檢查全數通過！")

    if not args.check_online:
        return 0

    print(f"\n開始線上檢查 {len(songs)} 首 YouTube 影片狀態（併發={args.workers}）...")
    results: list[OnlineCheckResult] = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        future_map = {
            pool.submit(check_youtube_embeddable, song.youtube_id, 10.0, args.deep_watch): song
            for song in songs
        }
        for fut in as_completed(future_map):
            song = future_map[fut]
            ok, status, yt_title, detail = fut.result()
            results.append(OnlineCheckResult(song=song, ok=ok, status=status, yt_title=yt_title, detail=detail))

    results.sort(key=lambda r: r.song.id)
    failed = [r for r in results if not r.ok]

    for r in results:
        if r.ok and len(results) > 80:
            continue
        mark = "OK  " if r.ok else "FAIL"
        title_preview = f" | YT: {r.yt_title}" if r.yt_title else ""
        extra = f" ({r.detail})" if r.detail else ""
        print(f"  [{mark}] {r.song.id:<12} {r.song.youtube_id} | {r.song.artist} - {r.song.title}{title_preview}{extra}")

    print(f"\n線上檢查完成：通過 {len(results) - len(failed)} / {len(results)} 首")
    if failed:
        print(f"[失敗] 有 {len(failed)} 首影片無法公開嵌入，請替換或移除上述 FAIL 項目。")
        return 2

    print("[通過] 所有曲目皆可公開嵌入播放！")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
