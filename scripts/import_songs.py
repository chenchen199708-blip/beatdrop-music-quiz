"""CLI tool to import YouTube songs into app/data/songs.json with live oEmbed metadata & embed checks.

Examples:
    # Interactive wizard (recommended)
    python scripts/import_songs.py

    # Direct single song import
    python scripts/import_songs.py --url "https://www.youtube.com/watch?v=dQw4w9WgXcQ" --genre western --title "Never Gonna Give You Up" --artist "Rick Astley" --start 43 --year 1987

    # Batch import from a text file (one YouTube URL per line, optional `| title | artist | start_sec | year`)
    python scripts/import_songs.py --from-file links.txt --genre mandopop
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import GENRES, SONGS_FILE
from app.models import SongRecord
from scripts.validate_songs import check_youtube_embeddable

GENRE_PREFIX: dict[str, str] = {
    "mandopop": "mando",
    "acg_jpop": "acg",
    "western": "west",
    "kpop": "kpop",
    "classic_retro": "retro",
    "indie_rock": "indie",
}

YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def extract_youtube_id(raw: str) -> str | None:
    """Extract an 11-character YouTube video ID from URL or plain ID."""
    text = raw.strip()
    if YT_ID_RE.match(text):
        return text

    parsed = urllib.parse.urlparse(text)
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]

    if host == "youtu.be":
        candidate = parsed.path.strip("/").split("/")[0]
        return candidate if YT_ID_RE.match(candidate) else None

    if host in ("youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com"):
        if parsed.path == "/watch":
            qs = urllib.parse.parse_qs(parsed.query)
            candidate = (qs.get("v") or [""])[0]
            return candidate if YT_ID_RE.match(candidate) else None
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("embed", "shorts", "live", "v"):
            candidate = parts[1]
            return candidate if YT_ID_RE.match(candidate) else None

    return None


def guess_artist_title(yt_title: str) -> tuple[str, str]:
    """Best-effort split of 'Artist - Song Title' YouTube video titles."""
    cleaned = re.sub(r"[\(\[【][^)\]】]*(MV|Official|Audio|Lyric|Video|HD|4K|Live)[^)\]】]*[\)\]】]", "", yt_title, flags=re.IGNORECASE).strip()
    for sep in (" - ", " – ", " — ", "｜", " / "):
        if sep in cleaned:
            left, right = cleaned.split(sep, 1)
            return left.strip(), right.strip()
    return "", cleaned or yt_title


def load_songs(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save_songs(path: Path, songs: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(songs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def next_song_id(existing: list[dict], genre: str) -> str:
    prefix = GENRE_PREFIX.get(genre, genre[:5])
    max_num = 0
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    for item in existing:
        m = pattern.match(str(item.get("id", "")))
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"{prefix}-{max_num + 1:03d}"


def build_song_entry(
    *,
    existing: list[dict],
    url_or_id: str,
    genre: str,
    title: str | None = None,
    artist: str | None = None,
    start_sec: int = 45,
    year: int | None = None,
    skip_online: bool = False,
) -> dict | None:
    yt_id = extract_youtube_id(url_or_id)
    if not yt_id:
        print(f"[跳過] 無法從 '{url_or_id}' 解析有效的 YouTube 影片 ID。")
        return None

    if any(item.get("youtube_id") == yt_id for item in existing):
        print(f"[跳過] YouTube ID '{yt_id}' 已存在於題庫中。")
        return None

    yt_title = ""
    if not skip_online:
        ok, status, yt_title, detail = check_youtube_embeddable(yt_id)
        if not ok:
            print(f"[拒絕] {yt_id} 無法公開嵌入（{status}: {detail}），不寫入題庫。")
            return None
        print(f"[驗證通過] {yt_id} -> {yt_title}")

    guessed_artist, guessed_title = guess_artist_title(yt_title) if yt_title else ("", "")
    final_title = (title or guessed_title or "").strip()
    final_artist = (artist or guessed_artist or "").strip()
    if not final_title or not final_artist:
        print(f"[跳過] 缺少歌名或歌手資訊（{yt_id}），請手動補充。")
        return None

    record = SongRecord(
        id=next_song_id(existing, genre),
        title=final_title,
        artist=final_artist,
        genre=genre,
        youtube_id=yt_id,
        start_sec=start_sec,
        year=year,
        tags=[],
    )
    return record.model_dump()


def interactive_loop(songs: list[dict], path: Path, skip_online: bool) -> None:
    valid_genres = [g for g in GENRES if g != "all"]
    print("=== BeatDrop 互動式加歌工具（輸入 q 結束）===")
    print("可用曲風：", ", ".join(f"{g}({GENRES[g].label})" for g in valid_genres))

    added = 0
    while True:
        raw_url = input("\n貼上 YouTube 連結或 11 碼 ID（輸入 q 離開）：").strip()
        if raw_url.lower() in ("q", "quit", "exit", ""):
            break

        yt_id = extract_youtube_id(raw_url)
        if not yt_id:
            print("無法解析 YouTube ID，請重新輸入。")
            continue

        if any(item.get("youtube_id") == yt_id for item in songs):
            print(f"這首歌 ({yt_id}) 已經在題庫裡囉！")
            continue

        yt_title = ""
        if not skip_online:
            print("正在驗證 YouTube 影片與可嵌入狀態...")
            ok, status, yt_title, detail = check_youtube_embeddable(yt_id)
            if not ok:
                print(f"[無法使用] {status} - {detail}")
                continue
            print(f"[可嵌入] 影片標題：{yt_title}")

        guessed_artist, guessed_title = guess_artist_title(yt_title)

        genre = input(f"曲風代碼 [{'/'.join(valid_genres)}]：").strip()
        if genre not in valid_genres:
            print(f"無效曲風 '{genre}'，取消此筆。")
            continue

        title = input(f"歌名（預設：{guessed_title or '必填'}）：").strip() or guessed_title
        artist = input(f"歌手（預設：{guessed_artist or '必填'}）：").strip() or guessed_artist
        start_raw = input("副歌起始秒數（預設 45）：").strip()
        start_sec = int(start_raw) if start_raw.isdigit() else 45
        year_raw = input("發行年份（選填，可直接按 Enter）：").strip()
        year = int(year_raw) if year_raw.isdigit() else None

        entry = build_song_entry(
            existing=songs,
            url_or_id=yt_id,
            genre=genre,
            title=title,
            artist=artist,
            start_sec=start_sec,
            year=year,
            skip_online=True,  # already verified above
        )
        if entry:
            songs.append(entry)
            save_songs(path, songs)
            added += 1
            print(f"[已加入] {entry['id']} | {entry['artist']} - {entry['title']} (start={entry['start_sec']}s)")

    print(f"\n完成！本次共新增 {added} 首歌曲，題庫總數：{len(songs)} 首。")


def main() -> int:
    valid_genres = [g for g in GENRES if g != "all"]
    parser = argparse.ArgumentParser(description="BeatDrop 題庫匯入工具（支援單首、批次與互動式）")
    parser.add_argument("--file", type=Path, default=SONGS_FILE, help="目標題庫檔路徑")
    parser.add_argument("--url", type=str, help="單首 YouTube 連結或 ID")
    parser.add_argument("--from-file", type=Path, help="批次匯入檔（每行：URL 或 URL | 歌名 | 歌手 | 起始秒 | 年份）")
    parser.add_argument("--genre", choices=valid_genres, help="指定曲風分類")
    parser.add_argument("--title", type=str, help="歌名（單首匯入用）")
    parser.add_argument("--artist", type=str, help="歌手（單首匯入用）")
    parser.add_argument("--start", type=int, default=45, help="起始秒數（預設 45）")
    parser.add_argument("--year", type=int, help="發行年份（選填）")
    parser.add_argument("--skip-online", action="store_true", help="略過線上 oEmbed 與嵌入檢查")
    args = parser.parse_args()

    songs = load_songs(args.file)

    if args.url:
        if not args.genre:
            print("使用 --url 時必須同時指定 --genre。")
            return 1
        entry = build_song_entry(
            existing=songs,
            url_or_id=args.url,
            genre=args.genre,
            title=args.title,
            artist=args.artist,
            start_sec=args.start,
            year=args.year,
            skip_online=args.skip_online,
        )
        if not entry:
            return 1
        songs.append(entry)
        save_songs(args.file, songs)
        print(f"成功寫入：{entry['id']} | {entry['artist']} - {entry['title']}")
        return 0

    if args.from_file:
        if not args.genre:
            print("使用 --from-file 時必須同時指定 --genre。")
            return 1
        if not args.from_file.exists():
            print(f"找不到批次檔：{args.from_file}")
            return 1
        added = 0
        for line in args.from_file.read_text(encoding="utf-8").splitlines():
            clean = line.strip()
            if not clean or clean.startswith("#"):
                continue
            parts = [p.strip() for p in clean.split("|")]
            url_or_id = parts[0]
            title = parts[1] if len(parts) > 1 and parts[1] else None
            artist = parts[2] if len(parts) > 2 and parts[2] else None
            start_sec = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else args.start
            year = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else None
            entry = build_song_entry(
                existing=songs,
                url_or_id=url_or_id,
                genre=args.genre,
                title=title,
                artist=artist,
                start_sec=start_sec,
                year=year,
                skip_online=args.skip_online,
            )
            if entry:
                songs.append(entry)
                added += 1
        save_songs(args.file, songs)
        print(f"批次匯入完成：新增 {added} 首，目前總曲目：{len(songs)} 首。")
        return 0

    interactive_loop(songs, args.file, skip_online=args.skip_online)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
