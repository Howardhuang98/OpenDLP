import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from camera_session import CameraSession
from simulated_camera import SimulatedCamera
from vision_alignment import VisionAlignment, STAGES, meter_camera


class MeterTests(unittest.TestCase):
    def test_brightness_gain_limits_and_no_signal(self):
        def read(level, ambient=0, seconds=1):
            return meter_camera(Image.new('L', (1280, 1024), level),
                                Image.new('L', (1280, 1024), ambient), seconds)
        self.assertEqual(read(170), dict(exposure_ms=20, gain_db=0))
        self.assertEqual(read(85), dict(exposure_ms=40, gain_db=0))
        self.assertEqual(read(255)['exposure_ms'], 5)
        dim = read(8)
        self.assertEqual(dim['exposure_ms'], 200)
        self.assertTrue(0 < dim['gain_db'] <= 16)
        self.assertEqual(read(20, seconds=.1)['exposure_ms'], 35)
        with self.assertRaisesRegex(ValueError, '过暗'):
            read(3, seconds=.1)
        with self.assertRaisesRegex(ValueError, '环境光'):
            read(225, ambient=220)
        with self.assertRaisesRegex(ValueError, '未测到'):
            read(10, ambient=10)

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

    def refine_to_final(self):
        stage = 'codes'
        actions = []
        while stage != 'final-check':
            actions.append(stage)
            self.assertLessEqual(len(actions), 11)
            result = self.act(stage, refine=True, sigma_camera_px=.1)
            stage = result['next']
        return actions

    def test_iterative_calibration_bounded_preserves_region_saves_and_reloads(self):
        self.refine_to_final()
        draft = self.vision.draft
        region = draft['optimization']['region']
        with self.assertRaisesRegex(ValueError, '三轮验证'):
            self.act('save')
        # Final validation must not call the fitter.
        with patch.object(g, 'fit', side_effect=AssertionError('final must not refit')):
            final = self.act('final-check')
        r = final['record']
        self.assertEqual(r['region'], region)
        self.assertIn(r['refinement']['stop_reason'], ('连续两轮改善不足', '缩小后验证变差', '达到精修轮数上限'))
        if r['refinement']['stop_reason'] == '达到精修轮数上限':
            self.assertEqual(r['refinement']['iteration'], 4)
            self.assertEqual(r['refinement']['projections'], 12)
        self.assertLessEqual(r['refinement']['projections'], 12)
        self.assertEqual(len(r['refinement']['trace']), r['refinement']['iteration']+1)
        self.assertGreater(r['precision']['rms_min_px'], 0)
        self.assertIsNone(self.vision.saved)
        saved = self.act('save')['saved']
        self.assertEqual(saved, VisionAlignment(self.path, simulation=True).status()['saved'])
        self.assertTrue(self.act('recheck')['passed'])

    def test_refinement_rejects_worse_candidates_and_never_trains_on_checks(self):
        for stage in STAGES:
            self.act(stage, refine=True)
        original = self.vision.draft['optimization']['best'].copy()
        original_region = self.vision.draft['optimization']['region']
        real_fit = g.fit
        def bad_fit(*args):
            h = real_fit(*args)
            h[0, 2] += 8
            return h
        for iteration in (1,):
            with patch.object(g, 'fit', side_effect=bad_fit):
                self.act('refine-fit')
            opt = self.vision.draft['optimization']
            for p in opt['train']:
                self.assertTrue(all(g.np.linalg.norm(g.np.asarray(p)-q) > 10 for q in opt['checks']))
            self.act('refine-check')
            self.assertFalse(self.vision.draft['optimization']['trace'][-1]['accepted'])
        self.assertEqual(self.vision.draft['next'], 'final-check')
        final = self.act('final-check')['record']
        self.assertEqual(final['refinement']['best_iteration'], 0)
        self.assertEqual(final['matrix'], original.tolist())
        self.assertEqual(final['region'], original_region)

    def test_final_capture_failure_preserves_old_calibration_and_consumes_stage(self):
        self.calibrate()
        original = self.path.read_bytes()
        self.refine_to_final()
        real = g.synthetic
        def drift(target=None, **kwargs):
            frame = real(target, **kwargs)
            return frame.transform(frame.size, Image.Transform.AFFINE, (1,0,-4,0,1,0))
        with patch.object(g, 'synthetic', side_effect=drift), self.assertRaisesRegex(ValueError, '最终验证'):
            self.act('final-check')
        with self.assertRaises(ValueError):
            self.act('save')
        with self.assertRaisesRegex(ValueError, '按顺序'):
            self.act('final-check')
        self.assertEqual(self.path.read_bytes(), original)

    def test_refinement_limit_even_when_every_round_improves(self):
        for stage in STAGES:
            self.act(stage, refine=True)
        sizes = []
        for iteration in range(1, 5):
            sizes.append(self.vision.draft['optimization']['square_px'])
            self.act('refine-fit')
            with patch.object(g, 'validation_stats', side_effect=[
                    dict(max_px=.5,mean_px=.3,rms_px=.4), dict(max_px=.3,mean_px=.1,rms_px=.2)]):
                result = self.act('refine-check')
            self.assertEqual(result['next'], 'final-check' if iteration==4 else 'refine-fit')
        self.assertEqual(result['progress']['stop_reason'], '达到精修轮数上限')
        self.assertEqual(sizes, [64, 40, 24, 24])
        with self.assertRaisesRegex(ValueError, '按顺序'):
            self.act('refine-fit')
        self.assertLessEqual(self.act('final-check')['progress']['projections'], 12)

    def test_adaptive_camera_limit_skips_undersampled_projection(self):
        self.act('codes', refine=True)
        self.act('squares')
        with patch.object(g, 'camera_target_span', return_value=8):
            response = self.act('crosses')
        self.assertEqual(response['next'], 'final-check')
        self.assertEqual(response['progress']['iteration'], 0)
        self.assertIn('64 px', response['progress']['limit_detail'])
        with self.assertRaisesRegex(ValueError, '按顺序'):
            self.act('refine-fit')
        r = self.act('final-check')['record']
        self.assertEqual(r['refinement']['projections'], 4)
        self.assertEqual(r['refinement']['best_square_px'], 100)
        saved = self.act('save')['saved']
        self.assertEqual(saved, VisionAlignment(self.path, simulation=True).status()['saved'])

    def test_adaptive_blur_rejects_training_and_keeps_incumbent_for_final_check(self):
        for stage in STAGES:
            self.act(stage, refine=True)
        before = self.vision.draft['optimization']
        matrix, count = before['best'].copy(), len(before['train'])
        real = g.synthetic
        def blurred(target=None, **kwargs):
            image = real(target, **kwargs)
            return Image.fromarray(g.cv.GaussianBlur(g.np.asarray(image), (51,51), 12))
        with patch.object(g, 'synthetic', side_effect=blurred):
            result = self.act('refine-fit')
        self.assertEqual(result['next'], 'final-check')
        opt = self.vision.draft['optimization']
        self.assertEqual(len(opt['train']), count)
        self.assertTrue(opt['quality_stop'])
        self.assertIsNone(opt['trace'][-1]['rms_px'])
        self.assertEqual(opt['trace'][-1]['square_px'], 64)
        self.assertEqual(opt['stop_reason'], '小方块识别质量不足')
        r = self.act('final-check')['record']
        self.assertEqual(r['matrix'], matrix.tolist())
        self.assertEqual(r['refinement']['projections'], 5)
        saved = self.act('save')['saved']
        self.assertEqual(saved, VisionAlignment(self.path, simulation=True).status()['saved'])

    def test_adaptive_does_not_recover_camera_or_global_frame_failures(self):
        for stage in STAGES:
            self.act(stage, refine=True)
        with patch.object(g, 'synthetic', side_effect=RuntimeError('camera disconnected')):
            with self.assertRaisesRegex(RuntimeError, 'camera disconnected'):
                self.act('refine-fit')
        self.assertIsNone(self.vision.draft)
        with self.assertRaises(ValueError):
            self.act('final-check')
        with self.assertRaises(ValueError):
            self.act('save')

    def test_adaptive_holds_size_without_significant_gain(self):
        for stage in STAGES:
            self.act(stage, refine=True)
        for i in (1, 2):
            self.assertEqual(self.vision.draft['optimization']['square_px'], 64)
            self.act('refine-fit')
            with patch.object(g, 'validation_stats', side_effect=[
                    dict(max_px=.6,mean_px=.3,rms_px=.5), dict(max_px=.599,mean_px=.3,rms_px=.499)]):
                result = self.act('refine-check')
        self.assertEqual(result['next'], 'final-check')
        self.assertEqual(result['progress']['stop_reason'], '连续两轮改善不足')

    def test_adaptive_rendered_sizes_and_foreshortened_camera_span(self):
        for stage in STAGES:
            self.act(stage, refine=True)
        opt = self.vision.draft['optimization']
        for size in g.TARGET_SIZES:
            image, points = g.refinement_targets(opt['fit_region'], opt['checks'], 1, size)
            self.assertEqual(image.histogram()[255], len(points)*size*size)
            for x, y in points:
                roi = image.crop((int(x)-70,int(y)-70,int(x)+71,int(y)+71))
                left, top, right, bottom = roi.getbbox()
                self.assertEqual((right-left,bottom-top), (size,size))
        point = [(80,50)]
        self.assertAlmostEqual(g.camera_target_span(g.np.eye(3), point, 64),64)
        shear = g.np.asarray([[1.,8.,0],[0,1.,0],[0,0,1.]])
        self.assertAlmostEqual(g.camera_target_span(shear, point, 64),64/(65**.5))
        self.assertLess(g.camera_target_span(shear, point, 64), g.MIN_TARGET_CAMERA_PX)

    def test_precision_model_known_scale_and_assumption_not_measured_accuracy(self):
        region = [[100,100],[300,100],[300,300],[100,300]]
        h = g.np.diag([2.,4.,1.])
        a = g.precision_estimate(h, region, .1)
        expected = .1*((1/2)**2+(1/4)**2)**.5
        self.assertAlmostEqual(a['rms_min_px'], expected)
        self.assertAlmostEqual(a['rms_max_px'], expected)
        b = g.precision_estimate(h, region, .2)
        self.assertAlmostEqual(b['rms_max_px'], 2*a['rms_max_px'])
        self.assertAlmostEqual(a['raster_rms_px'], (1/6)**.5)
        for sigma in (0, 3, float('nan'), True):
            with self.assertRaises(ValueError):
                self.act('codes', refine=True, sigma_camera_px=sigma)

    def test_cancel_during_refinement_cannot_save_or_continue(self):
        self.refine_to_final()
        self.camera.revoke()
        with self.assertRaises(PermissionError):
            self.act('final-check')
        with self.assertRaises(PermissionError):
            self.act('save')
        self.assertFalse(self.path.exists())

    def test_real_refinement_path_reuses_consent_parameters_and_checks_device(self):
        capture = Mock(side_effect=lambda target, manual, opts, owned:
                       (g.synthetic(target), 'fixed-camera', g.synthetic()))
        self.vision = VisionAlignment(acquire=capture)
        params = dict(refine=True, confirm_uv=True, seconds=1, pwm=42, sigma_camera_px=.2)
        for stage in STAGES:
            self.act(stage, **params)
        with self.assertRaisesRegex(ValueError, '参数已改变'):
            self.act('refine-fit', **dict(params, pwm=43))
        self.assertEqual(capture.call_count, 3)
        with self.assertRaisesRegex(ValueError, '按顺序'):
            self.act('refine-fit', **params)
        stage = 'codes'
        while stage != 'save':
            result = self.act(stage, **params)
            stage = result['next']
        for args in capture.call_args_list:
            self.assertEqual(args.args[2][1:3], (1, 42))
        self.assertEqual(result['record']['precision']['sigma_camera_px'], .2)
        self.assertFalse(self.act('save')['saved']['simulation'])

    def test_meter_once_and_freeze_camera_and_uv_until_save(self):
        def fake(target, manual, opts, owned):
            frame, dark = g.synthetic(target), g.synthetic()
            if opts[0] == 'meter':
                frame, dark = frame.point(lambda v:v/24), dark.point(lambda v:v/24)
            return frame, 'fixed', dark
        capture = Mock(side_effect=fake)
        self.vision = VisionAlignment(self.path, acquire=capture)
        params = dict(auto_meter=True, confirm_uv=True, seconds=1, pwm=45, refine=True)
        with self.assertRaisesRegex(ValueError, '按顺序'):
            self.act('codes', **params)
        result = self.act('meter', **params)
        settings = result['camera_settings']
        self.assertGreater(settings['gain_db'], 0)
        self.assertEqual(capture.call_args.args[1], dict(exposure_ms=20, gain_db=0))
        self.assertEqual(capture.call_args.args[2], ('meter', 1, 45, None))
        with self.assertRaisesRegex(ValueError, '已使用'):
            self.act('meter', **params)
        while result['next'] != 'save':
            self.assertLess(capture.call_count, 13)
            result = self.act(result['next'], **params)
            self.assertEqual(capture.call_args.args[1], settings)
            self.assertEqual(capture.call_args.args[2][1:], (1, 45, 'fixed'))
            self.assertEqual(result['progress']['projections'], capture.call_count)
            self.assertEqual(result['progress']['max_projections'], 13)
        saved = self.act('save')['saved']
        self.assertEqual(saved['metered_camera'], settings)
        self.assertEqual(saved, VisionAlignment(self.path).status()['saved'])

    def test_meter_rejects_missing_consent_and_parameter_changes(self):
        capture = Mock(side_effect=lambda target, *_: (g.synthetic(target), 'fixed', g.synthetic()))
        self.vision = VisionAlignment(acquire=capture)
        params = dict(auto_meter=True, confirm_uv=True, seconds=1, pwm=40)
        with self.assertRaisesRegex(ValueError, '确认'):
            self.act('meter', **dict(params, confirm_uv=False))
        capture.assert_not_called()
        for change in (dict(pwm=41), dict(seconds=2), dict(refine=True),
                       dict(manual=dict(exposure_ms=1, gain_db=0))):
            self.camera.revoke()
            self.session = self.camera.dispatch('/api/camera/session', dict(action='open', confirm=True, share=True),
                                                lambda: False, 'client')['session']
            self.act('meter', **params)
            with self.assertRaisesRegex(ValueError, '参数已改变'):
                self.act('codes', **dict(params, **change))
            self.assertIsNone(self.vision.draft)
        self.assertEqual(capture.call_count, 4)

    def test_perspective_precision_jacobian_matches_finite_difference(self):
        h = g.np.asarray([[.7,.04,30],[.02,.8,20],[.0001,.00008,1.]])
        region = [[300,300],[1000,300],[1000,900],[300,900]]
        sigma = .1
        estimate = g.precision_estimate(h, region, sigma)
        inverse = g.np.linalg.inv(h)
        values = []
        for point in region:
            camera = g.project(h, [point])[0]
            columns = []
            for direction in ([.001,0],[0,.001]):
                delta = g.np.asarray(direction)
                columns.append((g.project(inverse,[camera+delta])[0]-g.project(inverse,[camera-delta])[0])/.002)
            values.append(sigma*float(g.np.linalg.norm(columns)))
        self.assertLessEqual(estimate['rms_min_px'], min(values)+1e-8)
        self.assertGreaterEqual(estimate['rms_max_px'], max(values)-1e-8)

    def test_quick_recheck_uses_saved_mapping_without_writing_or_fitting(self):
        with self.assertRaisesRegex(ValueError, '保存视觉标定'):
            self.act('recheck')
        self.calibrate()
        original = self.path.read_bytes()
        self.act('photo')
        with patch.object(g, 'fit', side_effect=AssertionError('must not refit')):
            result = self.act('recheck')
        self.assertTrue(result['passed'], result)
        self.assertGreaterEqual(result['count'], 9)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertIsNone(self.vision.shot)

    def test_quick_recheck_reports_drift_not_a_new_calibration(self):
        self.calibrate()
        original = self.path.read_bytes()
        real = g.synthetic
        def drift(target=None, **kwargs):
            frame = real(target, **kwargs)
            return frame.transform(frame.size, Image.Transform.AFFINE, (1,0,-4,0,1,0))
        with patch.object(g, 'synthetic', side_effect=drift):
            result = self.act('recheck')
        self.assertFalse(result['passed'])
        self.assertGreater(result['max_px'], result['tolerance'])
        self.assertEqual(self.path.read_bytes(), original)

    def test_quick_recheck_hardware_requires_consent_and_same_device(self):
        self.calibrate()
        self.vision.simulation = False
        self.vision.acquire = Mock()
        with self.assertRaisesRegex(ValueError, '确认白纸'):
            self.act('recheck')
        self.vision.acquire.assert_not_called()
        self.vision.acquire.return_value = (g.synthetic(), 'other-device', g.synthetic())
        with self.assertRaisesRegex(ValueError, '相机与标定'):
            self.act('recheck', confirm_uv=True, seconds=1, pwm=50)

    def test_manual_correspondences_save_reload_and_independent_validation(self):
        h, _, _ = g.coarse(g.difference(g.synthetic(g.targets('codes')[0]), g.synthetic()))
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

    def test_partial_charuco_and_radial_correction_through_saved_workflow(self):
        # Render a distorted sensor with OpenCV's inverse model, independent
        # of the coefficient solver. Only part of the board is in this camera.
        real = g.synthetic
        yy, xx = g.np.indices(g.SENSOR[::-1], g.np.float32)
        pixels = g.np.stack((xx, yy), axis=-1).reshape(-1, 1, 2)
        for k in (-.06, .08):
            coords = g.cv.undistortPointsIter(pixels, g.K, g.np.array([k,0.,0.,0.]), None, g.K,
                                              (3, 20, 1e-5)).reshape(*g.SENSOR[::-1], 2)
            def distorted(*args, **kwargs):
                frame = real(*args, **kwargs)
                return Image.fromarray(g.cv.remap(g.np.asarray(frame), coords, None, g.cv.INTER_LINEAR,
                                                   borderMode=g.cv.BORDER_REPLICATE))
            with self.subTest(k=k), patch.object(g, 'synthetic', side_effect=distorted):
                first = self.act('codes')
                model = first['radial']
                self.assertTrue(12 <= model['corners'] < 128)
                self.assertAlmostEqual(model['k1'], k, delta=.001)
                self.assertLess(model['after_px'], .2)
                self.assertGreater(model['before_px'], 1)
                with patch.object(g, 'radial_fit', side_effect=AssertionError('must use frozen model')):
                    self.act('squares')
                    result = self.act('crosses')
                    self.assertLess(result['max_px'], .4)
                    self.assertEqual(self.act('save')['saved']['radial'], model)
                    self.vision = VisionAlignment(self.path, simulation=True)
                    self.assertTrue(self.act('recheck')['passed'])
                    with patch.object(g, 'rectify', wraps=g.rectify) as rectified:
                        self.assertIn('photo', self.act('photo'))
                        photo = g.np.asarray(rectified.call_args.args[0], float)
                        reference = g.np.asarray(real(sample=True), float)
                        self.assertLess(g.np.abs(photo-reference)[100:-100,100:-100].mean(), 2.)
                    scale = self.act('scale', dx=10, dy=8)
                    self.assertAlmostEqual(scale['sx'], .04, delta=.0001)
                    self.assertAlmostEqual(scale['sy'], .04, delta=.0001)
                manual = self.act('manual-frame')
                self.assertEqual(manual['radial'], model)
                self.assertEqual(len(manual['targets']), 76)

    def test_old_and_corrupt_models_never_silently_use_uncorrected_alignment(self):
        self.calibrate()
        record = json.loads(self.path.read_text())
        self.assertEqual(record['radial']['k1'], 0.)
        legacy = dict(record, schema=1)
        legacy.pop('radial')
        for invalid in [legacy, dict(record, radial=None),
                        *(dict(record, radial=dict(record['radial'], k1=k)) for k in (True, -.2, 1, float('nan')))]:
            content = json.dumps(invalid)
            self.path.write_text(content)
            self.vision = VisionAlignment(self.path, simulation=True)
            self.assertIsNone(self.vision.saved)
            self.assertIn('去畸变', self.vision.warning)
            with self.assertRaisesRegex(ValueError, '先保存'):
                self.act('photo')
            self.assertEqual(self.path.read_text(), content)

    def test_insufficient_radial_coverage_and_outlier_are_rejected(self):
        points = g.np.array([(x,y) for x in range(200,1200,180) for y in range(150,920,180)], float)
        with self.assertRaisesRegex(ValueError, '分布不足'):
            g.radial_fit(points, points*.15 + [500,400])
        shifted = points.copy()
        shifted[5] += 12
        with self.assertRaisesRegex(ValueError, '残差过大'):
            g.radial_fit(points, shifted)

    def test_missing_contrast_saturation_and_occlusion(self):
        dark = g.synthetic()
        for image in (dark, Image.new('L',g.SENSOR,255), Image.new('L',(640,512))):
            with self.assertRaises(ValueError):
                g.difference(image,dark)
        with self.assertRaises(ValueError):
            g.coarse(g.np.zeros((1024,1280),dtype='uint8'))
        h, _, _ = g.coarse(g.difference(g.synthetic(g.targets('codes')[0]),dark))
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
