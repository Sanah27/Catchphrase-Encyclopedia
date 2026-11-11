#!/usr/bin/env python3
"""Optional exact repeated n-gram discovery across episodes.

This is an interpretable baseline, NOT catchphrase recognition. Uses a temporary
SQLite database instead of loading all candidate n-grams into memory.
"""
import argparse
import csv
from itertools import groupby
from pathlib import Path
import sqlite3
from process_transcripts import normalize

COMMON_BEGINNINGS = (
    'i dont know', 'i mean', 'i think', 'you know', 'i love', 'i like',
    'i want', 'and then', 'you can', 'and i', 'if you', 'i am', 'you are',
    'this is', 'that is', 'i was', 'i have', 'on the', 'in the', 'to the',
    'for the', 'the whole', 'what do', 'of the', 'its like', 'it was',
    'you dont', 'i cant', 'and the',
)


def candidate_ngrams(words: list[str], lengths=(4, 5)) -> set[str]:
    candidates = set()
    for n in lengths:
        for i in range(len(words) - n + 1):
            window = words[i:i + n]
            phrase = ' '.join(window)
            if any(phrase.startswith(s + ' ') for s in COMMON_BEGINNINGS):
                continue
            if sum(len(w) <= 2 for w in window) >= n - 1:
                continue
            candidates.add(phrase)
    return candidates


def discover(cues_path: Path, output: Path, min_videos=3, top=300, lengths=(4, 5), limit_videos=0) -> int:
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.parent / '.ngram_counting.sqlite3'
    if temp.exists():
        temp.unlink()
    conn = sqlite3.connect(temp)
    try:
        conn.execute('CREATE TABLE docs (phrase TEXT NOT NULL, video_id TEXT NOT NULL, PRIMARY KEY (phrase, video_id)) WITHOUT ROWID')
        with cues_path.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            for number, (video_id, rows) in enumerate(groupby(reader, key=lambda row: row['video_id']), 1):
                words = [word for row in rows for word in normalize(row['text']).split()]
                phrases = candidate_ngrams(words, lengths)
                conn.executemany('INSERT OR IGNORE INTO docs VALUES (?, ?)', ((phrase, video_id) for phrase in phrases))
                conn.commit()
                if number % 25 == 0:
                    print(f'Indexed {number} videos...')
                if limit_videos and number >= limit_videos:
                    break
        rows = conn.execute('''SELECT phrase, COUNT(*) AS distinct_videos FROM docs
            GROUP BY phrase HAVING COUNT(*) >= ?
            ORDER BY distinct_videos DESC, phrase ASC LIMIT ?''', (min_videos, top)).fetchall()
        with output.open('w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            writer.writerow(['phrase', 'distinct_videos', 'verification_status'])
            writer.writerows((phrase, count, 'exploratory_not_verified') for phrase, count in rows)
    finally:
        conn.close()
        temp.unlink(missing_ok=True)
    return len(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cues', type=Path, required=True, help='transcript_cues.csv produced by process_transcripts.py')
    p.add_argument('--output', type=Path, required=True, help='Candidate n-gram CSV path')
    p.add_argument('--min-videos', type=int, default=3)
    p.add_argument('--top', type=int, default=300)
    p.add_argument('--lengths', type=int, nargs='+', default=[4, 5], help='n-gram lengths')
    p.add_argument('--limit-videos', type=int, default=0, help='Debug mode: process only the first N videos')
    a = p.parse_args()
    if not 1 <= min(a.lengths) <= max(a.lengths) <= 10 or a.min_videos < 1 or a.top < 1:
        p.error('Use n-gram lengths 1–10, --min-videos >=1, and --top >=1')
    count = discover(a.cues, a.output, a.min_videos, a.top, a.lengths, a.limit_videos)
    print(f'{count} exploratory n-grams written to {a.output.resolve()}')


if __name__ == '__main__':
    main()
