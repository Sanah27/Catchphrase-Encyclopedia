import csv
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from vtt_clean import merge_nearby_hits, parse_vtt, raw_word_count  # noqa: E402
import build_master_corpus as bmc  # noqa: E402

# Shape of a YouTube auto-generated track: inline word timings, a single-space
# line inside cues, 10 ms transition cues, and each line repeated as it scrolls.
ROLLING = """WEBVTT
Kind: captions
Language: en

00:00:00.000 --> 00:00:02.350 align:start position:0%
 
hello<00:00:00.320><c> everyone</c><00:00:00.640><c> welcome</c>

00:00:02.350 --> 00:00:02.360 align:start position:0%
hello everyone welcome
 

00:00:02.360 --> 00:00:05.110 align:start position:0%
hello everyone welcome
to<00:00:02.560><c> the</c><00:00:02.800><c> show</c>

00:00:05.110 --> 00:00:05.120 align:start position:0%
to the show
 

00:00:05.120 --> 00:00:07.000 align:start position:0%
to the show
yeah

00:00:07.000 --> 00:00:07.010 align:start position:0%
yeah
 

00:00:07.010 --> 00:00:09.000 align:start position:0%
yeah
it's<00:00:07.200><c> a</c><00:00:07.400><c> &amp;</c><00:00:07.600><c> b</c>
"""

MANUAL = """WEBVTT

1
00:00:01.000 --> 00:00:03.000
Hello everyone.

2
00:00:03.000 --> 00:00:05.000
Hello everyone.

00:00:03.000 --> 00:00:05.000
Hello everyone.
"""


class VttCleanTests(unittest.TestCase):
    def test_rolling_lines_kept_once(self):
        cues = parse_vtt(ROLLING)
        self.assertEqual([c.text for c in cues],
                         ["hello everyone welcome", "to the show", "yeah", "it's a & b"])
        self.assertEqual(cues[1].start, 2.36)

    def test_rolling_inflation_is_measured(self):
        clean = sum(len(c.text.split()) for c in parse_vtt(ROLLING))
        self.assertEqual(clean, 11)
        self.assertGreater(raw_word_count(ROLLING), 2 * clean)

    def test_manual_keeps_genuine_repeats_drops_exact_duplicate_cue(self):
        cues = parse_vtt(MANUAL)
        self.assertEqual([c.text for c in cues], ["Hello everyone.", "Hello everyone."])

    def test_merge_nearby_hits(self):
        hits = [
            {"show": "S", "video_id": "v", "glossary_id": "g1", "start_seconds": "10.0"},
            {"show": "S", "video_id": "v", "glossary_id": "g1", "start_seconds": "12.4"},
            {"show": "S", "video_id": "v", "glossary_id": "g1", "start_seconds": "30.0"},
            {"show": "S", "video_id": "v", "glossary_id": "g2", "start_seconds": "11.0"},
        ]
        merged = merge_nearby_hits(hits, 5.0)
        self.assertEqual(len(merged), 3)
        first = next(h for h in merged if h["glossary_id"] == "g1" and h["start_seconds"] == "10.0")
        self.assertEqual(first["merged_count"], 2)


class BuilderFixTests(unittest.TestCase):
    def test_duration_fallback(self):
        self.assertEqual(bmc.guess_type("Bottoms, Babies, & Blood Pressure", 3600.0)[0], "full_episode")
        self.assertEqual(bmc.guess_type("A girl's best friend", 45.0), ("short", "duration_heuristic"))
        self.assertEqual(bmc.guess_type("Something", None), ("unknown", "unknown"))
        self.assertEqual(bmc.guess_type("Watch it on #WOWPresentsPlus", 400.0)[0], "promo")

    def test_iltw_react_to_is_full_episode(self):
        title = "Drag Queens Trixie Mattel & Katya React to Ratched ｜ I Like to Watch ｜ Netflix"
        self.assertEqual(bmc.guess_type(title, 923.0, "I Like to Watch"), ("full_episode", "title_heuristic"))
        # Only applies to I Like to Watch; same words in another show fall through to duration.
        self.assertEqual(bmc.guess_type("Katya Reacts to Trixie React to Things", 923.0, "UNHhhh"), ("unknown", "unknown"))
        self.assertEqual(bmc.guess_type(title, 923.0), ("unknown", "unknown"))

    def test_unhhhh_numbered_title_is_full_episode(self):
        self.assertEqual(bmc.guess_type("UNHhhh 96： ＂Gaming＂ with Trixie Mattel", 733.0, "UNHhhh"),
                         ("full_episode", "title_heuristic"))
        self.assertEqual(bmc.guess_type("UNHhhh 137: I'm Sick Part 1", 765.0)[0], "full_episode")
        # A number without the colon is not enough.
        self.assertEqual(bmc.guess_type("UNHhhh 2026 recap", 765.0), ("unknown", "unknown"))

    def test_unhhhh_editors_is_compilation(self):
        self.assertEqual(bmc.guess_type("From the UNHhhh Editors - Why R Humans： ＂Money＂", 904.0, "UNHhhh"),
                         ("compilation", "title_heuristic"))
        # Must start the title.
        self.assertEqual(bmc.guess_type("A Note From the UNHhhh Editors", 904.0), ("unknown", "unknown"))

    def test_revisiting_hint(self):
        self.assertEqual(bmc.guess_relationship("Revisiting the Comedic Genius of Macy Rodman")[0], "repost")
        self.assertEqual(bmc.guess_relationship("Hard Turds Only")[0], "unknown")

    def test_review_queue_keeps_stale_annotations_and_missing_videos(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            slug = "unhhhh"
            (root / slug).mkdir()
            cols = bmc.REVIEW_FIELDS
            with (root / slug / "review_queue.csv").open("w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                w.writerow({c: "" for c in cols} | {"show": "UNHhhh", "glossary_id": "g1",
                                                    "video_id": "aaaaaaaaaaa", "start_seconds": "20.0"})
            target = root / "master_review_queue.csv"
            with target.open("w", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                w.writerow({c: "" for c in cols} | {"show": "UNHhhh", "glossary_id": "g1",
                                                    "video_id": "bbbbbbbbbbb", "start_seconds": "100.0",
                                                    "editorial_decision": "keep"})
            episodes = {("UNHhhh", "aaaaaaaaaaa"): {"episode_key": "unhhhh:aaaaaaaaaaa",
                                                    "content_type": "short", "source_relationship": "unknown"}}
            total, stale = bmc.merge_review_queue(root, target, episodes, (("UNHhhh", slug),))
            self.assertEqual((total, stale), (2, 1))
            with target.open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["start_seconds"] for r in rows], ["20.0", "100.0"])  # numeric sort
            self.assertEqual(rows[1]["editorial_decision"], "keep")
            self.assertEqual(rows[1]["row_status"], "stale_upstream")
            self.assertFalse((root / "master_review_queue.csv.tmp").exists())


if __name__ == "__main__":
    unittest.main()
