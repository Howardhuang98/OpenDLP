"""Manual calibration: exact pixels, validation and persisted observations."""
import json
from pathlib import Path
import tempfile
import unittest

from app_settings import Settings
from calibration_workflow import evaluate_manual
from image_preview import render_image, verify_preview


def observation():
    return dict(name='Manual test', plane='Test plane', date='2026-12-19',
                x_px=1920, y_px=1080, x_mm=96, y_mm=54, measured=True,
                workflow=dict(version=1, method='manual', target='four-cross-v1',
                              verification=dict(x_mm=48.1, y_mm=27.1, tolerance_percent=1)))


class CalibrationTests(unittest.TestCase):
    def test_fixed_centres_and_spans(self):
        for stage, span in [('measure', (1920, 1080)), ('verify', (960, 540))]:
            image, meta = render_image(dict(source='calibration', calibration_stage=stage))
            target = meta['calibration_target']
            self.assertEqual(image.size, (2560, 1440))
            self.assertEqual(meta['origin'], [0, 0])
            self.assertFalse(meta['clipped'])
            a, b, c, d = [target['points'][p] for p in 'ABCD']
            self.assertEqual((b[0]-a[0], c[1]-a[1]), span)
            self.assertEqual((d[0]-c[0], d[1]-b[1]), span)
            for x, y in [a, b, c, d]:
                for offset in range(-24, 25):
                    self.assertEqual(image.getpixel((x+offset, y)), 255)
                    self.assertEqual(image.getpixel((x, y+offset)), 255)
                self.assertEqual(image.getpixel((x+3, y+3)), 0)
            self.assertLess(meta['lit_percent'], 2)

    def test_fixed_target_rejects_transform_upload_and_bad_stage(self):
        payload = dict(source='calibration', calibration_stage='measure')
        for bad in [dict(payload, editor={'scale': 100}), dict(payload, editor={'x': 1}),
                    dict(payload, image='data'), dict(payload, calibration_stage='wrong')]:
            with self.assertRaises(ValueError):
                render_image(bad)

    def test_preview_hash_mandatory_and_verify_target_different(self):
        payload = dict(source='calibration', calibration_stage='measure')
        _, meta = render_image(payload)
        with self.assertRaises(ValueError):
            verify_preview(payload, meta)
        payload['expected_image_sha256'] = meta['sha256']
        verify_preview(payload, meta)
        _, verify_meta = render_image(dict(source='calibration', calibration_stage='verify'))
        self.assertNotEqual(meta['sha256'], verify_meta['sha256'])
        with self.assertRaises(ValueError):
            verify_preview(payload, verify_meta)

    def test_independent_axes_and_unrounded_threshold(self):
        report = evaluate_manual(96, 64.8, 48, 32.4, 1)
        self.assertAlmostEqual(report['sx'], .05)
        self.assertAlmostEqual(report['sy'], .06)
        self.assertTrue(report['passed'])
        self.assertFalse(evaluate_manual(96, 54, 48.48001, 27, 1)['passed'])
        for bad in [0, -1, float('nan'), float('inf'), True, '96']:
            with self.assertRaises(ValueError):
                evaluate_manual(bad, 54, 48, 27, 1)
        for bad in [0, 11, True]:
            with self.assertRaises(ValueError):
                evaluate_manual(96, 54, 48, 27, bad)

    def test_save_reload_and_legacy_compatibility(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'settings.json'
            settings = Settings(path, simulated=True)
            result = settings.update(dict(revision=0, section='calibration', value=observation()))
            self.assertTrue(result['simulation'])
            self.assertTrue(result['calibration']['verification_report']['passed'])
            self.assertEqual(Settings(path).public()['calibration'], result['calibration'])
            raw = json.loads(path.read_text())['calibration']
            self.assertNotIn('verification_report', raw)
            self.assertNotIn('sx', raw)
            legacy = observation();del legacy['workflow']
            settings.update(dict(revision=1, section='calibration', value=legacy))
            self.assertIsNone(Settings(path).error)

    def test_failed_or_forged_record_preserves_old_calibration(self):
        settings = Settings()
        settings.update(dict(revision=0, section='calibration', value=observation()))
        before = settings.public()
        cases = []
        for key, value in [('version', True), ('method', 'camera'), ('target', 'unknown')]:
            bad = observation();bad['workflow'][key] = value;cases.append(bad)
        bad = observation();bad['x_px'] = 1900;cases.append(bad)
        bad = observation();bad['workflow']['verification']['x_mm'] = 60;cases.append(bad)
        bad = observation();bad['workflow']['verification']['passed'] = True;cases.append(bad)
        for bad in cases:
            with self.assertRaises(ValueError):
                settings.update(dict(revision=1, section='calibration', value=bad))
            self.assertEqual(settings.public(), before)
        with self.assertRaises(RuntimeError):
            settings.update(dict(revision=0, section='calibration', value=observation()))


if __name__ == '__main__':
    unittest.main()
