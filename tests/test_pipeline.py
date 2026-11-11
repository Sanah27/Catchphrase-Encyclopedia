import csv
import importlib.util
import tempfile
from pathlib import Path
import unittest
import zipfile

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'process_transcripts.py'
spec = importlib.util.spec_from_file_location('process_transcripts', SCRIPT)
import sys
pipeline = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pipeline
spec.loader.exec_module(pipeline)

SAMPLE = '''WEBVTT
Kind: captions
Language: en

00:00:00.200 --> 00:00:01.500
- Bong bong bong,

00:00:01.500 --> 00:00:03.000
beat it up!

00:00:03.200 --> 00:00:04.000
- I'm Mary.

00:00:03.200 --> 00:00:04.000
- I'm Mary.
'''

class PipelineTests(unittest.TestCase):
    def test_seconds(self):
        self.assertAlmostEqual(pipeline.seconds('00:01:02.345'), 62.345)
        self.assertAlmostEqual(pipeline.seconds('01:02.345'), 62.345)
        self.assertIsNone(pipeline.seconds('bad'))

    def test_normalize(self):
        self.assertEqual(pipeline.normalize('BONG—bong, Beat it up!'), 'bong bong beat it up')
        self.assertEqual(pipeline.normalize("I’m Mary’s friend."), 'im marys friend')

    def test_parse_and_dedup(self):
        cues = pipeline.parse_vtt(SAMPLE)
        self.assertEqual(len(cues), 3)
        self.assertEqual(cues[0].start, 0.2)

    def test_cross_cue_and_boundary(self):
        cues = pipeline.parse_vtt(SAMPLE)
        patterns = [{'id':'p1','headword':'Bong bong bong, beat it up!',
                     'spelling':'Bong bong bong, beat it up!', 'norm':'bong bong bong beat it up', 'ambiguous':False},
                    {'id':'p2','headword':'mar', 'spelling':'mar', 'norm':'mar', 'ambiguous':True}]
        hits = pipeline.find_literal_matches(cues, patterns, 'ABCDEFGHIjk', 'Test', 'Test show')
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]['match_scope'], 'adjacent_cues')
        self.assertTrue(hits[0]['youtube_url_at_time'].endswith('&t=0s'))

    def test_end_to_end_zip(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            archive = d / 'input.zip'
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('Show/An Example [ABCDEFGHIjk].en.vtt', SAMPLE)
                z.writestr('Show/An Example [ABCDEFGHIjk].en-US.vtt', SAMPLE)
            glossary = d / 'glossary.csv'
            with glossary.open('w', encoding='utf-8', newline='') as f:
                w = csv.writer(f);w.writerow(['id','headword','variants','category'])
                w.writerow(['p1','Bong bong bong, beat it up!','','vocalization'])
            out = d / 'out'
            report = pipeline.process(archive, glossary, out, 'Test Show')
            self.assertEqual(report['vtt_files_found'], 2)
            self.assertEqual(report['unique_videos_with_english_tracks'], 1)
            self.assertEqual(report['literal_match_candidates'], 1)
            self.assertTrue((out / 'review_queue.csv').exists())
            self.assertTrue((out / 'transcript_cues.csv').exists())
            # Human annotations are not clobbered by running the pipeline again.
            (out / 'review_queue.csv').write_text('MANUAL EDIT', encoding='utf-8')
            pipeline.process(archive, glossary, out, 'Test Show')
            self.assertEqual((out / 'review_queue.csv').read_text(encoding='utf-8'), 'MANUAL EDIT')

if __name__ == '__main__':
    unittest.main()
