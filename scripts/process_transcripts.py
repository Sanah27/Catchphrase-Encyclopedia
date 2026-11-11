#!/usr/bin/env python3
"""Build a reproducible, timestamped text index from yt-dlp VTT captions.

Python 3.10+; standard library only. Does not download content or infer speakers.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import html
import json
from pathlib import Path
import re
import unicodedata
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vtt_clean as _vtt_clean  # noqa: E402

VIDEO_FILE = re.compile(r"\[(?P<id>[A-Za-z0-9_-]{11})\]\.(?P<lang>[A-Za-z0-9-]+)\.vtt$", re.I)
TIME = re.compile(r"(?:(?P<h>\d+):)?(?P<m>\d{2}):(?P<s>\d{2})\.(?P<ms>\d{3})$")
TAG = re.compile(r"<[^>]*>")
TOKEN = re.compile(r"[a-z0-9]+")
LANGUAGE_PRIORITY = {"en-US": 0, "en": 1, "en-GB": 2, "en-en-US": 3}

EPISODE_FIELDS = ["show", "video_id", "video_title", "youtube_url", "language_track", "available_tracks", "source_file", "cue_count", "approx_words", "last_caption_seconds"]
CUE_FIELDS = ["show", "video_id", "video_title", "cue_index", "start_seconds", "end_seconds", "text", "speaker_status", "youtube_url_at_time"]
HIT_FIELDS = ["show", "glossary_id", "headword", "matched_variant", "video_id", "video_title", "start_seconds", "end_seconds", "youtube_url_at_time", "transcript_excerpt", "match_scope", "review_priority", "attribution", "verification"]
SUMMARY_FIELDS = ["show", "glossary_id", "headword", "category", "caption_matches", "distinct_videos", "status"]
REVIEW_FIELDS = ["show", "glossary_id", "headword", "video_id", "start_seconds", "youtube_url_at_time", "editorial_decision", "speaker_verified", "reviewer_notes"]


@dataclass
class Cue:
    start: float
    end: float
    text: str


def seconds(value: str) -> float | None:
    m = TIME.fullmatch(value.strip())
    if not m:
        return None
    return int(m["h"] or 0) * 3600 + int(m["m"]) * 60 + int(m["s"]) + int(m["ms"]) / 1000


def normalize(text: str) -> str:
    """Literal search key: case, punctuation, and accents ignored.

    This is *not* phonetic matching or semantic equivalence.
    """
    text = unicodedata.normalize("NFKD", html.unescape(text or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("’", "").replace("'", "")
    return " ".join(TOKEN.findall(text))


def clean_caption(text: str) -> str:
    return " ".join(TAG.sub("", html.unescape(text)).split())


def parse_vtt(content: str) -> list[Cue]:
    """Read ordinary / auto-generated WebVTT cue blocks via vtt_clean.

    YouTube rolling auto-captions are deduplicated so each spoken line is kept
    once (see vtt_clean.py); manual captions only lose exact duplicate cues.
    Genuine repetition in speech is left intact.
    """
    return [Cue(start=c.start, end=c.end, text=c.text) for c in _vtt_clean.parse_vtt(content)]


def video_metadata(filename: str) -> tuple[str, str, str] | None:
    name = Path(filename).name
    match = VIDEO_FILE.search(name)
    if not match:
        return None
    title = name[:match.start()].rstrip()
    return match["id"], match["lang"], title


def load_glossary(path: Path) -> tuple[list[dict], list[dict]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or not {"id", "headword", "variants"}.issubset(rows[0]):
        raise ValueError("Glossary must have columns: id, headword, variants (pipe-separated)")
    patterns = []
    for entry in rows:
        seen = set()
        for spelling in [entry["headword"], *((entry.get("variants") or "").split("|"))]:
            spelling = spelling.strip()
            norm = normalize(spelling)
            if not norm or norm in seen or len(norm) < 3:
                continue
            seen.add(norm)
            patterns.append({"id": entry["id"], "headword": entry["headword"], "spelling": spelling,
                             "norm": norm, "ambiguous": len(norm.split()) <= 2})
    return rows, patterns


def find_literal_matches(cues: list[Cue], patterns: list[dict], video_id: str, title: str, show: str) -> list[dict]:
    """Match full normalized words, within one cue or tightly adjacent cues."""
    chunks = [normalize(c.text) for c in cues]
    starts = []
    offset = 0
    for chunk in chunks:
        starts.append(offset)
        offset += len(chunk) + 1
    full_text = " ".join(chunks)
    hits = []
    for p in patterns:
        needle = p["norm"]
        from_pos = 0
        while True:
            pos = full_text.find(needle, from_pos)
            if pos < 0:
                break
            from_pos = pos + 1
            # Prevent matching "mary" inside "maryland".
            if (pos and full_text[pos - 1] != " ") or (pos + len(needle) < len(full_text) and full_text[pos + len(needle)] != " "):
                continue
            a = bisect_right(starts, pos) - 1
            b = bisect_right(starts, pos + len(needle) - 1) - 1
            if a < 0 or b >= len(cues) or b - a > 3:
                continue
            if p["ambiguous"] and a != b:
                continue
            if any(cues[k].start - cues[k - 1].end > 2.0 for k in range(a + 1, b + 1)):
                continue
            if cues[b].end - cues[a].start > 21:
                continue
            start = cues[a].start
            hits.append({
                "show": show,
                "glossary_id": p["id"], "headword": p["headword"], "matched_variant": p["spelling"],
                "video_id": video_id, "video_title": title,
                "start_seconds": f"{start:.3f}", "end_seconds": f"{cues[b].end:.3f}",
                "youtube_url_at_time": f"https://www.youtube.com/watch?v={video_id}&t={int(start)}s",
                "transcript_excerpt": " ".join(c.text for c in cues[a:b + 1])[:350],
                "match_scope": "one_cue" if a == b else "adjacent_cues",
                "review_priority": "high_generic_or_short" if p["ambiguous"] else "medium_cross_cue" if a != b else "normal",
                "attribution": "unverified", "verification": "caption_text_only",
            })
    # Alternative spellings may hit at effectively the same time. Prefer the longer spelling.
    grouped = defaultdict(list)
    for hit in hits:
        grouped[hit["glossary_id"]].append(hit)
    result = []
    for group in grouped.values():
        cluster = []
        for hit in sorted(group, key=lambda h: (float(h["start_seconds"]), -len(h["matched_variant"]))):
            if cluster and float(hit["start_seconds"]) - float(cluster[-1]["start_seconds"]) <= 1.0:
                if len(hit["matched_variant"]) > len(cluster[-1]["matched_variant"]):
                    cluster[-1] = hit
            else:
                cluster.append(hit)
        result.extend(cluster)
    return sorted(result, key=lambda h: (h["glossary_id"], h["video_id"], float(h["start_seconds"])))


def process(input_path: Path, glossary_path: Path, output: Path, show: str, playlist_ids: Path | None = None) -> dict:
    if not input_path.exists():
        raise FileNotFoundError(f"Input not found: {input_path}")
    glossary, patterns = load_glossary(glossary_path)
    output.mkdir(parents=True, exist_ok=True)
    is_zip = input_path.is_file() and input_path.suffix.lower() == ".zip"
    if not is_zip and not input_path.is_dir():
        raise ValueError("Input must be a directory or ZIP archive")

    with zipfile.ZipFile(input_path) if is_zip else _null_context() as archive:
        filenames = [x for x in archive.namelist() if not x.endswith("/")] if is_zip else [str(x) for x in input_path.rglob("*.vtt")]
        candidates = defaultdict(list)
        raw_vtt_count = 0
        for filename in filenames:
            info = video_metadata(filename)
            if info is None:
                continue
            raw_vtt_count += 1
            vid, lang, title = info
            if lang in LANGUAGE_PRIORITY:
                candidates[vid].append((LANGUAGE_PRIORITY[lang], filename, lang, title))
        videos = {vid: min(tracks) for vid, tracks in candidates.items()}
        all_hits = []
        episodes = []
        with (output / "transcript_cues.csv").open("w", newline="", encoding="utf-8-sig") as cue_file:
            cue_writer = csv.DictWriter(cue_file, fieldnames=CUE_FIELDS)
            cue_writer.writeheader()
            for vid in sorted(videos):
                _, filename, lang, title = videos[vid]
                data = archive.read(filename) if is_zip else Path(filename).read_bytes()
                cues = parse_vtt(data.decode("utf-8-sig", errors="replace"))
                url = f"https://www.youtube.com/watch?v={vid}"
                for index, cue in enumerate(cues):
                    cue_writer.writerow({"show": show, "video_id": vid, "video_title": title, "cue_index": index,
                                        "start_seconds": f"{cue.start:.3f}", "end_seconds": f"{cue.end:.3f}",
                                        "text": cue.text, "speaker_status": "unlabeled",
                                        "youtube_url_at_time": f"{url}&t={int(cue.start)}s"})
                episodes.append({"show": show, "video_id": vid, "video_title": title, "youtube_url": url,
                                 "language_track": lang, "available_tracks": " | ".join(sorted(t[2] for t in candidates[vid])),
                                 "source_file": Path(filename).name, "cue_count": len(cues),
                                 "approx_words": sum(len(normalize(c.text).split()) for c in cues),
                                 "last_caption_seconds": f"{max((c.end for c in cues), default=0):.3f}"})
                all_hits.extend(find_literal_matches(cues, patterns, vid, title, show))

    for name, fields, rows in [("episodes.csv", EPISODE_FIELDS, episodes),
                               ("phrase_occurrences.csv", HIT_FIELDS, all_hits)]:
        with (output / name).open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
    counts = Counter(h["glossary_id"] for h in all_hits)
    distinct = defaultdict(set)
    for hit in all_hits:
        distinct[hit["glossary_id"]].add(hit["video_id"])
    summary = [{"show": show, "glossary_id": g["id"], "headword": g["headword"], "category": g.get("category", ""),
                "caption_matches": counts[g["id"]], "distinct_videos": len(distinct[g["id"]]),
                "status": "candidate_needs_review" if counts[g["id"]] else "not_found_in_available_captions"}
               for g in glossary]
    with (output / "phrase_summary.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS); w.writeheader(); w.writerows(summary)

    # A separate human-review CSV is only created once; don't overwrite annotations on reruns.
    review_path = output / "review_queue.csv"
    if not review_path.exists():
        with review_path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=REVIEW_FIELDS, extrasaction="ignore")
            w.writeheader()
            for h in all_hits:
                w.writerow({**h, "editorial_decision": "unreviewed", "speaker_verified": "", "reviewer_notes": ""})

    report = {"show": show, "input": input_path.name, "vtt_files_found": raw_vtt_count,
              "unique_videos_with_english_tracks": len(videos),
              "selected_track_languages": dict(Counter(e["language_track"] for e in episodes)),
              "caption_cues": sum(e["cue_count"] for e in episodes),
              "approx_words": sum(e["approx_words"] for e in episodes),
              "glossary_entries": len(glossary), "literal_match_candidates": len(all_hits),
              "entries_with_candidates": sum(bool(counts[g["id"]]) for g in glossary),
              "interpretation": "Automated literal caption matches, not verified speaker quotations or independent recurrence."}
    if playlist_ids:
        ids = [x.strip() for x in playlist_ids.read_text(encoding="utf-8-sig").splitlines()
               if re.fullmatch(r"[A-Za-z0-9_-]{11}", x.strip())]
        report["playlist_video_ids"] = len(ids)
        report["missing_video_ids"] = [vid for vid in ids if vid not in videos]
        (output / "missing_video_ids.txt").write_text("\n".join(report["missing_video_ids"]), encoding="utf-8")
    (output / "processing_summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


class _null_context:
    def __enter__(self):
        return None
    def __exit__(self, *exc):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="ZIP archive or directory of VTT files")
    parser.add_argument("--show", required=True, help="Series name, e.g. 'I Like to Watch'")
    parser.add_argument("--glossary", type=Path, default=Path("data/glossary_example.csv"))
    parser.add_argument("--output", required=True, type=Path, help="Folder for generated CSV/JSON")
    parser.add_argument("--playlist-ids", type=Path, help="Optional playlist IDs file created by yt-dlp --flat-playlist")
    args = parser.parse_args()
    result = process(args.input, args.glossary, args.output, args.show, args.playlist_ids)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"\nGenerated CSV/JSON files in: {args.output.resolve()}")


if __name__ == "__main__":
    main()
