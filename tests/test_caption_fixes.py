import csv
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from vtt_clean import parse_vtt, raw_word_count  # noqa: E402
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
        self.assertEqual(bmc.guess_relationship("Revisiting a Classic Episode")[0], "repost")
        self.assertEqual(bmc.guess_relationship("An Ordinary Episode Title")[0], "unknown")

    EPISODES = {("UNHhhh", "aaaaaaaaaaa"): {"episode_key": "unhhhh:aaaaaaaaaaa",
                                            "content_type": "short", "source_relationship": "unknown"}}

    @staticmethod
    def _write(path, cols, rows):
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows({c: "" for c in cols} | r for r in rows)

    @staticmethod
    def _read(path):
        with path.open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    def _hit(self, gid, start):
        return {"show": "UNHhhh", "glossary_id": gid, "video_id": "aaaaaaaaaaa", "start_seconds": start}

    def test_review_queue_keeps_stale_annotations_only(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "unhhhh").mkdir()
            self._write(root / "unhhhh" / "phrase_occurrences.csv", bmc.HIT_FIELDS, [self._hit("g1", "20.0")])
            target = root / "master_review_queue.csv"
            self._write(target, bmc.REVIEW_FIELDS, [
                {"show": "UNHhhh", "glossary_id": "g1", "video_id": "bbbbbbbbbbb",
                 "start_seconds": "100.0", "editorial_decision": "keep"},
                {"show": "UNHhhh", "glossary_id": "g1", "video_id": "bbbbbbbbbbb",
                 "start_seconds": "200.0", "editorial_decision": "unreviewed"},
            ])
            total, stale = bmc.merge_review_queue(root, target, self.EPISODES, (("UNHhhh", "unhhhh"),))
            self.assertEqual((total, stale), (2, 1))
            rows = self._read(target)
            self.assertEqual([r["start_seconds"] for r in rows], ["20.0", "100.0"])  # numeric sort
            self.assertEqual(rows[1]["editorial_decision"], "keep")
            self.assertEqual(rows[1]["row_status"], "stale_upstream")
            self.assertFalse((root / "master_review_queue.csv.tmp").exists())

    def test_review_queue_picks_up_new_matches_on_rerun(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "unhhhh").mkdir()
            occurrences = root / "unhhhh" / "phrase_occurrences.csv"
            target = root / "master_review_queue.csv"
            sources = (("UNHhhh", "unhhhh"),)
            # The per-show queue is written once and never updated; it must not limit the master queue.
            self._write(root / "unhhhh" / "review_queue.csv", bmc.REVIEW_FIELDS,
                        [self._hit("g1", "20.0") | {"editorial_decision": "unreviewed"}])
            self._write(occurrences, bmc.HIT_FIELDS, [self._hit("g1", "20.0")])
            bmc.merge_review_queue(root, target, self.EPISODES, sources)
            rows = self._read(target)
            rows[0]["editorial_decision"] = "accepted"
            self._write(target, list(rows[0]), rows)
            # Rerun after the glossary gained an entry.
            self._write(occurrences, bmc.HIT_FIELDS, [self._hit("g1", "20.0"), self._hit("g2", "45.0")])
            total, stale = bmc.merge_review_queue(root, target, self.EPISODES, sources)
            self.assertEqual((total, stale), (2, 0))
            rows = {r["glossary_id"]: r for r in self._read(target)}
            self.assertEqual(rows["g1"]["editorial_decision"], "accepted")
            self.assertEqual(rows["g2"]["editorial_decision"], "unreviewed")
            self.assertEqual(rows["g2"]["row_status"], "current")

    def test_review_queue_carries_per_show_decisions(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "unhhhh").mkdir()
            self._write(root / "unhhhh" / "phrase_occurrences.csv", bmc.HIT_FIELDS, [self._hit("g1", "20.0")])
            self._write(root / "unhhhh" / "review_queue.csv", bmc.REVIEW_FIELDS,
                        [self._hit("g1", "20.0") | {"editorial_decision": "rejected", "reviewer_notes": "guest"}])
            target = root / "master_review_queue.csv"
            bmc.merge_review_queue(root, target, self.EPISODES, (("UNHhhh", "unhhhh"),))
            row = self._read(target)[0]
            self.assertEqual((row["editorial_decision"], row["reviewer_notes"]), ("rejected", "guest"))


if __name__ == "__main__":
    unittest.main()
