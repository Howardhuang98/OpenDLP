"""Bounded planar calibration; camera pixels never enter the exposure renderer."""
import base64
from datetime import datetime, timezone
import io
import json
import math
import secrets
import time

from PIL import Image, ImageChops, ImageDraw
from camera_session import validate
from image_preview import CANVAS

STAGES = ('codes', 'squares', 'crosses')
REFINEMENT_STAGES = ('refine-fit', 'refine-check', 'final-check')
MAX_REFINEMENTS = 4
MAX_PROJECTIONS = 3 + 2*MAX_REFINEMENTS + 1


def geometry():
    try:
        import vision_geometry
        return vision_geometry
    except ImportError as exc:
        raise ValueError('视觉对位需要 NumPy 和带 ArUco 的 OpenCV') from exc


def number(value, low, high, label):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f'{label}应在 {low}–{high} 之间')
    return value


def preview(image):
    out = io.BytesIO()
    image.reduce(2).save(out, 'JPEG', quality=90)
    return base64.b64encode(out.getvalue()).decode('ascii')


def meter_camera(frame, dark, seconds):
    """Estimate a single fixed setting from a 20 ms, 0 dB board exposure."""
    if frame.size != (1280, 1024) or dark.size != frame.size:
        raise ValueError('测光帧尺寸不匹配')
    # Average Bayer cells in small tiles. Ignore isolated bright pixels and
    # use the board response above ambient, not the mean of the black squares.
    light, background = frame.reduce(4), dark.reduce(4)
    def percentile(image, fraction):
        remaining = image.width*image.height*fraction
        for level, count in enumerate(image.histogram()):
            remaining -= count
            if remaining <= 0:
                return level
    signal = percentile(ImageChops.subtract(light, background), .95)
    highlight = percentile(light, .999)
    if signal < 3:
        raise ValueError('未测到有效棋盘亮度，请检查投影、白纸和相机视野')
    # Prefer exposure over gain. Keep headroom for transfer during PRINT_ACTIVE.
    factor = min(170/signal, 220/highlight)
    if highlight >= 250:
        factor = min(factor, .25)  # Clipped samples give only a lower bound.
    elif signal*factor < 45:
        raise ValueError('环境光过强，棋盘对比度不足，请遮光后重试')
    effective = 20*factor
    exposure = min(effective, 200, seconds*350)
    gain = min(16, 20*math.log10(effective/exposure))
    if signal*exposure/20*10**(gain/20) < 40 and highlight < 250:
        raise ValueError('棋盘过暗，当前投影窗口内无法取得足够对比度')
    return dict(exposure_ms=round(exposure, 2), gain_db=round(gain, 2))


