import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from exposure_history import ExposureHistory, history_response, StorageError


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name)/'history.sqlite3'
        self.history = ExposureHistory(self.path)
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(lambda: self.history.close())
        self.image = Image.new('L', (2560, 1440), 123)
        self.job = dict(seconds=1, frames=60, pwm=10, image_meta={'source': 'test', 'editor': {'scale': 50}},
                        calibration={'sx': 0.1, 'sy': 0.2}, password='DO NOT SAVE', image='private source path')

    def test_exact_snapshot_persistence_and_secret_exclusion(self):
        identity = self.history.begin(self.image, self.job)
        self.job['calibration']['sx'] = 9
        with Image.open(io.BytesIO(self.history.get(identity, 'image'))) as image:
            self.assertEqual(image.tobytes(), self.image.tobytes())
        with Image.open(io.BytesIO(self.history.get(identity, 'thumbnail'))) as image:
            self.assertEqual(image.size, (320, 180))
        config = self.history.get(identity)['config']
        self.assertEqual(config['calibration']['sx'], 0.1)
        self.assertNotIn('password', config)
        self.assertNotIn('image', config)
        self.history.finish('completed')
        self.history.close()
        self.history = ExposureHistory(self.path)
        self.assertEqual(self.history.get(identity)['state'], 'completed')

    def test_restart_marks_unfinished_unknown_not_completed(self):
        identity = self.history.begin(self.image, self.job)
        self.history.close()
        self.history = ExposureHistory(self.path)
        self.assertEqual(self.history.get(identity)['state'], 'interrupted')
        self.assertTrue(self.history.get(identity)['error'])

    def test_second_server_cannot_recover_a_live_owners_records(self):
        identity = self.history.begin(self.image, self.job)
        with self.assertRaises(StorageError):
            ExposureHistory(self.path)
        self.assertEqual(self.history.get(identity)['state'], 'running')

    def test_delete_active_rejected_and_finished_removed(self):
        identity = self.history.begin(self.image, self.job)
        with self.assertRaises(RuntimeError):
            self.history.delete(identity)
        self.history.finish('stopped')
        self.assertEqual(self.history.get(identity)['state'], 'stopped')
        self.history.delete(identity)
        for asset in (None, 'image', 'thumbnail'):
            with self.assertRaises(FileNotFoundError):
                self.history.get(identity, asset)
        self.assertEqual(self.history.list()['records'], [])

    def test_cursor_pagination_stable_when_new_record_arrives(self):
        identities = []
        for _ in range(23):
            identities.append(self.history.begin(Image.new('L', (2, 2)), self.job))
            self.history.finish('completed')
        first = self.history.list()
        self.assertEqual(len(first['records']), 20)
        self.history.begin(self.image, self.job)
        self.history.finish('failed', 'worker error')
        second = self.history.list(first['next'])
        self.assertEqual([row['id'] for row in second['records']], list(reversed(identities[:3])))
        self.assertIsNone(second['next'])

    def test_invalid_paths_and_cursors(self):
        for identity in ('../settings.json', '', None, 'a'*31, 'g'*32):
            with self.assertRaises(ValueError):
                self.history.delete(identity)
        for cursor in ('bad', '-1', '0', str(2**64)):
            with self.assertRaises(ValueError):
                self.history.list(cursor)
        with self.assertRaises(FileNotFoundError):
            history_response(self.history, '/api/history/'+'a'*32+'/config/extra')

    def test_failed_transaction_does_not_start_record(self):
        with self.assertRaises(ValueError):
            self.history.begin(self.image, dict(self.job, seconds=float('nan')))
        self.assertIsNone(self.history.active_id)
        self.assertEqual(self.history.list()['records'], [])


if __name__ == '__main__':
    unittest.main()
