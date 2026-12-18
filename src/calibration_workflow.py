"""Fixed targets and manual measurements, independent of hardware or cameras.

A future measurement adapter can feed pixel/mm observations into this layer;
this version intentionally supports manual observations only.
"""
import math

TARGET = 'four-cross-v1'
MEASURE_SPAN = (1920, 1080)
VERIFY_SPAN = (960, 540)


def target_geometry(stage):
    if stage not in ('measure', 'verify'):
        raise ValueError('请选择标定图或验证图')
    x, y = MEASURE_SPAN if stage == 'measure' else VERIFY_SPAN
    left, top = 1280 - x // 2, 720 - y // 2
    return dict(version=1, target=TARGET, stage=stage, x_px=x, y_px=y,
                points=dict(A=[left, top], B=[left+x, top],
                            C=[left, top+y], D=[left+x, top+y]))


def finite(value, label, low=0.000001, high=10000):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label} 必须在 {low}–{high} 范围内')
    return value


def evaluate_manual(x_mm, y_mm, verify_x_mm, verify_y_mm, tolerance_percent):
    """Independent smaller-target check; no claim of distortion correction."""
    x_mm, y_mm = finite(x_mm, '水平实测距离'), finite(y_mm, '垂直实测距离')
    vx, vy = finite(verify_x_mm, '验证水平距离'), finite(verify_y_mm, '验证垂直距离')
    tolerance = finite(tolerance_percent, '允许误差百分比', 0.01, 10)
    sx, sy = x_mm / MEASURE_SPAN[0], y_mm / MEASURE_SPAN[1]
    ex, ey = sx * VERIFY_SPAN[0], sy * VERIFY_SPAN[1]
    dx, dy = abs(vx-ex)/ex*100, abs(vy-ey)/ey*100
    return dict(sx=sx, sy=sy, expected_x_mm=ex, expected_y_mm=ey,
                error_x_percent=dx, error_y_percent=dy, tolerance_percent=tolerance,
                passed=dx <= tolerance and dy <= tolerance)


def validate_manual_record(data, x_px, y_px, x_mm, y_mm):
    if not isinstance(data, dict) or set(data) != {'version', 'method', 'target', 'verification'}:
        raise ValueError('标定流程记录不完整')
    if type(data['version']) is not int or data['version'] != 1 or data['method'] != 'manual' or data['target'] != TARGET:
        raise ValueError('不支持的标定流程；当前仅支持人工测量')
    if (x_px, y_px) != MEASURE_SPAN:
        raise ValueError('标定图像素间距与固定标定图不一致')
    v = data['verification']
    if not isinstance(v, dict) or set(v) != {'x_mm', 'y_mm', 'tolerance_percent'}:
        raise ValueError('请完整填写验证图的实测尺寸和误差要求')
    report = evaluate_manual(x_mm, y_mm, v['x_mm'], v['y_mm'], v['tolerance_percent'])
    if not report['passed']:
        raise ValueError('验证误差超过设定要求，请重新测量；旧标定未被替换')
    return dict(version=1, method='manual', target=TARGET, verification=dict(v))
