"""Synthetic tests only: no third-party caption files are committed."""
import csv
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import sys

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'build_master_corpus.py'
spec = importlib.util.spec_from_file_location('build_master_corpus', SCRIPT)
master = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = master
spec.loader.exec_module(master)


def save_csv(path, headers, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=headers)
        w.writeheader()
        w.writerows(rows)


def read_csv(path):
    with path.open('r', newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


class MasterCorpusTests(unittest.TestCase):
    def test_title_hints_conservative(self):
        self.assertEqual(master.guess_type('New #UNHhhh #shorts!')[0], 'short')
        self.assertEqual(master.guess_type('UNHhhh: Best Of 2026')[0], 'compilation')
        self.assertEqual(master.guess_type('UNHhhh Ep. 42: Work')[0], 'full_episode')
        self.assertEqual(master.guess_type('The Bald and the Beautiful with Katya')[0], 'unknown')
        self.assertEqual(master.guess_type('A Streaming Pile of UNHhhh LIVE')[0], 'live')

    def test_reuse_requires_long_match_and_multiple_video_records(self):
        shared = 'My very strange long invented silly sentence contains words in exactly this order again'
        data = [{'show':'UNHhhh', 'video_id':'AAAAAAAAAAA', 'glossary_id':'x', 'headword':'head',
                 'transcript_excerpt':shared, 'youtube_url_at_time':'https://youtu.be/x'},
                {'show':'UNHhhh', 'video_id':'BBBBBBBBBBB', 'glossary_id':'x', 'headword':'head',
                 'transcript_excerpt':shared, 'youtube_url_at_time':'https://youtu.be/y'},
                {'show':'UNHhhh', 'video_id':'CCCCCCCCCCC', 'glossary_id':'x', 'headword':'head',
                 'transcript_excerpt':'hello', 'youtube_url_at_time':'https://youtu.be/z'}]
        flagged = master.potential_repeated_excerpts(data, 12)
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0]['matching_video_records'], 2)
        self.assertIn('manual_review_required', flagged[0]['interpretation'])

    def test_full_build_and_review_preservation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'outputs'
            excerpt = 'My very strange long invented silly sentence contains words in exactly this order again'
            for index, (show, slug) in enumerate(master.SOURCES):
                video_id = f'{index+1:011d}'
                title = 'UNHhhh #shorts laugh' if slug == 'unhhhh' else 'Ordinary show title'
                ep = {key: '' for key in master.EP_FIELDS}
                ep.update(show=show, video_id=video_id, video_title=title,
                          youtube_url='https://www.youtube.com/watch?v='+video_id,
                          language_track='en', cue_count='1', approx_words='14')
                cue = {key: '' for key in master.CUE_FIELDS}
                cue.update(show=show, video_id=video_id, video_title=title,
                           cue_index='0', text=excerpt, start_seconds='10.0', end_seconds='20.0')
                hit = {key: '' for key in master.HIT_FIELDS}
                hit.update(show=show, video_id=video_id, video_title=title,
                           glossary_id='UC-1', headword='Strange', start_seconds='10.0',
                           transcript_excerpt=excerpt, youtube_url_at_time='https://www.youtube.com/?t=10')
                review = {key: '' for key in master.REVIEW_FIELDS}
                review.update(show=show, video_id=video_id, glossary_id='UC-1',
                              headword='Strange', start_seconds='10.0', editorial_decision='unreviewed')
                phrase_summary = {key: '' for key in master.SUMMARY_FIELDS}
                phrase_summary.update(show=show, glossary_id='UC-1', headword='Strange',
                                      category='expression', caption_matches='1', distinct_videos='1')
                save_csv(root / slug / 'episodes.csv', master.EP_FIELDS, [ep])
                save_csv(root / slug / 'transcript_cues.csv', master.CUE_FIELDS, [cue])
                save_csv(root / slug / 'phrase_occurrences.csv', master.HIT_FIELDS, [hit])
                save_csv(root / slug / 'phrase_summary.csv', master.SUMMARY_FIELDS, [phrase_summary])
                save_csv(root / slug / 'review_queue.csv', master.REVIEW_FIELDS, [review])
            overrides = Path(temp) / 'overrides.csv'
            save_csv(overrides, ['show','video_id','content_type','source_relationship','notes'],
                     [{'show':'UNHhhh','video_id':'00000000003','content_type':'short',
                       'source_relationship':'excerpt', 'notes':'audio checked'}])
            out = root / 'master'
            result = master.build(root, out, overrides)
            self.assertEqual(result['video_records'], 3)
            self.assertEqual(result['caption_cues'], 3)
            self.assertEqual(result['literal_match_candidates'], 3)
            self.assertEqual(result['glossary_entries'], 1)
            self.assertEqual(result['possible_repeated_excerpts_needing_review'], 1)
            episodes = read_csv(out / 'master_episodes.csv')
            self.assertEqual(next(x for x in episodes if x['show'] == 'UNHhhh')['source_relationship'], 'excerpt')
            summary = read_csv(out / 'master_phrase_summary.csv')
            self.assertEqual(summary[0]['distinct_shows'], '3')
            self.assertEqual(summary[0]['caption_match_candidates'], '3')
            reviews = read_csv(out / 'master_review_queue.csv')
            reviews[0]['editorial_decision'] = 'accepted'
            reviews[0]['reviewer_notes'] = 'I verified this locally'
            save_csv(out / 'master_review_queue.csv', list(reviews[0]), reviews)
            # A rerun must retain the human annotation.
            master.build(root, out, overrides)
            preserved = read_csv(out / 'master_review_queue.csv')
            self.assertEqual(preserved[0]['editorial_decision'], 'accepted')
            self.assertEqual(preserved[0]['reviewer_notes'], 'I verified this locally')


if __name__ == '__main__':
    unittest.main()
