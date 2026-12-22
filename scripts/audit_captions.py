#!/usr/bin/env python3
"""Audit caption overlap: raw vs deduplicated words, and words per minute.

Usage:
  python scripts/audit_captions.py --input ..\\UNHhhh-Transcripts.zip --show UNHhhh --csv outputs\\audit_unhhhh.csv

Conversational speech is roughly 130-180 words per minute. Raw rates well
above that indicate overlapping captions. Reads the zip directly; changes
nothing.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vtt_clean import is_rolling, parse_vtt, raw_word_count  # noqa: E402
from process_transcripts import LANGUAGE_PRIORITY, video_metadata  # noqa: E402


def pick_tracks(names: list[str]) -> dict[str, str]:
    """Choose one English track per video, using the same rule as process_transcripts.py."""
    candidates: dict[str, list[tuple[int, str]]] = {}
    for n in names:
        info = video_metadata(n)
        if info and info[1] in LANGUAGE_PRIORITY:
            candidates.setdefault(info[0], []).append((LANGUAGE_PRIORITY[info[1]], n))
    return {vid: min(tracks)[1] for vid, tracks in candidates.items()}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--show", required=True)
    p.add_argument("--csv", type=Path, help="Optional per-video output CSV")
    args = p.parse_args()

    rows = []
    with zipfile.ZipFile(args.input) as z:
        for vid, name in sorted(pick_tracks(z.namelist()).items()):
            raw = z.read(name).decode("utf-8-sig", errors="replace")
            cues = parse_vtt(raw)
            minutes = (cues[-1].end / 60) if cues else 0.0
            raw_w = raw_word_count(raw)
            clean_w = sum(len(c.text.split()) for c in cues)
            rows.append({
                "video_id": vid, "file": name, "rolling_auto_captions": is_rolling(raw),
                "minutes": round(minutes, 2), "raw_words": raw_w, "dedup_words": clean_w,
                "raw_wpm": round(raw_w / minutes, 1) if minutes else "",
                "dedup_wpm": round(clean_w / minutes, 1) if minutes else "",
                "inflation_ratio": round(raw_w / clean_w, 2) if clean_w else "",
            })

    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with args.csv.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["video_id"])
            w.writeheader()
            w.writerows(rows)

    mins = sum(r["minutes"] for r in rows)
    raw_total = sum(r["raw_words"] for r in rows)
    clean_total = sum(r["dedup_words"] for r in rows)
    rolling = sum(r["rolling_auto_captions"] for r in rows)
    high = sum(1 for r in rows if r["dedup_wpm"] != "" and r["dedup_wpm"] > 220)
    print(f"Show:                     {args.show}")
    print(f"Videos (one track each):  {len(rows)}  (rolling auto-captions: {rolling})")
    print(f"Caption minutes:          {mins:,.0f}")
    print(f"Raw words:                {raw_total:,}  ({raw_total / mins:,.0f} wpm)" if mins else "")
    print(f"Deduplicated words:       {clean_total:,}  ({clean_total / mins:,.0f} wpm)" if mins else "")
    if clean_total:
        print(f"Inflation ratio:          {raw_total / clean_total:.2f}x")
    print(f"Videos still >220 wpm:    {high}  (inspect these by hand)")


if __name__ == "__main__":
    main()
