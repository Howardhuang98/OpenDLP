import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from camera_session import CameraSession
from simulated_camera import SimulatedCamera
from vision_alignment import VisionAlignment, STAGES

try:
    import vision_geometry as g
except ImportError:
    g = None


@unittest.skipUnless(g, 'optional ArUco/NumPy not installed')
class VisionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'vision.json'
        self.camera = CameraSession(threading.Lock(), SimulatedCamera())
        self.session = self.camera.dispatch('/api/camera/session', dict(action='open', confirm=True, share=True),
                                            lambda: False, 'client')['session']
        self.vision = VisionAlignment(self.path, simulation=True)

    def act(self, action, **kwargs):
        params = dict(session=self.session, action=action, tolerance=1)
        params.update(kwargs)
        return self.vision.dispatch(self.camera, params, lambda: False, 'client')

    def calibrate(self):
        for stage in STAGES:
            self.act(stage)
        return self.act('save')['saved']

    def test_manual_correspondences_save_reload_and_independent_validation(self):
        h, _ = g.coarse(g.difference(g.synthetic(g.targets('codes')[0]), g.synthetic()))
        def pairs(points):
            return g.np.c_[points, g.project(h, points)].tolist()
        fits = pairs([(800, 400), (1700, 400), (1700, 1000), (800, 1000)])
        checks = pairs([(850, 450), (1650, 450), (1650, 950), (850, 950), (1250, 700)])
        with self.assertRaises(ValueError):
            self.act('manual-fit', fit_points=fits, check_points=checks)
        self.act('manual-frame')
        bad = [p[:] for p in checks]
        bad[0][2] += 20
        with self.assertRaisesRegex(ValueError, '验证误差'):
            self.act('manual-fit', fit_points=fits, check_points=bad)
        result = self.act('manual-fit', fit_points=fits, check_points=checks)
        self.assertLess(result['record']['max_px'], .001)
        self.assertIsNone(self.vision.saved)
        saved = self.act('save')['saved']
        self.assertEqual(saved['method'], 'manual')
        self.assertEqual(saved, VisionAlignment(self.path, simulation=True).status()['saved'])
        self.assertIn('jpeg', self.act('photo'))

    def test_size_from_known_board_not_from_camera_pixels_alone(self):
        with self.assertRaises(ValueError):
            self.act('scale', dx=10, dy=8)
        self.calibrate()
        original = self.vision.saved.copy()
        result = self.act('scale', dx=10, dy=8)
        self.assertAlmostEqual(result['sx'], .04, places=4)
        self.assertAlmostEqual(result['sy'], .04, places=4)
        self.assertEqual(self.vision.saved, original)
        with self.assertRaises(ValueError):
            self.act('scale', dx=0, dy=8)

    def test_manual_points_reject_out_of_frame_nonfinite_and_repeated_checks(self):
        self.act('manual-frame')
        for values in ([], [[1, 2, 3, 4]]*4, [[800,400,200,200],[1700,400,1000,200],[1700,1000,1000,800],[800,1000,200,float('nan')]]):
            with self.assertRaises(ValueError):
                self.act('manual-fit', fit_points=values, check_points=values)

    def test_reload_reset_and_independent_validation_failure(self):
        saved = self.calibrate()
        self.assertLess(saved['coverage'], 50)
        self.assertFalse(VisionAlignment(self.path).saved)
        self.assertEqual(VisionAlignment(self.path, simulation=True).status()['saved'], saved)
        self.act('codes', tolerance=.01)
        self.act('squares')
        with self.assertRaisesRegex(ValueError,'验证最大误差'):
            self.act('crosses')
        with self.assertRaises(ValueError):
            self.act('save', matrix=[[1]])
        self.assertEqual(self.vision.status()['saved'], saved)
        corrupt = json.loads(self.path.read_text())
        corrupt['matrix'] = [[0]*3]*3
        self.path.write_text(json.dumps(corrupt))
        self.assertFalse(VisionAlignment(self.path, simulation=True).saved)
        self.act('reset', confirm=True)
        self.assertFalse(self.path.exists())

    def test_missing_contrast_saturation_and_occlusion(self):
        dark = g.synthetic()
        for image in (dark, Image.new('L',g.SENSOR,255), Image.new('L',(640,512))):
            with self.assertRaises(ValueError):
                g.difference(image,dark)
        with self.assertRaises(ValueError):
            g.coarse(g.np.zeros((1024,1280),dtype='uint8'))
        h,_ = g.coarse(g.difference(g.synthetic(g.targets('codes')[0]),dark))
        target,points = g.targets('squares',h)
        x,y = map(int,points[0])
        target.paste(0,(x-60,y-60,x+60,y+60))
        with self.assertRaises(ValueError):
            g.measure(g.difference(g.synthetic(target),dark),h,points)

    def test_ownership_permission_and_cancel_during_capture(self):
        fake = Mock()
        self.vision = VisionAlignment(acquire=fake)
        with self.assertRaises(PermissionError):
            self.act('codes',session='wrong')
        with self.assertRaises(ValueError):
            self.act('codes')
        with self.assertRaises(ValueError):
            self.act('codes',confirm_uv=True,pwm=42,seconds=4)
        fake.assert_not_called()
        def frame(target, manual, opts, owned):
            with self.camera.lock:
                self.assertTrue(owned())
                self.assertTrue(self.camera.inflight)
                self.camera.revoke()
            return g.synthetic(target), 'serial', g.synthetic()
        fake.side_effect = frame
        with self.assertRaises(RuntimeError):
            self.act('codes',confirm_uv=True,pwm=42,seconds=1)
        self.assertFalse(self.camera.inflight)
        self.assertIsNone(self.vision.draft)

    def test_expiry_device_change_and_outside_region_warning(self):
        self.calibrate()
        token = self.act('photo')['photo']
        def verify(im):
            meta = dict(source='upload')
            self.vision.verify(dict(vision_photo=token, expected_image_sha256='checked'), im, meta, 'client')
            return meta
        im = Image.new('L', g.CANVAS)
        im.putpixel((1280,720),255)
        self.assertNotIn('vision_warning', verify(im))
        im.putpixel((2,2),1)
        meta = verify(im)
        self.assertIn('vision', meta)
        self.assertIn('仍可曝光', meta['vision_warning'])
        with self.assertRaisesRegex(ValueError, '非空'):
            verify(Image.new('L', g.CANVAS))
        with patch('vision_alignment.time.monotonic', return_value=self.vision.shot[2]+1):
            with self.assertRaisesRegex(ValueError,'失效'):
                verify(im)
        self.vision.saved['device'] = 'other'
        with self.assertRaisesRegex(ValueError,'相机'):
            self.act('photo')

    def test_single_consent_parameters_and_failed_round_not_replayed(self):
        def acquire(target, manual, opts, owned):
            return g.synthetic(target), 'camera', g.synthetic()
        fake = Mock(side_effect=acquire)
        self.vision = VisionAlignment(acquire=fake)
        params = dict(confirm_uv=True, pwm=40, seconds=1)
        self.act('codes', **params)
        with self.assertRaisesRegex(ValueError, '参数已改变'):
            self.act('squares', **dict(params,pwm=41))
        with self.assertRaisesRegex(ValueError, '按顺序'):
            self.act('squares', **params)
        fake.assert_called_once()
        for stage in STAGES:
            self.act(stage, **params)
        self.assertIsNone(self.vision.saved)
        self.assertFalse(self.act('save')['saved']['simulation'])
        self.assertEqual(fake.call_count, 4)
