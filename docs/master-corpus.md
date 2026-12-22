# Master corpus builder

Run from the repository root, **after** processing each show with `scripts/process_transcripts.py`:

```bat
python scripts\build_master_corpus.py --input-root outputs --output outputs\master --overrides metadata\content_overrides.csv
```

No new Python packages are required. The script reads the existing outputs for `i-like-to-watch`, `bald-and-beautiful`, and `unhhhh`. It does not download anything.

## Output files (local only; covered by `.gitignore`)

- `master_episodes.csv` — one row for each source/video pair, with content-type *guesses* and editorial overrides.
- `master_cues.csv` — all original processed subtitle cues, unchanged, with source metadata added. This is a **large** CSV.
- `master_phrase_occurrences.csv` — all literal-match candidates, including source metadata.
- `master_phrase_summary.csv` — counts by candidate phrase and show; all glossary entries represented.
- `master_review_queue.csv` — the file for human review decisions and speaker notes. One row per phrase match, rebuilt on every run from each show's `phrase_occurrences.csv`, so new matches always appear. Existing decisions are carried over from this file, then from any per-show `review_queue.csv`. Back up annotations before changing the processing pipeline.
- `possible_repeated_excerpts.csv` — identical long caption excerpts matched to the same glossary entry in multiple video records. **Potential review leads only**; identical jokes can also be said independently, and segmentation/transcription differences can hide copied clips.
- `master_summary.json` — total counts and important interpretation limits.

No rows are removed: full episodes, Shorts, promos, compilations, and live videos stay in the corpus.

## Correcting content labels

Edit `metadata/content_overrides.csv` in Excel, Google Sheets, or a text editor. It has these columns:

```csv
show,video_id,content_type,source_relationship,notes
UNHhhh,AAAAAAAAAAA,short,excerpt,Confirmed against original full episode
```

The example has a **fake video ID**, so do not paste it as an actual row. Use video IDs listed in `outputs\master\master_episodes.csv`.

Allowed `content_type` values: `full_episode`, `short`, `compilation`, `promo`, `live`, `unknown`.

Allowed `source_relationship` values: `original`, `excerpt`, `repost`, `unknown`.

If you know only the content type, leave `source_relationship` blank; the program sets it to `unknown`. Don't mark a clip `original` simply because it is uploaded by the official channel. A Short can also be an excerpt, and original utterances can be repeated independently.

The `content_type_basis` field reveals whether a label came from a **title heuristic**, a **duration heuristic** (≤180 s → `short`, ≥1,200 s → `full_episode`, used only when the title gives no signal) or a **manual override**; neither titles nor durations reliably tell full episodes from clips. The only relationship guess is `repost` for titles containing "Revisiting" (`relationship_basis = title_heuristic`); everything else stays `unknown` until overridden.

## Methodological caveats

- Rolling auto-caption overlap must be removed upstream (`scripts/vtt_clean.py`); check with `scripts/audit_captions.py`. Even after that, cue counts are not counts of independent spoken sentences.
- Annotated rows in `master_review_queue.csv` that a reprocessing run no longer produces are kept and marked `row_status = stale_upstream`; unannotated ones are dropped. Decisions are matched by show, glossary entry, video and start time, so a change that shifts timestamps will mark earlier decisions stale.
- `matched_variant` can be an ordinary phrase or name, not a real catchphrase; do not treat matches as verified.
- Speakers remain unverified; guest and background-media speech can appear.
- The exact-repeated-excerpt output is **not** a complete audio/video near-duplicate detector.
- To identify *distinct original* occurrences rigorously later, cluster source clips using human-validated timestamps plus audio/video comparison. Do not delete source clips from the raw collection.
- `master_cues.csv`, raw ZIPs, cookie exports, and long copyrighted quotations must stay out of the public repository. The existing `.gitignore` excludes `outputs/`.

## Testing

```bat
python -m unittest discover -s tests -v
```
