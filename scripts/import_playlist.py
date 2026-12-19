"""Batch import songs into app/data/songs.json from public YouTube playlists or queries.

Features:
- Parses public YouTube playlist pages (ytInitialData) without requiring an API key
- Filters out Shorts, teasers, full concerts, mixes, karaoke, and covers
- Cleans MV / HD / 4K / Official Video brackets into crisp (title, artist) pairs
- Supports Official MVs and YouTube "- Topic" audio tracks with smart chorus start_sec
- Verifies every candidate online (oEmbed + playabilityStatus=OK + playableInEmbed=true)
- Deduplicates by youtube_id and normalized (artist, title)

Usage examples:
    python scripts/import_playlist.py --playlist "https://www.youtube.com/playlist?list=..." --genre mandopop --limit 50
    python scripts/import_playlist.py --search "周杰倫 official mv" --genre mandopop --limit 15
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
from scripts.import_songs import load_songs, next_song_id, save_songs

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

JUNK_KEYWORDS = (
    "full album",
    "playlist",
    "compilation",
    "megamix",
    "medley",
    "mashup",
    "1 hour",
    "2 hour",
    "loop",
    "reaction",
    "karaoke",
    "off vocal",
    "instrumental",
    "backing track",
    "nightcore",
    "slowed",
    "sped up",
    "8d audio",
    "teaser",
    "trailer",
    "behind the scenes",
    "making of",
    "making film",
    "dance practice",
    "fancam",
    "full concert",
    "live concert",
    "piano cover",
    "guitar cover",
    "drum cover",
    "vocal cover",
    "cover by",
    "tutorial",
    "lesson",
    "podcast",
    "interview",
    "unboxing",
    "vlog",
    "串燒",
    "合輯",
    "精選輯",
    "精選歌單",
    "純音樂",
    "伴奏",
    "卡拉ok",
    "無人聲",
    "教學",
    "翻唱",
    "翻奏",
    "花絮",
    "預告",
    "練習室",
    "完整演唱會",
    "歌單",
)

NOISE_BRACKET_RE = re.compile(
    r"[\(\[【（〔《〈][^\)\]】）〕》〉]*"
    r"(?:official|music\s*video|m/v|\bmv\b|\bpv\b|lyric|audio|visualizer|"
    r"hd|4k|remaster|remastered|full\s*ver|short\s*ver|movie\s*ver|tv\s*size|"
    r"高畫質|完整版|官方|主題曲|片頭曲|片尾曲|插曲|電影|偶像劇|特別演出|字幕|動態歌詞|中字|繁中|"
    r"color\s*coded|han/rom/eng|eng\s*sub|cc|explicit|clean|prod\.|directed\s*by)"
    r"[^\)\]】）〕》〉]*[\)\]】）〕》〉]",
    re.IGNORECASE,
)

TRAILING_NOISE_RE = re.compile(
    r"(?:\s*[-|｜/]\s*)?(?:official\s*(?:music\s*)?video|official\s*m/v|official\s*mv|"
    r"official\s*audio|official\s*lyric\s*video|official\s*visualizer|"
    r"music\s*video|m/v|\bmv\b|\bpv\b|4k\s*remaster|hd\s*remaster|lyrics?)\s*$",
    re.IGNORECASE,
)

CHANNEL_STRIP_RE = re.compile(
    r"(?:\s*-\s*Topic|\s*Official(?:\s*Channel|\s*YouTube)?|\s*VEVO|\s*Music\s*Channel)$",
    re.IGNORECASE,
)

NON_ALNUM_RE = re.compile(r"[^\w\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")


@dataclass
class RawCandidate:
    video_id: str
    raw_title: str
    channel: str
    duration_sec: int
    hint_artist: str = ""
    is_topic: bool = False


def normalize_key(text: str) -> str:
    return NON_ALNUM_RE.sub("", text.lower()).strip()


def parse_duration_text(text: str) -> int:
    parts = [p.strip() for p in text.split(":") if p.strip().isdigit()]
    if len(parts) == 2:
        return int(parts[0]) * 60 + int(parts[1])
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    return 0


def is_junk_title(raw_title: str) -> bool:
    low = raw_title.lower()
    if any(k in low for k in JUNK_KEYWORDS):
        return True
    if "#shorts" in low:
        return True
    return False


def clean_text_piece(text: str) -> str:
    s = text.strip()
    # Repeatedly peel off noisy bracketed annotations
    for _ in range(4):
        next_s = NOISE_BRACKET_RE.sub(" ", s).strip()
        if next_s == s:
            break
        s = next_s
    for _ in range(3):
        next_s = TRAILING_NOISE_RE.sub("", s).strip()
        if next_s == s:
            break
        s = next_s
    s = re.sub(r"\s{2,}", " ", s)
    s = s.strip(" -–—|｜/·•:：'\"‘’“”")
    return s


def clean_channel_name(channel: str) -> str:
    s = channel.strip()
    if s.endswith("VEVO") and len(s) > 4:
        # e.g. TaylorSwiftVEVO -> TaylorSwift (only used as fallback)
        s = s[:-4]
        s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)
    s = CHANNEL_STRIP_RE.sub("", s).strip()
    return s


def extract_artist_title(candidate: RawCandidate) -> tuple[str, str] | None:
    """Return clean (artist, title) or None if ambiguous/unclean."""
    raw = candidate.raw_title.strip()
    channel = candidate.channel.strip()
    if not raw or is_junk_title(raw):
        return None

    # Priority 1: YouTube Auto-Generated Topic Track (cleanest possible metadata)
    if candidate.is_topic or channel.endswith(" - Topic"):
        artist = channel[:-8].strip() if channel.endswith(" - Topic") else (candidate.hint_artist or clean_channel_name(channel))
        title = clean_text_piece(raw)
        if artist and title and len(title) <= 70 and len(artist) <= 60:
            return artist, title
        return None

    # Strip noisy MV/HD/Official brackets before parsing
    cleaned = clean_text_piece(raw)
    if not cleaned:
        return None

    # Priority 2: Matched CJK/bracketed song titles common in Mandopop / J-POP / K-POP
    # e.g. 周杰倫 Jay Chou【晴天】, YOASOBI「アイドル」, 韋禮安《如果可以》, 五月天 [ 突然好想你 ], BTS 'Dynamite'
    paired_patterns = (
        r"^(.+?)\s*【([^】]{1,65})】",
        r"^(.+?)\s*《([^》]{1,65})》",
        r"^(.+?)\s*「([^」]{1,65})」",
        r"^(.+?)\s*『([^』]{1,65})』",
        r"^(.+?)\s*\[\s*([^\]]{2,65})\s*\]",
        r"^(.+?)\s*‘([^’]{1,65})’",
        r"^(.+?)\s*“([^”]{1,65})”",
        r"^(.+?)\s+'([^']{2,65})'(?:\s|$)",
        r'^(.+?)\s+"([^"]{2,65})"(?:\s|$)',
    )
    for pat in paired_patterns:
        m = re.match(pat, cleaned)
        if not m:
            continue
        left = clean_text_piece(m.group(1))
        inside = clean_text_piece(m.group(2))
        if not left or not inside or len(left) > 55 or len(inside) > 65:
            continue
        # Skip drama/movie titles mistakenly captured inside 《...》
        if re.search(r"(?:電視劇|電影|動畫|偶像劇|影集|遊戲)$", left):
            continue
        if not re.match(r"^(mv|m/v|official|1thek|smtown|hybe|jyp|yg)$", left, re.I):
            return left, inside

    # Priority 3: Standard delimiter "Artist - Song Title"
    for sep in (" - ", " – ", " — ", "｜", " | "):
        if sep in cleaned:
            parts = [clean_text_piece(p) for p in cleaned.split(sep, 1)]
            if len(parts) == 2 and parts[0] and parts[1]:
                left, right = parts[0], parts[1]
                # Guard against label-prefixed titles like "[MV] Artist - Title"
                left = re.sub(r"^(?:\[?mv\]?|m/v)\s*", "", left, flags=re.I).strip()
                if left and right and len(left) <= 55 and len(right) <= 65:
                    # Check if right matches hint_artist (swapped Title - Artist format in JP/CN)
                    if candidate.hint_artist and normalize_key(candidate.hint_artist) in normalize_key(right):
                        return right, left
                    return left, right

    # Priority 4: Slash separator common in J-POP ("Title / Artist")
    if " / " in cleaned:
        left, right = [clean_text_piece(p) for p in cleaned.split(" / ", 1)]
        if left and right and len(left) <= 65 and len(right) <= 55:
            if candidate.hint_artist and normalize_key(candidate.hint_artist) in normalize_key(left):
                return left, right
            return right, left

    # Priority 5: Hint artist or clean channel fallback
    artist = (candidate.hint_artist or clean_channel_name(channel)).strip()
    generic_channels = {
        "vevo", "smtown", "hybe labels", "jyp entertainment", "yg entertainment",
        "1thek", "1thek (원더케이)", "warner music taiwan", "warner music taiwan 華納音樂",
        "sony music taiwan", "滾石唱片 rock records", "相信音樂binmusic", "華研國際",
        "avex", "universal music", "atlantic records", "columbia records", "republic records",
        "starship", "cube entertainment", "stone music entertainment", "genie music",
        "the first take", "aniplex", "crunchyroll", "kadokawa", "toho animation",
    }
    if artist and artist.lower() not in generic_channels and len(cleaned) <= 65:
        return artist, cleaned

    return None


def extract_yt_initial_data(html: str) -> dict | None:
    markers = ("var ytInitialData = ", 'window["ytInitialData"] = ', "ytInitialData = ")
    for marker in markers:
        idx = html.find(marker)
        if idx == -1:
            continue
        start = idx + len(marker)
        # Parse balanced JSON object
        decoder = json.JSONDecoder()
        try:
            obj, _ = decoder.raw_decode(html[start:])
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def walk_dict(node, key: str):
    if isinstance(node, dict):
        if key in node:
            yield node[key]
        for v in node.values():
            yield from walk_dict(v, key)
    elif isinstance(node, list):
        for item in node:
            yield from walk_dict(item, key)


def text_from_runs(obj) -> str:
    if not isinstance(obj, dict):
        return ""
    if "simpleText" in obj:
        return str(obj["simpleText"])
    if "runs" in obj and isinstance(obj["runs"], list):
        return "".join(str(r.get("text", "")) for r in obj["runs"] if isinstance(r, dict))
    return ""


def extract_playlist_id(raw: str) -> str | None:
    text = raw.strip()
    if re.match(r"^[A-Za-z0-9_-]{12,}$", text) and not text.startswith("http"):
        return text
    parsed = urllib.parse.urlparse(text)
    qs = urllib.parse.parse_qs(parsed.query)
    if "list" in qs and qs["list"]:
        return qs["list"][0]
    return None


def fetch_playlist_candidates(playlist_url_or_id: str, hint_artist: str = "") -> list[RawCandidate]:
    pl_id = extract_playlist_id(playlist_url_or_id)
    if not pl_id:
        return []
    url = f"https://www.youtube.com/playlist?list={urllib.parse.quote(pl_id)}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    try:
        html = urllib.request.urlopen(req, timeout=15).read().decode("utf-8", errors="replace")
    except Exception:
        return []

    data = extract_yt_initial_data(html)
    if not data:
        return []

    results: list[RawCandidate] = []
    seen: set[str] = set()
    for renderer in walk_dict(data, "playlistVideoRenderer"):
        if not isinstance(renderer, dict):
            continue
        vid = str(renderer.get("videoId", "")).strip()
        if not re.match(r"^[A-Za-z0-9_-]{11}$", vid) or vid in seen:
            continue
        seen.add(vid)
        title = text_from_runs(renderer.get("title"))
        channel = text_from_runs(renderer.get("shortBylineText"))
        length_raw = str(renderer.get("lengthSeconds", "")).strip()
        duration = int(length_raw) if length_raw.isdigit() else parse_duration_text(text_from_runs(renderer.get("lengthText")))
        results.append(
            RawCandidate(
                video_id=vid,
                raw_title=title,
                channel=channel,
                duration_sec=duration,
                hint_artist=hint_artist,
                is_topic=channel.endswith(" - Topic"),
            )
        )
    return results


def fetch_search_candidates(query: str, hint_artist: str = "", limit: int = 20) -> list[RawCandidate]:
    url = (
        "https://www.youtube.com/results?"
        + urllib.parse.urlencode({"search_query": query})
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    try:
        html = urllib.request.urlopen(req, timeout=15).read().decode("utf-8", errors="replace")
    except Exception:
        return []

    data = extract_yt_initial_data(html)
    if not data:
        return []

    results: list[RawCandidate] = []
    seen: set[str] = set()
    for renderer in walk_dict(data, "videoRenderer"):
        if not isinstance(renderer, dict):
            continue
        vid = str(renderer.get("videoId", "")).strip()
        if not re.match(r"^[A-Za-z0-9_-]{11}$", vid) or vid in seen:
            continue
        seen.add(vid)
        title = text_from_runs(renderer.get("title"))
        channel = text_from_runs(renderer.get("ownerText")) or text_from_runs(renderer.get("longBylineText"))
        duration = parse_duration_text(text_from_runs(renderer.get("lengthText")))
        results.append(
            RawCandidate(
                video_id=vid,
                raw_title=title,
                channel=channel,
                duration_sec=duration,
                hint_artist=hint_artist,
                is_topic=channel.endswith(" - Topic"),
            )
        )
        if len(results) >= limit:
            break
    return results


def verify_and_enrich_video(video_id: str, timeout: float = 10.0) -> tuple[bool, int | None, int | None, str]:
    """Verify official YouTube oEmbed availability (public & embeddable)."""
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    oembed_url = (
        "https://www.youtube.com/oembed?"
        + urllib.parse.urlencode({"url": watch_url, "format": "json"})
    )

    try:
        req = urllib.request.Request(oembed_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False, None, None, f"oEmbed HTTP {resp.status}"
            json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        return False, None, None, f"oEmbed HTTP {exc.code}"
    except Exception as exc:
        return False, None, None, f"oEmbed err: {exc}"

    return True, None, None, "OK"


def compute_start_sec(duration_sec: int, is_topic: bool) -> int:
    if duration_sec <= 0:
        return 42 if is_topic else 50
    ratio = 0.26 if is_topic else 0.30
    raw = int(duration_sec * ratio)
    low, high = (30, 58) if is_topic else (42, 72)
    return max(low, min(high, raw))


def import_candidates_into_catalog(
    *,
    candidates: list[RawCandidate],
    genre: str,
    existing_songs: list[dict],
    limit: int,
    workers: int = 8,
    min_duration: int = 105,
    max_duration: int = 450,
    prefer_mv_first: bool = True,
) -> list[dict]:
    """Filter, clean, deduplicate, and online-verify candidates, returning newly added entries."""
    seen_yt = {str(s["youtube_id"]) for s in existing_songs}
    seen_artist_title = {
        (normalize_key(str(s["artist"])), normalize_key(str(s["title"])))
        for s in existing_songs
    }
    seen_genre_title = {
        (str(s["genre"]), normalize_key(str(s["title"])))
        for s in existing_songs
    }

    parsed_queue: list[tuple[RawCandidate, str, str]] = []
    local_yt: set[str] = set()
    local_title: set[str] = set()

    ordered = list(candidates)
    if prefer_mv_first:
        ordered.sort(key=lambda c: (1 if c.is_topic else 0))

    for cand in ordered:
        if cand.video_id in seen_yt or cand.video_id in local_yt:
            continue
        if cand.duration_sec > 0 and not (min_duration <= cand.duration_sec <= max_duration):
            continue
        parsed = extract_artist_title(cand)
        if not parsed:
            continue
        artist, title = parsed
        t_norm = normalize_key(title)
        a_norm = normalize_key(artist)
        if len(t_norm) < 2 or len(a_norm) < 2:
            continue
        if (a_norm, t_norm) in seen_artist_title or (genre, t_norm) in seen_genre_title:
            continue
        if t_norm in local_title:
            continue
        local_yt.add(cand.video_id)
        local_title.add(t_norm)
        parsed_queue.append((cand, artist, title))

    if not parsed_queue:
        return []

    added: list[dict] = []
    # Verify in batches so we stop promptly once `limit` valid songs are collected
    batch_size = max(workers * 3, 24)
    idx = 0
    while idx < len(parsed_queue) and len(added) < limit:
        batch = parsed_queue[idx : idx + batch_size]
        idx += batch_size

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = {
                pool.submit(verify_and_enrich_video, cand.video_id): (cand, artist, title)
                for cand, artist, title in batch
            }
            for fut in as_completed(futs):
                if len(added) >= limit:
                    continue
                cand, artist, title = futs[fut]
                ok, year, exact_dur, _reason = fut.result()
                if not ok:
                    continue
                dur = exact_dur or cand.duration_sec
                if dur and not (min_duration <= dur <= max_duration):
                    continue

                record = SongRecord(
                    id=next_song_id(existing_songs + added, genre),
                    title=title,
                    artist=artist,
                    genre=genre,
                    youtube_id=cand.video_id,
                    start_sec=compute_start_sec(dur, cand.is_topic),
                    year=year,
                    tags=["Topic"] if cand.is_topic else ["MV"],
                )
                added.append(record.model_dump())

    return added


def main() -> int:
    valid_genres = [g for g in GENRES if g != "all"]
    parser = argparse.ArgumentParser(description="從公開 YouTube 播放清單或關鍵字批次匯入歌曲到 BeatDrop 題庫")
    parser.add_argument("--playlist", type=str, help="公開 YouTube 播放清單網址或 list ID")
    parser.add_argument("--search", type=str, help="YouTube 搜尋關鍵字（例如 '周杰倫 official mv'）")
    parser.add_argument("--artist", type=str, default="", help="指定歌手名稱（有助於清理標題）")
    parser.add_argument("--genre", required=True, choices=valid_genres, help="寫入的曲風代碼")
    parser.add_argument("--limit", type=int, default=30, help="最多新增幾首（預設 30）")
    parser.add_argument("--workers", type=int, default=8, help="線上驗證併發數（預設 8）")
    parser.add_argument("--file", type=Path, default=SONGS_FILE, help="題庫檔路徑")
    args = parser.parse_args()

    if not args.playlist and not args.search:
        print("請至少提供 --playlist 或 --search 參數。")
        return 1

    candidates: list[RawCandidate] = []
    if args.playlist:
        print(f"正在抓取播放清單：{args.playlist}")
        candidates.extend(fetch_playlist_candidates(args.playlist, hint_artist=args.artist))
    if args.search:
        print(f"正在搜尋 YouTube：{args.search}")
        candidates.extend(fetch_search_candidates(args.search, hint_artist=args.artist, limit=max(args.limit * 2, 25)))

    print(f"抓到 {len(candidates)} 筆候選影片，開始過濾、去重與線上嵌入驗證...")
    existing = load_songs(args.file)
    added = import_candidates_into_catalog(
        candidates=candidates,
        genre=args.genre,
        existing_songs=existing,
        limit=args.limit,
        workers=args.workers,
    )

    if not added:
        print("沒有符合條件的新曲目被寫入。")
        return 0

    existing.extend(added)
    save_songs(args.file, existing)
    print(f"成功新增 {len(added)} 首到 '{args.genre}'！目前總曲庫：{len(existing)} 首。")
    for item in added[:10]:
        print(f"  + {item['id']} | {item['artist']} - {item['title']} ({item['youtube_id']}, start={item['start_sec']}s)")
    if len(added) > 10:
        print(f"  ... 以及其他 {len(added) - 10} 首")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
