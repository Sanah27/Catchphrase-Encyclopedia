#!/usr/bin/env python3
"""WebVTT parsing with YouTube rolling auto-caption deduplication.

YouTube auto-generated tracks display two lines at a time. Each new line is
written once with inline word timings (<00:00:01.230><c> word</c>), then
repeated untagged in the next cue as the display scrolls, with ~10 ms
"transition" cues in between. Counting every cue's text therefore counts most
speech two or three times.

parse_vtt() keeps each spoken line once:
  * rolling files (detected by inline timestamp tags): skip transition cues
    shorter than min_cue_seconds; keep a line if it carries inline timings
    (newly written words) or is not one of the last two lines already kept.
  * other files (manual captions): only exact duplicate cues are dropped.

Standard library only, Python 3.10+.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import html
import re

_TS = r"(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})"
TIMING_RE = re.compile(rf"^\s*{_TS}\s*-->\s*{_TS}")
INLINE_TS_RE = re.compile(r"<(?:\d+:)?\d{2}:\d{2}[.,]\d{3}>")
TAG_RE = re.compile(r"<[^>]*>")


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def _seconds(h, m, s, ms) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def clean_line(line: str) -> str:
    line = TAG_RE.sub("", line)
    line = html.unescape(line).replace("\u00a0", " ")
    return " ".join(line.split())


def parse_blocks(raw: str) -> list[tuple[float, float, list[str]]]:
    """Return (start, end, raw text lines) per cue.

    Per the WebVTT spec a cue ends at the first truly empty line. YouTube auto
    tracks put a single-space line inside cues, so splitting on whitespace-only
    lines would lose text; this parser does not.
    """
    lines = raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    i = 0
    while i < len(lines):
        m = TIMING_RE.match(lines[i])
        if not m:
            i += 1
            continue
        g = m.groups()
        start, end = _seconds(*g[:4]), _seconds(*g[4:])
        i += 1
        text = []
        while i < len(lines) and lines[i] != "" and not TIMING_RE.match(lines[i]):
            text.append(lines[i])
            i += 1
        blocks.append((start, end, text))
    return blocks


def is_rolling(raw: str) -> bool:
    return INLINE_TS_RE.search(raw) is not None


def parse_vtt(raw: str, min_cue_seconds: float = 0.05) -> list[Cue]:
    rolling = is_rolling(raw)
    out: list[Cue] = []
    recent: list[str] = []
    seen_exact: set[tuple[float, float, str]] = set()
    for start, end, lines in parse_blocks(raw):
        if rolling:
            if end - start < min_cue_seconds:
                continue
            for raw_line in lines:
                text = clean_line(raw_line)
                if not text:
                    continue
                if INLINE_TS_RE.search(raw_line) is None and text in recent:
                    continue
                out.append(Cue(start, end, text))
                recent = (recent + [text])[-2:]
        else:
            text = " ".join(t for t in (clean_line(x) for x in lines) if t)
            if not text or (start, end, text) in seen_exact:
                continue
            seen_exact.add((start, end, text))
            out.append(Cue(start, end, text))
    return out


def raw_word_count(raw: str) -> int:
    """Naive count over every cue line, no deduplication (for auditing)."""
    return sum(len(clean_line(x).split()) for _, _, lines in parse_blocks(raw) for x in lines)


def merge_nearby_hits(hits: list[dict], window_seconds: float = 5.0) -> list[dict]:
    """Collapse matches of the same glossary entry in the same video that start
    within window_seconds of the first hit in a cluster. Keeps the earliest hit
    and records merged_count. Note: a phrase genuinely said twice within the
    window also becomes one hit.
    """
    groups = defaultdict(list)
    for h in hits:
        groups[(h.get("show", ""), h["video_id"], h["glossary_id"])].append(h)
    result = []
    for items in groups.values():
        items.sort(key=lambda h: float(h["start_seconds"]))
        anchor = None
        for h in items:
            t = float(h["start_seconds"])
            if anchor is not None and t - float(anchor["start_seconds"]) <= window_seconds:
                anchor["merged_count"] += 1
                continue
            anchor = {**h, "merged_count": 1}
            result.append(anchor)
    result.sort(key=lambda h: (h.get("show", ""), h["video_id"], float(h["start_seconds"]), h["glossary_id"]))
    return result
