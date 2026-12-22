#!/usr/bin/env python3
"""Combine the locally processed per-show corpora into one master corpus.

Python 3.10+, standard library only. Reads outputs from process_transcripts.py.
Does NOT verify speakers, infer clip provenance, or discard Shorts.
Cue files are streamed; episode metadata and phrase hits are held in memory.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import json
import os
from pathlib import Path
import re
import unicodedata

SOURCES = (
    ("I Like to Watch", "i-like-to-watch"),
    ("The Bald and the Beautiful", "bald-and-beautiful"),
    ("UNHhhh", "unhhhh"),
)
TYPES = {"full_episode", "short", "compilation", "promo", "live", "unknown"}
RELATIONSHIPS = {"original", "excerpt", "repost", "unknown"}

EXTRA = ["episode_key", "content_type", "content_type_basis", "source_relationship", "relationship_basis"]
EP_FIELDS = ["show", "video_id", "video_title", "youtube_url", "language_track", "available_tracks",
             "source_file", "cue_count", "approx_words", "last_caption_seconds"]
CUE_FIELDS = ["show", "video_id", "video_title", "cue_index", "start_seconds", "end_seconds",
              "text", "speaker_status", "youtube_url_at_time"]
HIT_FIELDS = ["show", "glossary_id", "headword", "matched_variant", "video_id", "video_title",
              "start_seconds", "end_seconds", "youtube_url_at_time", "transcript_excerpt",
              "match_scope", "review_priority", "attribution", "verification"]
REVIEW_FIELDS = ["show", "glossary_id", "headword", "video_id", "start_seconds", "youtube_url_at_time",
                 "editorial_decision", "speaker_verified", "reviewer_notes"]
SUMMARY_FIELDS = ["show", "glossary_id", "headword", "category", "caption_matches", "distinct_videos", "status"]

SHORT_MAX_SECONDS = 180      # YouTube Shorts may run up to 3 minutes
FULL_EPISODE_MIN_SECONDS = 1200


def csv_rows(path: Path, required: list[str]):
    """Yield DictReader rows; fail loudly if a schema is incompatible."""
    if not path.is_file():
        raise FileNotFoundError(f"Expected processed CSV: {path}")
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        absent = [c for c in required if c not in (reader.fieldnames or [])]
        if absent:
            raise ValueError(f"{path}: missing columns: {', '.join(absent)}")
        for row in reader:
            yield row


def writer(path: Path, cols: list[str]):
    f = path.open("w", newline="", encoding="utf-8-sig")
    w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    return f, w


def episode_key(show: str, video_id: str) -> str:
    return next(slug for name, slug in SOURCES if name == show) + ":" + video_id


def _float_or_none(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def guess_type(title: str, duration: float | None = None, show: str | None = None) -> tuple[str, str]:
    """Conservative hint from title, then caption duration; human review is needed."""
    s = title.casefold()
    squashed = s.replace(" ", "")
    if re.search(r"(?<!\w)#?shorts?\b", s) and ("#short" in s or "youtube short" in s or " shorts" in s):
        return "short", "title_heuristic"
    if re.search(r"\b(best of|compilation|supercut|highlights|funniest moments)\b", s):
        return "compilation", "title_heuristic"
    # "From the UNHhhh Editors - Why R Humans: ..." videos are assembled from earlier episodes.
    if s.startswith("from the unhhhh editors"):
        return "compilation", "title_heuristic"
    if re.search(r"\b(live stream|livestream|streaming pile|unhhhh live|live show)\b", s):
        return "live", "title_heuristic"
    if re.search(r"\b(trailer|teaser|promo)\b", s) or ("watch" in s and "wowpresentsplus" in squashed):
        return "promo", "title_heuristic"
    if re.search(r"\b(?:episode|ep\.?)[ #:-]*\d{1,4}\b", s):
        return "full_episode", "title_heuristic"
    # Numbered UNHhhh episodes: "UNHhhh 96: ..." (YouTube titles often use the full-width colon).
    if re.search(r"\bunhhhh\s+\d{1,4}\s*[:：]", s):
        return "full_episode", "title_heuristic"
    # I Like to Watch episodes: "... React to <title> | I Like to Watch | Netflix".
    if show == "I Like to Watch" and "react to" in s:
        return "full_episode", "title_heuristic"
    if duration is not None:
        if duration <= SHORT_MAX_SECONDS:
            return "short", "duration_heuristic"
        if duration >= FULL_EPISODE_MIN_SECONDS:
            return "full_episode", "duration_heuristic"
    return "unknown", "unknown"


def guess_relationship(title: str) -> tuple[str, str]:
    if re.search(r"\brevisit(?:ing|ed)?\b", title.casefold()):
        return "repost", "title_heuristic"
    return "unknown", "unknown"


def load_overrides(path: Path | None) -> dict[tuple[str, str], dict[str, str]]:
    if path is None or not path.exists():
        return {}
    result = {}
    for row in csv_rows(path, ["show", "video_id", "content_type", "source_relationship", "notes"]):
        show, vid = row["show"].strip(), row["video_id"].strip()
        if not show and not vid:
            continue
        if show not in {name for name, _ in SOURCES} or not re.fullmatch(r"[\w-]{11}", vid):
            raise ValueError(f"{path}: invalid show/video_id: {show!r} {vid!r}")
        c, rel = (row["content_type"] or "").strip(), (row["source_relationship"] or "").strip()
        if c and c not in TYPES:
            raise ValueError(f"{path}: unexpected content_type {c!r}")
        if rel and rel not in RELATIONSHIPS:
            raise ValueError(f"{path}: unexpected source_relationship {rel!r}")
        key = show, vid
        if key in result:
            raise ValueError(f"{path}: repeated override for {key}")
        result[key] = {"content_type": c, "source_relationship": rel, "notes": row.get("notes", "")}
    return result


def norm_excerpt(value: str) -> str:
    v = unicodedata.normalize("NFKD", value.casefold())
    v = "".join(ch for ch in v if not unicodedata.combining(ch))
    return " ".join(re.findall(r"[a-z0-9]+", v))


def potential_repeated_excerpts(hits: list[dict], min_words: int) -> list[dict]:
    """Exact long transcript-excerpt repeats across different video records.

    Signals possible reuse only. Repeated wording can arise independently.
    Detection is incomplete when caption segmentation or transcription differs,
    so a short output list is NOT evidence of little reuse.
    """
    occurrences = defaultdict(dict)
    for hit in hits:
        normalized = norm_excerpt(hit.get("transcript_excerpt", ""))
        if len(normalized.split()) < min_words:
            continue
        key = (hit["glossary_id"], normalized)
        video = (hit["show"], hit["video_id"])
        occurrences[key].setdefault(video, hit)
    result = []
    for (gid, normalized), by_video in occurrences.items():
        if len(by_video) < 2:
            continue
        sample = next(iter(by_video.values()))
        result.append({
            "glossary_id": gid, "headword": sample["headword"],
            "repeated_excerpt": sample["transcript_excerpt"][:350],
            "matching_video_records": len(by_video),
            "shows": " | ".join(sorted({s for s, _ in by_video})),
            "video_keys": " | ".join(sorted(episode_key(s, v) for s, v in by_video)),
            "timestamp_links": " | ".join(sorted(h["youtube_url_at_time"] for h in by_video.values())),
            "interpretation": "possible_reuse_or_independent_repetition_manual_review_required",
        })
    return sorted(result, key=lambda r: (-r["matching_video_records"], r["glossary_id"]))


def _review_key(row):
    return (row["show"], row["glossary_id"], row["video_id"], row["start_seconds"])


def _review_sort(row):
    try:
        t = float(row["start_seconds"])
    except (TypeError, ValueError):
        t = float("inf")
    return (row["show"], row["glossary_id"], row["video_id"], t)


def _is_annotated(row) -> bool:
    return ((row.get("editorial_decision") or "").strip() not in ("", "unreviewed")
            or bool((row.get("speaker_verified") or "").strip())
            or bool((row.get("reviewer_notes") or "").strip()))


def merge_review_queue(root: Path, target: Path, episodes: dict, sources: tuple):
    """Rebuild the master review queue without losing human decisions.

    Rows come from each show's phrase_occurrences.csv, which is regenerated on
    every run, so new matches always appear. Decisions are carried over from the
    existing master queue first, then from each show's review_queue.csv if present.
    Annotated rows that are no longer produced upstream are kept and marked
    row_status=stale_upstream; unannotated ones are dropped, as they hold nothing
    to preserve. The file is written to a temporary path and swapped in, so an
    interrupted run cannot truncate existing annotations.
    """
    decisions = {}
    if target.exists():
        for row in csv_rows(target, REVIEW_FIELDS):
            if _is_annotated(row):
                decisions[_review_key(row)] = row
    for _, slug in sources:
        path = root / slug / "review_queue.csv"
        if path.is_file():
            for row in csv_rows(path, REVIEW_FIELDS):
                if _is_annotated(row):
                    decisions.setdefault(_review_key(row), row)
    rows = {}
    for _, slug in sources:
        path = root / slug / "phrase_occurrences.csv"
        for hit in csv_rows(path, HIT_FIELDS):
            if (hit["show"], hit["video_id"]) not in episodes:
                raise ValueError(f"Phrase match references unknown video in {path}: {hit['video_id']}")
            row = {c: hit.get(c, "") for c in REVIEW_FIELDS}
            row.update(editorial_decision="unreviewed", speaker_verified="", reviewer_notes="")
            rows.setdefault(_review_key(row), row)
    current = set(rows)
    for key, row in decisions.items():
        rows[key] = row
    tmp = target.with_name(target.name + ".tmp")
    f, w = writer(tmp, REVIEW_FIELDS + ["episode_key", "content_type", "source_relationship", "row_status"])
    try:
        for row in sorted(rows.values(), key=_review_sort):
            metadata = episodes.get((row["show"], row["video_id"]), {})
            w.writerow({**row, "episode_key": metadata.get("episode_key", ""),
                        "content_type": metadata.get("content_type", ""),
                        "source_relationship": metadata.get("source_relationship", ""),
                        "row_status": "current" if _review_key(row) in current else "stale_upstream"})
    finally:
        f.close()
    os.replace(tmp, target)
    return len(rows), len(rows) - len(current)


def build(root: Path, out: Path, overrides_path: Path | None = None, min_words: int = 12) -> dict:
    if out.resolve() in {root.resolve() / slug for _, slug in SOURCES}:
        raise ValueError("Output must not overwrite a show's source directory")
    if min_words < 4:
        raise ValueError("--min-reuse-words must be at least 4")
    for name, slug in SOURCES:
        for filename in ("episodes.csv", "transcript_cues.csv", "phrase_occurrences.csv", "phrase_summary.csv"):
            if not (root / slug / filename).is_file():
                raise FileNotFoundError(f"Missing {root / slug / filename}. Process {name} first.")
    out.mkdir(parents=True, exist_ok=True)
    overrides = load_overrides(overrides_path)
    episodes: dict[tuple[str, str], dict] = {}
    video_ids = defaultdict(set)
    summary_items: dict[str, dict] = {}
    content_counts = Counter()
    relationship_counts = Counter()
    per_show = Counter()
    all_hits = []

    for show, slug in SOURCES:
        base = root / slug
        for row in csv_rows(base / "episodes.csv", EP_FIELDS):
            if row["show"] != show:
                raise ValueError(f"{base / 'episodes.csv'}: expected show {show}, found {row['show']}")
            ident = (show, row["video_id"])
            if ident in episodes:
                raise ValueError(f"Duplicate video {ident} in {base}")
            content_type, basis = guess_type(row["video_title"], _float_or_none(row["last_caption_seconds"]), show)
            relationship, rel_basis = guess_relationship(row["video_title"])
            override = overrides.get(ident, {})
            if override.get("content_type"):
                content_type, basis = override["content_type"], "manual_override"
            if override.get("source_relationship"):
                relationship, rel_basis = override["source_relationship"], "manual_override"
            ep = {**row, "episode_key": episode_key(show, row["video_id"]),
                  "content_type": content_type, "content_type_basis": basis,
                  "source_relationship": relationship, "relationship_basis": rel_basis,
                  "editor_notes": override.get("notes", "")}
            episodes[ident] = ep
            video_ids[row["video_id"]].add(show)
            content_counts[content_type] += 1
            relationship_counts[relationship] += 1
            per_show[show] += 1
        for row in csv_rows(base / "phrase_summary.csv", SUMMARY_FIELDS):
            gid = row["glossary_id"]
            if gid in summary_items and summary_items[gid]["headword"] != row["headword"]:
                raise ValueError(f"Glossary ID {gid} has conflicting headwords")
            summary_items.setdefault(gid, {"glossary_id": gid, "headword": row["headword"],
                                           "category": row["category"]})

    unreferenced_overrides = sorted(set(overrides) - set(episodes))
    if unreferenced_overrides:
        raise ValueError(f"Override keys not found in episode indexes: {unreferenced_overrides[:8]}")

    f, w = writer(out / "master_episodes.csv", EP_FIELDS + EXTRA + ["editor_notes", "video_id_used_in_other_show"])
    try:
        for ep in sorted(episodes.values(), key=lambda x: x["episode_key"]):
            w.writerow({**ep, "video_id_used_in_other_show": "yes" if len(video_ids[ep["video_id"]]) > 1 else "no"})
    finally:
        f.close()

    cue_count = 0
    f, w = writer(out / "master_cues.csv", CUE_FIELDS + EXTRA)
    try:
        for show, slug in SOURCES:
            for row in csv_rows(root / slug / "transcript_cues.csv", CUE_FIELDS):
                meta = episodes.get((row["show"], row["video_id"]))
                if meta is None:
                    raise ValueError(f"Unknown video in cues: {row['show']} {row['video_id']}")
                w.writerow({**row, **{k: meta[k] for k in EXTRA}})
                cue_count += 1
    finally:
        f.close()

    hits_per_show = Counter()
    f, w = writer(out / "master_phrase_occurrences.csv", HIT_FIELDS + EXTRA)
    try:
        for show, slug in SOURCES:
            for row in csv_rows(root / slug / "phrase_occurrences.csv", HIT_FIELDS):
                meta = episodes.get((row["show"], row["video_id"]))
                if meta is None:
                    raise ValueError(f"Unknown video in phrase hits: {row['show']} {row['video_id']}")
                w.writerow({**row, **{k: meta[k] for k in EXTRA}})
                all_hits.append(row)
                hits_per_show[show] += 1
    finally:
        f.close()

    by_gid = defaultdict(list)
    for row in all_hits:
        by_gid[row["glossary_id"]].append(row)
    summed_fields = ["glossary_id", "headword", "category", "caption_match_candidates",
                     "distinct_video_records", "distinct_shows", "i_like_to_watch", "bald_and_beautiful",
                     "unhhhh", "verification_status"]
    f, w = writer(out / "master_phrase_summary.csv", summed_fields)
    try:
        for gid in sorted(summary_items):
            obj = summary_items[gid]
            items = by_gid.get(gid, [])
            by_show = Counter(item["show"] for item in items)
            w.writerow({**obj, "caption_match_candidates": len(items),
                        "distinct_video_records": len({(item["show"], item["video_id"]) for item in items}),
                        "distinct_shows": len(by_show), "i_like_to_watch": by_show["I Like to Watch"],
                        "bald_and_beautiful": by_show["The Bald and the Beautiful"],
                        "unhhhh": by_show["UNHhhh"],
                        "verification_status": "unverified_caption_matches" if items else "not_found_in_available_captions"})
    finally:
        f.close()

    repeat_rows = potential_repeated_excerpts(all_hits, min_words)
    repeat_cols = ["glossary_id", "headword", "repeated_excerpt", "matching_video_records", "shows",
                   "video_keys", "timestamp_links", "interpretation"]
    f, w = writer(out / "possible_repeated_excerpts.csv", repeat_cols)
    try:
        w.writerows(repeat_rows)
    finally:
        f.close()

    review_count, stale_count = merge_review_queue(root, out / "master_review_queue.csv", episodes, SOURCES)
    result = {
        "video_records": len(episodes), "caption_cues": cue_count,
        "glossary_entries": len(summary_items), "literal_match_candidates": len(all_hits),
        "human_review_queue_rows": review_count,
        "review_rows_stale_upstream": stale_count,
        "possible_repeated_excerpts_needing_review": len(repeat_rows),
        "video_records_by_show": dict(per_show), "matches_by_show": dict(hits_per_show),
        "content_type_guesses": dict(content_counts),
        "source_relationship_guesses": dict(relationship_counts),
        "cross_show_same_video_id_count": sum(len(shows) > 1 for shows in video_ids.values()),
        "important_note": ("Title- and duration-derived labels are guesses, not verification. "
                           "'Revisiting' titles are labelled repost as a hint only; no clip is removed. "
                           "Subtitle matches are not verified speaker quotations."),
    }
    (out / "master_summary.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input-root", type=Path, default=Path("outputs"), help="Folder containing each show's processed output")
    p.add_argument("--output", type=Path, default=Path("outputs/master"))
    p.add_argument("--overrides", type=Path, default=None, help="Optional CSV of human-reviewed content metadata")
    p.add_argument("--min-reuse-words", type=int, default=12, help="Minimum words for exact repeated excerpt candidate")
    args = p.parse_args()
    report = build(args.input_root, args.output, args.overrides, args.min_reuse_words)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"Generated master corpus files in {args.output.resolve()}")


if __name__ == "__main__":
    main()