class VisionAlignment:
    def __init__(self, path=None, *, simulation=False, acquire=None):
        self.path, self.simulation, self.acquire = path, simulation, acquire
        self.saved = self.draft = self.shot = None
        self.meter_owner = None
        self.warning = ''
        if path and path.exists():
            try:
                record = json.loads(path.read_text(encoding='utf8'))
                self.check(record)
                self.saved = record
            except (ValueError, TypeError, KeyError, IndexError, OverflowError, OSError) as exc:
                self.warning = '无法使用原标定，请重新标定：' + str(exc)

    def check(self, r):
        g = geometry()
        if 'metered_camera' in r:
            validate(dict(purpose='snapshot', manual=r['metered_camera']))
        h = g.np.asarray(r['matrix'], float)
        k = g.coefficient(r)
        if (r['simulation'] is not self.simulation or not r['device']
                or not r['id'] or not isinstance(r['plane'], str) or r['sensor'] != list(g.SENSOR)
                or r['canvas'] != list(CANVAS) or h.shape != (3, 3) or not g.np.isfinite(h).all()
                or g.np.linalg.det(h) <= 1e-12
                or (r.get('method') == 'manual' and (r.get('fit_count', 0) < 4 or r.get('check_count', 0) < 4))
                or (r.get('method') != 'manual' and (r['codes'] < 4 or r['squares'] < 9 or r['crosses'] < 9))
                or not 0 <= r['max_px'] <= r['tolerance'] <= 10 or not .01 <= r['tolerance']
                or not 0 < r['coverage'] <= 100):
            raise ValueError('标定参数不匹配')
        poly = r['region']
        if (not isinstance(poly, list) or not 3 <= len(poly) <= 64
                or any(not isinstance(p, list) or len(p) != 2 or not 0 <= p[0] < 2560 or not 0 <= p[1] < 1440 for p in poly)
                or g.area(poly) < 80000 or any(not (0 <= x < 1280 and 0 <= y < 1024)
                                               for x, y in g.project(h, poly))
                or any(not (0 <= x < 1280 and 0 <= y < 1024)
                       for x, y in g.raw_points(g.project(h, poly), k))):
            raise ValueError('有效区不正确')
        if r.get('method') == 'iterative':
            p, refinement = r.get('precision'), r.get('refinement')
            if not isinstance(p, dict) or not isinstance(refinement, dict):
                raise ValueError('缺少精修精度结果')
            if (p.get('model') != 'camera-centroid-jacobian-v1'
                    or not .01 <= p.get('sigma_camera_px', 0) <= 2
                    or not 0 <= p.get('rms_min_px', -1) <= p.get('rms_max_px', -1) < 1e6
                    or not 0 <= r.get('rms_px', -1) <= r['max_px']+1e-9
                    or not 0 <= r.get('mean_px', -1) <= r['max_px']+1e-9
                    or not 0 <= refinement.get('iteration', -1) <= MAX_REFINEMENTS
                    or not 0 <= refinement.get('best_iteration', -1) <= refinement['iteration']
                    or refinement.get('projections') != (4 + 2*refinement['iteration']
                        - int(refinement.get('quality_stop', False)) + int('metered_camera' in r))
                    or refinement.get('stop_reason') not in ('连续两轮改善不足', '达到精修轮数上限',
                        '相机采样尺寸达到下限', '小方块识别质量不足', '缩小后验证变差')
                    or not isinstance(refinement.get('trace'), list)
                    or len(refinement['trace']) != refinement['iteration']+1):
                raise ValueError('精修精度结果不正确')

    def status(self):
        public = {k: v for k, v in (self.saved or {}).items() if k != 'device'}
        return dict(saved=public or None, warning=self.warning, enabled=self.simulation or bool(self.acquire))

    def commit(self, record):
        if self.path:
            if record:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps(record, allow_nan=False), encoding='utf8')
                tmp.replace(self.path)
            else:
                self.path.unlink(missing_ok=True)
        self.saved, self.shot, self.draft, self.warning = record, None, None, ''
        return self.status()

    def dispatch(self, camera, data, unavailable, peer=None):
        action = data.get('action')
        def owned():
            return (camera.owner and camera.owner == data.get('session') and camera.peer == peer
                    and camera.clock() < camera.deadline and camera.share)
        with camera.lock:
            if action == 'status':
                return self.status()
            if not self.simulation and not self.acquire:
                raise PermissionError('请先在设备端启用视觉对位')
            if not owned():
                raise PermissionError('需要独占相机会话及传图授权')
            if camera.inflight or unavailable():
                raise RuntimeError('设备或相机忙，请稍后再试')
            if action == 'reset' and data.get('confirm') is True:
                return self.commit(None)
            if action == 'save':
                draft = self.draft
                if not draft or draft['owner'] != camera.owner or draft.get('next') != 'save':
                    raise ValueError('请先完成三轮验证')
                self.check(draft['record'])
                return self.commit(draft['record'])
            if action not in ('meter', *STAGES, *REFINEMENT_STAGES, 'photo', 'manual-frame', 'manual-fit', 'scale', 'recheck'):
                raise ValueError('无效的视觉对位操作')
            if action == 'manual-fit' and (not self.draft or self.draft['owner'] != camera.owner or self.draft.get('next') != 'manual-fit'):
                raise ValueError('请先拍摄手动标定图')
            if action == 'meter':
                if self.meter_owner == camera.owner:
                    raise ValueError('本次测光已使用，请重新开始标定')
                self.meter_owner = camera.owner
            if action == 'codes' and self.meter_owner == camera.owner and data.get('auto_meter') is not True:
                raise ValueError('测光后标定参数已改变，请重新开始')
            if action in ('meter', 'codes', 'photo', 'manual-frame', 'recheck'):
                self.shot = None
            after_meter = action == 'codes' and data.get('auto_meter') is True
            if action in ('meter', 'codes', 'manual-frame') and not after_meter:
                self.draft = None
            draft = self.draft
            if after_meter or action in (*STAGES[1:], *REFINEMENT_STAGES):
                if not draft or draft['owner'] != camera.owner or draft['next'] != action:
                    raise ValueError('请按顺序重新标定')
                # Consume each step once; a failed round cannot be replayed as another UV pulse.
                self.draft = None
            if action in ('photo', 'scale', 'recheck') and not self.saved:
                raise ValueError('请先保存视觉标定')
            camera.inflight = True
            camera.deadline = camera.clock()+15
            camera.plane = None
        try:
            try:
                result, pending = self.process(action, data, draft, owned)
            except (ArithmeticError, RuntimeError, ValueError, OSError):
                raise
            except Exception as exc:
                raise ValueError('无法识别标定图，请检查相机画面与 OpenCV 环境') from exc
            with camera.lock:
                if not owned() or unavailable():
                    raise RuntimeError('标定已取消或相机会话失效')
                if action == 'photo':
                    self.shot = (result['photo'], peer, time.monotonic()+600)
                elif action not in ('scale', 'recheck'):
                    self.draft = pending
                return result
        finally:
            with camera.lock:
                camera.inflight = False

    def process(self, action, data, draft, owned):
        g = geometry()
        manual = data.get('manual', {'exposure_ms': 20, 'gain_db': 0})
        validate(dict(purpose='snapshot', manual=manual))
        if action == 'recheck':
            r = self.saved
            target, points = g.targets('crosses', r['matrix'], r['region'])
            if self.simulation:
                frame, dark, device = g.synthetic(target), g.synthetic(), 'simulated'
            else:
                if data.get('confirm_uv') is not True:
                    raise ValueError('请确认白纸已放好并允许一次复核投影')
                seconds = number(data.get('seconds'), .1, 3, '复核时间（秒）')
                pwm = number(data.get('pwm'), 1, 1023, 'PWM')
                if type(pwm) is not int:
                    raise ValueError('PWM 必须是整数')
                frame, device, dark = self.acquire(target, manual, ('recheck', seconds, pwm, r['device']), owned)
            if device != r['device']:
                raise ValueError('相机与标定时不一致，请重新标定')
            k = g.coefficient(r)
            diff = g.undistort(g.difference(frame, dark), k)
            _, errors = g.measure(diff, g.np.asarray(r['matrix']), points, True)
            maximum = float(errors.max())
            return dict(calibration_id=r['id'], checked_at=datetime.now(timezone.utc).isoformat(),
                        passed=math.isfinite(maximum) and maximum <= r['tolerance'], max_px=maximum,
                        mean_px=float(errors.mean()), tolerance=r['tolerance'], count=len(points),
                        points=points, errors_px=errors.tolist(), jpeg=preview(g.undistort(frame, k))), None
        if action == 'manual-fit':
            r = dict(draft['record'])
            fit_points = g.point_pairs(data.get('fit_points'))
            check_points = g.point_pairs(data.get('check_points'))
            # Separate observations are required; fitting residuals alone are not validation.
            if any(g.np.linalg.norm(p[:2]-q[:2]) < 1 for p in fit_points for q in check_points):
                raise ValueError('验证点不能重复拟合点')
            h = g.fit(fit_points[:, :2], fit_points[:, 2:])
            region = g.hull(check_points[:, :2])
            fit_region = g.hull(fit_points[:, :2])
            if any(g.cv.pointPolygonTest(fit_region, tuple(map(float, p)), False) < 0 for p in region):
                raise ValueError('验证点应位于拟合点包围的区域内')
            error = g.np.linalg.norm(g.project(g.np.linalg.inv(h), check_points[:, 2:])-check_points[:, :2], axis=1)
            r.update(matrix=h.tolist(), region=region.tolist(), footprint=g.overlap(h, g.coefficient(r)).tolist(),
                     max_px=float(error.max()), coverage=round(g.area(region)*100/math.prod(CANVAS), 1),
                     method='manual', fit_count=len(fit_points), check_count=len(check_points),
                     correspondences=dict(fit=fit_points.tolist(), check=check_points.tolist()),
                     created=datetime.now(timezone.utc).isoformat())
            if r['max_px'] > r['tolerance']:
                raise ValueError(f"验证误差 {r['max_px']:.3f} px 超出 {r['tolerance']} px")
            self.check(r)
            return dict(record={k:v for k,v in r.items() if k != 'device'}), dict(draft, record=r, next='save')
        if action == 'scale':
            dx = number(data.get('dx'), .01, 1000, 'X 间距（mm）')
            dy = number(data.get('dy'), .01, 1000, 'Y 间距（mm）')
            tolerance = number(data.get('tolerance_percent', 1), .01, 10, '尺寸误差（%）')
            if self.simulation:
                frame, device = g.synthetic_board(), 'simulated'
            else:
                frame, device, _ = self.acquire(None, manual, None, owned)
            if device != self.saved['device'] or frame.size != g.SENSOR:
                raise ValueError('相机与视觉标定不一致')
            frame = g.undistort(frame, g.coefficient(self.saved))
            result = g.scale_board(frame, self.saved['matrix'], dx, dy, tolerance)
            return dict(result, jpeg=preview(frame), plane=self.saved['plane']), None
        if action == 'photo':
            r = self.saved
            if self.simulation:
                frame, device = g.synthetic(sample=True), 'simulated'
            else:
                frame, device, _ = self.acquire(None, manual, None, owned)
            if device != r['device'] or frame.size != g.SENSOR:
                raise ValueError('相机与标定时不一致，请重新标定')
            frame = g.undistort(frame, g.coefficient(r))
            return dict(self.status(), jpeg=preview(g.rectify(frame, r['matrix'])),
                        photo=secrets.token_urlsafe(24)), None
        first = action in ('meter', 'manual-frame') or (action == 'codes' and not draft)
        if action == 'meter' and (data.get('auto_meter') is not True or 'manual' in data):
            raise ValueError('请确认自动测光并关闭本次手动参数')
        if first:
            plane = data.get('plane', '曝光平面')
            if not isinstance(plane, str) or not 1 <= len(plane.strip()) <= 48:
                raise ValueError('请填写工作面名称（最多 48 字）')
            draft = dict(owner=data['session'], manual=manual, record=dict(
                schema=2, simulation=self.simulation, sensor=list(g.SENSOR), canvas=list(CANVAS),
                id=secrets.token_hex(12), plane=plane.strip(),
                tolerance=number(data.get('tolerance'), .01, 10, '最大误差（px）')))
            if action in ('meter', 'codes') and data.get('refine') is True:
                draft['optimization'] = dict(iteration=0, stale=0, trace=[], projections=0,
                    sigma_camera_px=number(data.get('sigma_camera_px', .1), .01, 2, '相机定位噪声假设（px）'))
        else:
            draft = dict(draft, record=dict(draft['record']))
            if 'metered_camera' in draft['record']:
                if (data.get('auto_meter') is not True or 'manual' in data
                        or (data.get('refine') is True) != ('optimization' in draft)):
                    raise ValueError('测光后标定参数已改变，请重新开始')
                manual = draft['manual']
        r = draft['record']
        opt = draft.get('optimization')
        if action in REFINEMENT_STAGES:
            if not opt or opt['projections'] >= MAX_PROJECTIONS:
                raise ValueError('精修次数已用完，请重新开始标定')
            if action == 'refine-fit':
                if opt['iteration'] >= MAX_REFINEMENTS:
                    raise ValueError('已达到精修轮数上限')
                opt['iteration'] += 1
                target, points = g.refinement_targets(opt['fit_region'], opt['checks'], opt['iteration'], opt['square_px'])
            else:
                points = opt['checks']
                target = g.cross_targets(points)
        else:
            k = 0. if action in ('meter', 'codes', 'manual-frame') else g.coefficient(r)
            target, points = g.targets('codes' if action in ('meter', 'manual-frame') else action,
                                       draft.get('h'), draft.get('points'), k)
        if self.simulation:
            seconds = 1
            frame, device, dark = g.synthetic(target), 'simulated', g.synthetic()
        else:
            if data.get('confirm_uv') is not True:
                raise ValueError('请确认自动标定投影')
            seconds = number(data.get('seconds'), .1, 3, '单轮时间（秒）')
            pwm = number(data.get('pwm'), 1, 1023, 'PWM')
            if type(pwm) is not int:
                raise ValueError('PWM 必须是整数')
            if first:
                draft['light'] = (seconds, pwm)
            elif draft['light'] != (seconds, pwm) or draft['manual'] != manual:
                raise ValueError('标定参数已改变，请重新确认后开始')
            frame, device, dark = self.acquire(target, draft['manual'], (action, seconds, pwm, r.get('device')), owned)
        if not device or r.get('device', device) != device:
            raise ValueError('相机身份改变，请重新标定')
        if action == 'meter':
            settings = meter_camera(frame, dark, seconds)
            validate(dict(purpose='snapshot', manual=settings))
            r.update(device=device, metered_camera=settings)
            draft.update(manual=settings, next='codes')
            if opt is not None:
                opt['metered'] = True
            return dict(stage='meter', next='codes', camera_settings=settings, jpeg=preview(frame)), draft
        if opt is not None:
            opt['projections'] += 1
        diff = g.difference(frame, dark)
        if action in ('codes', 'manual-frame'):
            r['device'] = device
            draft['h'], r['codes'], r['radial'] = g.coarse(diff)
        k = g.coefficient(r)
        frame = g.undistort(frame, k)
        if action == 'manual-frame':
            # Labels are added after detection, never projected over the board.
            draw = ImageDraw.Draw(frame)
            for index, (x, y) in enumerate(g.project(draft['h'], points)):
                if 0 <= x < frame.width and 0 <= y < frame.height:
                    draw.text((x, y+14), str(index), anchor='mt', font_size=19,
                              fill=255, stroke_width=2, stroke_fill=0)
            return dict(jpeg=preview(frame), targets=points, sensor=list(g.SENSOR),
                        radial=r['radial']), dict(draft, next='manual-fit')
        result = dict(stage=action, jpeg=preview(frame), radial=r['radial'])
        if action != 'codes':
            diff = g.undistort(diff, k)
        if action in REFINEMENT_STAGES:
            return self.refine(action, diff, points, draft, result)
        if action != 'codes':
            draft['h'], errors, observed = g.measure(diff, draft['h'], points, action == 'crosses', observations=True)
            r[action] = len(points)
            result['max_px'] = float(errors.max())
            if action == 'squares':
                draft['points'] = points
                r['fit_px'] = result['max_px']
                if opt is not None:
                    opt.update(train=list(points), observed=observed.tolist(), fit_region=g.hull(points).tolist())
            else:
                if opt is not None:
                    stats = g.validation_stats(draft['h'], points, observed)
                    opt.update(best=draft['h'], reference=draft['h'].copy(), checks=points,
                               region=g.hull(points).tolist(), best_iteration=0, best_count=len(opt['train']),
                               square_px=100, best_square_px=100)
                    opt['trace'].append(dict(iteration=0, accepted=True, fit_count=len(opt['train']), square_px=100, **stats))
                    self.queue_refinement(draft, shrink=True)
                    return dict(result, count=len(points), next=draft['next'],
                                progress=self.refinement_progress(opt), **{k:v for k,v in stats.items() if k != 'max_px'}), draft
                if not math.isfinite(result['max_px']) or result['max_px'] > r['tolerance']:
                    raise ValueError(f"验证最大误差 {result['max_px']:.3f} px 超出 {r['tolerance']} px，请重新标定")
                r.update(matrix=draft['h'].tolist(), region=g.hull(points).tolist(),
                         footprint=g.overlap(draft['h'], k).tolist(), max_px=result['max_px'],
                         coverage=round(g.area(points)*100/math.prod(CANVAS), 1),
                         created=datetime.now(timezone.utc).isoformat())
                self.check(r)
                result['coverage'] = r['coverage']
                result['record'] = {k:v for k,v in r.items() if k != 'device'}
        draft['next'] = (*STAGES, 'save')[STAGES.index(action)+1]
        return dict(result, count=r[action], next=draft['next'],
                    **({'progress': self.refinement_progress(opt)} if opt is not None else {})), draft

    @staticmethod
    def refinement_progress(opt):
        extra = int(opt.get('metered', False))
        return dict(iteration=opt['iteration'], max_iterations=MAX_REFINEMENTS,
                    projections=opt['projections']+extra, max_projections=MAX_PROJECTIONS+extra,
                    best_iteration=opt.get('best_iteration', 0), trace=opt['trace'],
                    stop_reason=opt.get('stop_reason', ''), adaptive=True,
                    square_px=opt.get('square_px', 100), best_square_px=opt.get('best_square_px', 100),
                    camera_min_px=opt.get('camera_min_px'), limit_detail=opt.get('limit_detail', ''),
                    quality_stop=opt.get('quality_stop', False))

    @staticmethod
    def queue_refinement(draft, shrink):
        g = geometry()
        opt = draft['optimization']
        index = g.TARGET_SIZES.index(opt['square_px'])
        size = g.TARGET_SIZES[min(index+int(shrink), len(g.TARGET_SIZES)-1)]
        _, points = g.refinement_targets(opt['fit_region'], opt['checks'], opt['iteration']+1, size)
        span = g.camera_target_span(opt['best'], points, size, g.coefficient(draft['record']))
        if span < g.MIN_TARGET_CAMERA_PX:
            opt['stop_reason'] = '相机采样尺寸达到下限'
            opt['limit_detail'] = f'{size} px 方块预计最短成像 {span:.1f} 相机 px，小于 {g.MIN_TARGET_CAMERA_PX:g} px'
            draft['next'] = 'final-check'
        else:
            opt.update(square_px=size, camera_min_px=span)
            draft['next'] = 'refine-fit'

    def refine(self, action, diff, points, draft, result):
        g = geometry()
        opt, r = draft['optimization'], draft['record']
        if action == 'refine-fit':
            quality = {}
            try:
                _, _, observed = g.measure(diff, opt['best'], points, observations=True,
                                            square_size=opt['square_px'], quality=quality)
            except g.TargetQualityError as exc:
                opt.update(stop_reason='小方块识别质量不足', limit_detail=str(exc), quality_stop=True)
                opt['trace'].append(dict(iteration=opt['iteration'], accepted=False, status='unresolved',
                    square_px=opt['square_px'], camera_min_px=opt['camera_min_px'], quality=quality,
                    fit_count=len(opt['train']), rms_px=None, max_px=None, reason=str(exc)))
                draft['next'] = 'final-check'
                return dict(result, count=0, next=draft['next'], progress=self.refinement_progress(opt)), draft
            opt['quality'] = quality
            opt['train'].extend(points)
            opt['observed'].extend(observed.tolist())
            opt['candidate'] = g.fit(opt['train'], opt['observed'])
            draft['next'] = 'refine-check'
        else:
            # Identical frozen check targets and rectification reference for fair comparisons.
            # None of these camera coordinates enter the training observations.
            _, _, observed = g.measure(diff, opt['reference'], points, True, observations=True)
            best = g.validation_stats(opt['best'], points, observed)
            if action == 'refine-check':
                candidate = g.validation_stats(opt['candidate'], points, observed)
                improvement = best['rms_px'] - candidate['rms_px']
                accepted = improvement > 0 and candidate['max_px'] <= best['max_px']
                significant = accepted and improvement >= max(.005, .02*best['rms_px'])
                opt['stale'] = 0 if significant else opt['stale']+1
                if accepted:
                    opt['best'] = opt['candidate']
                    opt['best_iteration'], opt['best_count'] = opt['iteration'], len(opt['train'])
                    opt['best_square_px'] = opt['square_px']
                opt['trace'].append(dict(iteration=opt['iteration'], accepted=accepted,
                    significant=significant, fit_count=len(opt['train']), reference_rms_px=best['rms_px'],
                    reference_max_px=best['max_px'], square_px=opt['square_px'],
                    camera_min_px=opt['camera_min_px'], quality=opt['quality'], **candidate))
                if candidate['rms_px'] > best['rms_px']+1e-6 or candidate['max_px'] > best['max_px']+1e-6:
                    opt['stop_reason'] = '缩小后验证变差'
                elif opt['stale'] >= 2:
                    opt['stop_reason'] = '连续两轮改善不足'
                elif opt['iteration'] >= MAX_REFINEMENTS:
                    opt['stop_reason'] = '达到精修轮数上限'
                if opt.get('stop_reason'):
                    draft['next'] = 'final-check'
                else:
                    self.queue_refinement(draft, shrink=significant)
            else:
                # Fresh acquisition after model selection; it cannot select or refit the model.
                if best['max_px'] > r['tolerance']:
                    raise ValueError(f"最终验证最大误差 {best['max_px']:.3f} px 超出 {r['tolerance']} px，原标定未修改")
                h = opt['best']
                r.update(matrix=h.tolist(), region=opt['region'], footprint=g.overlap(h, g.coefficient(r)).tolist(),
                         coverage=round(g.area(opt['region'])*100/math.prod(CANVAS), 1),
                         created=datetime.now(timezone.utc).isoformat(), **best,
                         method='iterative', precision=g.precision_estimate(h, opt['region'], opt['sigma_camera_px'], g.coefficient(r)),
                         refinement=dict(self.refinement_progress(opt), fit_count=opt['best_count'],
                                         check_count=len(points), absolute_gain_px=.005, relative_gain=.02))
                self.check(r)
                draft['next'] = 'save'
                result.update(record={k:v for k,v in r.items() if k != 'device'}, coverage=r['coverage'], **best)
        return dict(result, count=len(points), next=draft['next'], progress=self.refinement_progress(opt)), draft

    def annotate(self, payload, image, meta, peer=None):
        if 'vision_photo' in payload:
            try:
                self.verify(dict(payload, expected_image_sha256=meta['sha256']), image, meta, peer)
            except ValueError as exc:
                meta['vision_error'] = str(exc)

    def verify(self, payload, image, meta, peer=None):
        if 'vision_photo' not in payload:
            return
        if (not self.saved or not self.shot or self.shot[:2] != (payload['vision_photo'], peer)
                or time.monotonic() >= self.shot[2]):
            raise ValueError('对位照片已失效，请重新拍摄工件')
        if not payload.get('expected_image_sha256') or meta['source'] == 'calibration' or not image.getbbox():
            raise ValueError('请预览非空的对位图案')
        mask = Image.new('L', CANVAS)
        ImageDraw.Draw(mask).polygon([tuple(p) for p in self.saved['region']], fill=255)
        if ImageChops.subtract(image, mask).getbbox():
            meta['vision_warning'] = '图案超出已验证区域，仍可曝光'
        meta['vision'] = {key: self.saved[key] for key in ('id', 'max_px')}
