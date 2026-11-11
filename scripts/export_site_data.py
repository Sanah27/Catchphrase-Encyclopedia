#!/usr/bin/env python3
"""Export a lightweight public site index with no verbatim transcript excerpts.

It still contains candidate matches only. Do not label them 'verified' automatically.
"""
import argparse
import csv
import json
from pathlib import Path


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True, help='Processed output directory')
    p.add_argument('--output', type=Path, required=True, help='Public JSON path, e.g. web/phrase_index.json')
    args = p.parse_args()
    summaries = read_csv(args.input / 'phrase_summary.csv')
    hits = read_csv(args.input / 'phrase_occurrences.csv')
    by_id = {}
    for hit in hits:
        by_id.setdefault(hit['glossary_id'], []).append({
            'video_id': hit['video_id'], 'video_title': hit['video_title'],
            'start_seconds': float(hit['start_seconds']), 'youtube_url': hit['youtube_url_at_time'],
            'status': 'unverified_caption_match'
        })
    rows = [{
        'id': s['glossary_id'], 'phrase': s['headword'], 'category': s['category'],
        'candidate_matches': int(s['caption_matches']), 'distinct_videos': int(s['distinct_videos']),
        'status': 'unverified_caption_match' if int(s['caption_matches']) else 'not_found_in_available_captions',
        'occurrences': by_id.get(s['glossary_id'], [])
    } for s in summaries]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Public metadata index: {args.output} ({len(rows)} glossary entries)')


if __name__ == '__main__':
    main()
