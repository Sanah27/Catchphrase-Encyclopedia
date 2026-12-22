# Catchphrase Encyclopedia

A reproducible pipeline for finding and verifying recurring expressions across 594 YouTube videos (about 330 hours of captions) from three comedy series: *UNHhhh*, *I Like to Watch*, and *The Bald and the Beautiful* podcast.

The goal is a documented glossary of the hosts' recurring catchphrases, each backed by timestamped evidence that a human reviewer can check, and later a basis for evaluating NLP methods for phrase discovery.

The repository contains code, tests, and documentation only. Downloaded captions, processed outputs, and the full research glossary stay local and are excluded by `.gitignore`.

## Highlights

- **Found and fixed a 3× word-count inflation in YouTube auto-captions.** Rolling auto-captions repeat each line across consecutive cues, so naive parsing counted most speech two or three times. `vtt_clean.py` keeps each spoken line once, and `audit_captions.py` checks the result against realistic speaking rates.
- **Standard library only.** Python 3.10+, no third-party dependencies, so it is easy to rerun.
- **Evidence-first matching.** Every match links to the exact YouTube timestamp and goes into a human review queue. Matches are treated as candidates, not facts.
- **Annotation-safe reruns.** The review queue is rebuilt on every run, so new matches always appear, while existing human decisions are carried over; annotated rows that disappear upstream are kept and flagged `stale_upstream`.
- **Tested.** Unit tests on synthetic caption fixtures, run in GitHub Actions.

### Caption deduplication results

| Series | Caption type | Words before | Words after | Words / min after |
|---|---|---:|---:|---:|
| The Bald and the Beautiful | YouTube auto (rolling) | 8.44M | 2.84M | ~200 |
| UNHhhh | Mostly YouTube auto | 0.98M | 0.35M | ~170 |
| I Like to Watch | Manual | 0.63M | 0.63M (unchanged) | ~215 |

The *I Like to Watch* captions are manual and unaffected, which makes them a useful control. The same two hosts speak at about 215 words per minute there, consistent with the corrected podcast rate.

## Pipeline

```
yt-dlp .vtt captions (ZIP or folder)
  └─ process_transcripts.py   pick one English track per video, parse and deduplicate cues,
                              match glossary phrases → per-show CSVs + review queue
       └─ build_master_corpus.py   merge shows, guess content type (episode / short / promo /
                                   compilation), apply manual overrides, flag repeated excerpts
            ├─ build_review_site.py   offline HTML evidence browser
            ├─ discover_ngrams.py     recurring 4–5-word sequences not yet in the glossary (SQLite)
            └─ export_site_data.py    public JSON index without transcript excerpts
```

| Script | Purpose |
|---|---|
| `scripts/vtt_clean.py` | WebVTT parser with rolling auto-caption deduplication |
| `scripts/audit_captions.py` | Raw vs deduplicated word counts and words per minute, per video |
| `scripts/process_transcripts.py` | Track selection, parsing, normalization, literal phrase matching |
| `scripts/build_master_corpus.py` | Cross-show corpus, content-type heuristics, editorial overrides |
| `scripts/build_review_site.py` | Self-contained HTML browser for reviewing matches |
| `scripts/discover_ngrams.py` | Exploratory repeated n-gram discovery |
| `scripts/export_site_data.py` | Metadata-only export for publishing |

## Quick start

```bash
python -m unittest discover -s tests -v

# Measure caption overlap before processing
python scripts/audit_captions.py --input captions.zip --show "Show name" --csv outputs/audit.csv

# Process one show (data/glossary_example.csv is a small sample glossary)
python scripts/process_transcripts.py --input captions.zip --show "Show name" \
    --glossary data/glossary_example.csv --output outputs/show-name

# Combine all processed shows
python scripts/build_master_corpus.py --input-root outputs --output outputs/master \
    --overrides metadata/content_overrides.csv

# Browse matches offline
python scripts/build_review_site.py --input outputs/show-name --output outputs/show-name/review.html
```

Captions are expected in yt-dlp's naming format, `Title [VIDEO_ID].lang.vtt`. See [docs/master-corpus.md](docs/master-corpus.md) for the master corpus fields and how to correct content labels.

## Glossary format

`data/glossary_example.csv` is a sample of the full research glossary (171 entries, kept local):

| Column | Meaning |
|---|---|
| `id` | Stable identifier |
| `headword` | Canonical form of the phrase |
| `speaker` | Attributed speaker, including how confident the attribution is |
| `category` | Linguistic or comedic type (catchphrase, vocalization, malapropism, …) |
| `definition` | Short description of use |
| `variants` | Alternative spellings, separated by `|` |

## Methodological limits

- **A caption match is not proof of who spoke.** Guests, background media, and caption errors produce false positives, and speaker diarization is not implemented. Every match needs human review.
- **Literal matching only.** Text is normalized for case, punctuation, and accents, but there is no phonetic or fuzzy matching. That is the intended baseline for evaluating later models.
- **Short phrases (two words or fewer) are matched within a single caption line**, to limit false positives. A short phrase that wraps across a line break is missed (14 matches in the current corpus).
- **Repeated clips.** Compilations and reposts can reuse the same footage, so distinct-video counts are not independent occurrences. Repeated excerpts are flagged for review, not removed.
- **Timestamps are approximate**: they point to the start of the matching caption cue.

## Roadmap

1. Correct content-type labels via `metadata/content_overrides.csv`.
2. Design and pilot a human annotation scheme for match validity and speaker.
3. Use the annotated set to evaluate phrase-discovery and speaker-attribution methods.

## Data and copyright

The repository publishes no caption text. Raw captions, processed transcripts, and cookie files are excluded by `.gitignore`. The public export (`export_site_data.py`) contains only phrase names, counts, and links to the original videos. Unit tests use synthetic captions only.
