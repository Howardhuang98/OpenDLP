"""Planar camera registration. Measurements are in native DLP pixels."""
import numpy as np
from PIL import Image, ImageDraw, ImageChops
from camera_geometry import fit, project
from image_preview import CANVAS

try:
    import cv2 as cv
    cv.setNumThreads(1)
    ar = cv.aruco
    DICT = ar.getPredefinedDictionary(ar.DICT_5X5_100)
except (ImportError, AttributeError) as exc:
    raise ImportError('视觉对位需要带 ArUco 的 OpenCV 与 NumPy') from exc

SENSOR = (1280, 1024)
# Odd row count keeps the pattern identical across the OpenCV 4.6 convention change.
GRID = (17, 9)
CELL = 144
BOARD_SIZE = tuple(n*CELL for n in GRID)
ORIGIN = tuple((dim-n)//2 for dim, n in zip(CANVAS, BOARD_SIZE))
CENTER = (np.array(SENSOR)-1)/2
RADIUS = float(np.linalg.norm(CENTER))
K = np.array([[RADIUS, 0, CENTER[0]], [0, RADIUS, CENTER[1]], [0, 0, 1.]])
MODEL = 'charuco-plane-radial-v1'
BOUNDS = (-.12, .2)


def charuco():
    if hasattr(ar, 'CharucoDetector'):
        return ar.CharucoBoard(GRID, CELL, 98, DICT)
    if hasattr(ar, 'CharucoBoard_create') and hasattr(ar, 'interpolateCornersCharuco'):
        return ar.CharucoBoard_create(*GRID, CELL, 98, DICT)
    raise ValueError('需要支持 ChArUco 的 OpenCV，请检查相机依赖')


def marker_centres(board):
    quads = board.getObjPoints() if hasattr(board, 'getObjPoints') else board.objPoints
    return (np.asarray(quads).mean(axis=1)[:, :2] + ORIGIN - .5).tolist()


def raw_points(points, k):
    delta = np.asarray(points)-CENTER
    return CENTER + delta*(1+k*np.sum(delta**2, axis=1, keepdims=True)/RADIUS**2)


def undistort(image, k):
    # OpenCV remaps in strips, avoiding resident full-frame float maps on the Pi.
    if not k:
        return image
    corrected = cv.undistort(np.asarray(image), K, np.array([k, 0., 0., 0.]), None, K)
    return Image.fromarray(corrected) if isinstance(image, Image.Image) else corrected


def radial_fit(design, observed):
    # One fixed plane cannot separate projector distortion and camera intrinsics.
    # Fit one effective coefficient about the sensor centre. Score in RAW pixels,
    # so a model cannot improve its residual simply by shrinking the image.
    delta = observed-CENTER
    r2 = np.sum(delta**2, axis=1, keepdims=True)/RADIUS**2
    if (len(design) < 12 or not np.isfinite(observed).all() or area(design) < 100000 or area(observed) < 80000
            or np.ptp(r2) < .18):
        raise ValueError('棋盘交点分布不足，请覆盖中心和边缘并保持清晰')
    def solve(k):
        # Invert the monotone radial polynomial at the sparse observations.
        scale = np.ones_like(r2)
        for _ in range(6):
            term = k*r2*scale**2
            scale -= (scale*(1+term)-1)/(1+3*term)
        h = fit(design, CENTER + delta*scale)
        errors = np.linalg.norm(raw_points(project(h, design), k)-observed, axis=1)
        return float(np.sqrt(np.mean(errors**2))), float(errors.max()), h

    before, _, _ = solve(0.)
    lo, hi = BOUNDS
    for _ in range(26):
        a, b = (2*lo+hi)/3, (lo+2*hi)/3
        if solve(a)[0] < solve(b)[0]:
            hi = b
        else:
            lo = a
    k = (lo+hi)/2
    rms, maximum, h = solve(k)
    if min(k-BOUNDS[0], BOUNDS[1]-k) < .0001:
        raise ValueError('径向畸变超出模型范围，请检查光路和工作面')
    if before-rms < max(.01, .03*before):
        k = 0.
        rms, maximum, h = solve(k)
    if not np.isfinite(rms) or rms > 1.5 or maximum > 4:
        raise ValueError('棋盘去畸变后残差过大，请检查白纸平整度、反光和焦距')
    return h, dict(model=MODEL, k1=k, corners=len(design), before_px=before, after_px=rms)


def coefficient(record):
    if record['schema'] == 1:
        raise ValueError('旧标定缺少去畸变参数，请用白纸重新标定')
    r = record.get('radial')
    if (type(record['schema']) is not int or record['schema'] != 2 or not isinstance(r, dict) or r.get('model') != MODEL
            or type(r.get('k1')) not in (float, int) or not BOUNDS[0] < r['k1'] < BOUNDS[1]
            or type(r.get('corners')) is not int or not 12 <= r['corners'] <= 128
            or any(type(r.get(key)) not in (float, int) for key in ('before_px', 'after_px'))
            or not 0 <= r['after_px'] <= min(1.5, r['before_px'])
            or not 0 <= r['before_px'] < 2000):
        raise ValueError('径向去畸变参数无效，请重新标定')
    return r['k1']


def hull(points):
    return cv.convexHull(np.asarray(points, np.float32)).reshape(-1, 2)


def area(points):
    return cv.contourArea(hull(points))


def overlap(h, k=0.):
    inv = np.linalg.inv(h)
    # Conservative rectangle inside the corrected frame (exclude black borders).
    corners = np.array([(0, 0), (1279, 0), (1279, 1023), (0, 1023)])
    footprint = project(inv, CENTER+(corners-CENTER)/(1+max(k, 0)))
    size, vertices = cv.intersectConvexConvex(hull(footprint), hull([(0, 0), (2559, 0), (2559, 1439), (0, 1439)]))
    if size < 200000:
        raise ValueError('相机与投影重叠不足，请扩大视野')
    return hull(vertices)


def rectify(frame, h):
    # Pixel centres, not pixel edges. Warp only the camera, never the artwork.
    return Image.fromarray(cv.warpPerspective(np.asarray(frame), np.asarray(h, float), CANVAS,
                                              flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP))


def targets(stage, h=None, region=None, k=0.):
    image = Image.new('L', CANVAS)
    draw = ImageDraw.Draw(image)
    if stage == 'codes':
        board = charuco()
        pattern = (board.generateImage if hasattr(board, 'generateImage') else board.draw)(BOARD_SIZE)
        image.paste(Image.fromarray(pattern), ORIGIN)
        return image, marker_centres(board)
    if stage == 'squares':
        poly = overlap(h, k)
        points = [(x-.5, y-.5) for y in range(90, 1440, 180) for x in range(100, 2560, 200)
                  if cv.pointPolygonTest(poly, (x, y), True) >= 82]
        if len(points) < 9 or area(points) < 130000:
            raise ValueError('完整方块不足 9 个或分布过窄，请扩大重叠区')
        for x, y in points:
            draw.rectangle((int(x)-49, int(y)-49, int(x)+50, int(y)+50), fill=255)
    elif stage == 'crosses':
        poly = hull(region)
        center = poly.mean(axis=0)
        samples = list(poly) + list((poly + np.roll(poly, 1, axis=0))/2)
        samples += [p*.48 + center*.52 for p in poly] + [center]
        points = []
        for p in samples:
            v = center-p
            q = np.rint(p + v*min(1, 44/max(1, np.linalg.norm(v)))).astype(int)
            x, y = map(int, q)
            if abs((x-99.5+100) % 200-100) < 10 and abs((y-89.5+90) % 180-90) < 10:
                x += 16
            if all(max(abs(x-a), abs(y-b)) > 105 for a, b in points):
                points.append((x, y))
                draw.rectangle((x-32, y-5, x+32, y+5), fill=255)
                draw.rectangle((x-5, y-32, x+5, y+32), fill=255)
        if len(points) < 9 or area(points) < .65*area(poly):
            raise ValueError('无法覆盖边缘及中心，请调整相机视野')
    else:
        raise ValueError('未知标定阶段')
    return image, points


def difference(frame, dark):
    if frame.size != SENSOR or dark.size != SENSOR:
        raise ValueError('相机分辨率变化，请重新标定')
    raw = np.asarray(ImageChops.subtract(frame, dark))
    response = cv.GaussianBlur(raw, (5, 5), 1.05)
    peak = int(response.max())
    if peak < 40:
        raise ValueError('投影对比度不足，请检查白纸、曝光或拍摄时序')
    if np.count_nonzero(cv.GaussianBlur(np.asarray(frame), (3, 3), 0) >= 252) > 100:
        raise ValueError('画面过曝，请降低相机曝光或投影亮度')
    return cv.convertScaleAbs(response, alpha=250/peak)


def coarse(diff):
    board = charuco()
    if hasattr(ar, 'CharucoDetector'):
        corners, ids, _, markers = ar.CharucoDetector(board).detectBoard(diff)
    else:
        quads, markers, _ = ar.detectMarkers(diff, DICT)
        corners = ids = None
        if markers is not None:
            _, corners, ids = ar.interpolateCornersCharuco(quads, markers, diff, board)
    if (markers is None or len(markers) < 4 or len(np.unique(markers)) != len(markers)
            or ids is None or len(ids) < 12 or len(np.unique(ids)) != len(ids)):
        raise ValueError('至少需要 4 个不同编码和 12 个棋盘交点，请检查视野和清晰度')
    grid = board.getChessboardCorners() if hasattr(board, 'getChessboardCorners') else board.chessboardCorners
    design = np.asarray(grid)[ids.ravel(), :2] + ORIGIN - .5
    observed = corners.reshape(-1, 2).astype(float)
    h, radial = radial_fit(design, observed)
    overlap(h, radial['k1'])
    return h, len(markers), radial


class TargetQualityError(ValueError):
    """A captured target is unusable; distinct from acquisition/device failures."""


TARGET_SIZES = (100, 64, 40, 24)
MIN_TARGET_CAMERA_PX = 12.0


def measure(diff, h, points, crosses=False, observations=False, square_size=100, quality=None):
    # Rectify before centroiding; an oblique quad's centroid isn't its centre.
    image = np.asarray(rectify(Image.fromarray(diff), h))
    found = []
    for x, y in points:
        left, top = round(x)-70, round(y)-70
        patch = image[top:top+141, left:left+141]
        if patch.shape != (141, 141) or patch.max() < 45:
            raise TargetQualityError(f'标记 ({x}, {y}) 未被完整拍到')
        mask = cv.threshold(patch, int(patch.max())*.5, 255, cv.THRESH_BINARY)[1]
        contours = [c for c in cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]
                    if cv.contourArea(c) > 80]
        if len(contours) != 1:
            raise TargetQualityError(f'标记 ({x}, {y}) 被遮挡或存在干扰')
        a, b, w, ht = cv.boundingRect(contours[0])
        m = cv.moments(mask, binaryImage=True)
        fill = m['m00']/(w*ht)
        tolerance = max(3, .11*square_size)
        valid = (56 <= min(w, ht) <= max(w, ht) <= 75 and .21 < fill < .44 if crosses
                 else square_size-tolerance <= min(w, ht) <= max(w, ht) <= square_size+tolerance and .9 < fill <= 1)
        if not valid or min(a, b, 141-a-w, 141-b-ht) < 2:
            raise TargetQualityError(f'标记 ({x}, {y}) 形状异常，请检查清晰度和亮度')
        if quality is not None and not crosses:
            # A 24 px edge can jump a whole pixel between thresholds. Sample
            # the interpolated edge at quarter-pixel spacing before comparing.
            zoom = 4 if square_size <= 40 else 1
            roi = cv.resize(patch, None, fx=zoom, fy=zoom) if zoom > 1 else patch
            centres, extents = [], []
            for level in (.35, .65):
                cut = cv.threshold(roi, float(patch.max())*level, 255, cv.THRESH_BINARY)[1]
                cs = [c for c in cv.findContours(cut, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]
                      if cv.contourArea(c) > 80*zoom**2]
                if len(cs) != 1:
                    raise TargetQualityError('小方块阈值识别不稳定')
                moments = cv.moments(cut, binaryImage=True)
                centres.append([moments['m10']/moments['m00'], moments['m01']/moments['m00']])
                extents.append(cv.boundingRect(cs[0])[2:])
            shift = float(np.linalg.norm(np.asarray(centres[0])-centres[1]))/zoom
            edge = max(abs(a-b) for a, b in zip(*extents))/(square_size*zoom)
            quality['centroid_shift_px'] = max(quality.get('centroid_shift_px', 0), shift)
            quality['edge_fraction'] = max(quality.get('edge_fraction', 0), edge)
            if shift > .5 or edge > .25:
                raise TargetQualityError('小方块边缘模糊或中心定位不稳定')
        found.append((left+m['m10']/m['m00'], top+m['m01']/m['m00']))
    observed = project(h, found)
    refined = h if crosses else fit(points, observed)
    error = np.linalg.norm(project(np.linalg.inv(refined), observed)-points, axis=1)
    return (refined, error, observed) if observations else (refined, error)


def refinement_targets(region, check_points, iteration, square_size=100):
    """Progressively denser, shifted training grids; never train on check centres."""
    spacing = (180, 170, 160, 150)[iteration-1]
    offset = (31, 67, 103, 137)[iteration-1]
    poly = hull(region)
    points = [(x-.5, y-.5) for y in range(90+offset, 1350, spacing)
              for x in range(90+offset, 2470, spacing)
              if cv.pointPolygonTest(poly, (x, y), True) >= 82
              and all(np.linalg.norm(np.array([x-.5, y-.5])-p) > 45 for p in check_points)]
    if len(points) < 9 or area(points) < 80000:
        raise ValueError('精修采样区域不足，请扩大相机重叠区')
    image = Image.new('L', CANVAS)
    draw = ImageDraw.Draw(image)
    for x, y in points:
        draw.rectangle((int(x)-square_size//2+1, int(y)-square_size//2+1,
                        int(x)+square_size//2, int(y)+square_size//2), fill=255)
    return image, points


def camera_target_span(h, points, square_size, k=0.):
    """Minimum projected altitude, including shear/foreshortening, over all targets."""
    smallest = float('inf')
    half = square_size/2
    for x, y in points:
        corners = project(h, [(x-half,y-half),(x+half,y-half),(x+half,y+half),(x-half,y+half)])
        if (corners < 2).any() or (corners > np.asarray(SENSOR)-3).any():
            return 0.0
        corners = raw_points(corners, k)
        if (corners < 2).any() or (corners > np.asarray(SENSOR)-3).any():
            return 0.0
        for i in range(4):
            origin = corners[i]
            edge = corners[(i+1)%4]-origin
            length = float(np.linalg.norm(edge))
            if length < 1e-8:
                return 0.0
            for j in (2, 3):
                v = corners[(i+j)%4]-origin
                smallest = min(smallest, abs(float(edge[0]*v[1]-edge[1]*v[0]))/length)
    return smallest


def cross_targets(points):
    image = Image.new('L', CANVAS)
    draw = ImageDraw.Draw(image)
    for x, y in points:
        draw.rectangle((x-32, y-5, x+32, y+5), fill=255)
        draw.rectangle((x-5, y-32, x+5, y+32), fill=255)
    return image


def validation_stats(h, points, observed):
    error = np.linalg.norm(project(np.linalg.inv(h), observed)-points, axis=1)
    if not np.isfinite(error).all():
        raise ValueError('验证结果不是有限数值')
    return dict(max_px=float(error.max()), mean_px=float(error.mean()),
                rms_px=float(np.sqrt(np.mean(error**2))))


def precision_estimate(h, region, sigma_camera_px, k=0.):
    """First-order propagation of assumed isotropic camera-centroid noise.

    Not a fitted-parameter confidence bound or a measured optical resolution.
    Pixel placement quantization is reported separately, not used to stop fitting.
    """
    poly = hull(region)
    samples = list(poly) + [poly.mean(axis=0)]
    low, high = poly.min(axis=0), poly.max(axis=0)
    for x in np.linspace(low[0], high[0], 9):
        for y in np.linspace(low[1], high[1], 9):
            if cv.pointPolygonTest(poly, (float(x), float(y)), False) >= 0:
                samples.append((x, y))
    inverse = np.linalg.inv(h)
    rms = []
    for u, v in project(h, samples):
        w = inverse[2] @ [u, v, 1]
        x, y = project(inverse, [(u, v)])[0]
        jacobian = (inverse[:2, :2] - np.outer([x, y], inverse[2, :2])) / w
        if k:
            d = (np.array([u, v])-CENTER)/RADIUS
            jacobian = jacobian @ np.linalg.inv((1+k*(d@d))*np.eye(2) + 2*k*np.outer(d, d))
        rms.append(float(sigma_camera_px*np.linalg.norm(jacobian)))
    if not np.isfinite(rms).all():
        raise ValueError('无法估算当前映射的精度')
    return dict(model='camera-centroid-jacobian-v1', sigma_camera_px=sigma_camera_px,
                rms_min_px=min(rms), rms_max_px=max(rms), sample_count=len(samples),
                raster_step_px=1, raster_rms_px=float(np.sqrt(1/6)))


def synthetic(target=None, sample=False):
    # Ground truth is used only by the camera, never by the solver.
    plane = np.float32([(490, 105), (2220, 196), (1980, 1340), (580, 1280)])
    h = cv.getPerspectiveTransform(plane, np.float32([(0, 0), (1279, 0), (1279, 1023), (0, 1023)]))
    bg = Image.new('L', CANVAS, 24)
    if sample:
        draw = ImageDraw.Draw(bg)
        for x in range(0, 2560, 50):
            draw.line((x, 0, x, 1440), fill=44)
        for y in range(0, 1440, 50):
            draw.line((0, y, 2560, y), fill=44)
        draw.rounded_rectangle((890, 508, 1670, 932), 25, fill=137, outline=198, width=7)
        for x in (940, 1620):
            for y in (558, 882):
                draw.ellipse((x-18, y-18, x+18, y+18), fill=37, outline=227, width=4)
        draw.rectangle((1050, 598, 1510, 842), fill=104, outline=210, width=3)
        draw.line((1250, 720, 1310, 720), fill=222, width=3)
        draw.line((1280, 690, 1280, 750), fill=222, width=3)
    elif target is not None:
        bg = ImageChops.add(bg, target.point(lambda i: i*.77))
    return Image.fromarray(cv.warpPerspective(np.asarray(bg), h, SENSOR))


def point_pairs(values):
    p = np.asarray(values, float)
    if (p.ndim != 2 or p.shape[1] != 4 or not 4 <= len(p) <= 64 or not np.isfinite(p).all()
            or (p < 0).any() or (p >= [2560, 1440, 1280, 1024]).any()
            or len(np.unique(p[:, :2], axis=0)) != len(p)
            or len(np.unique(p[:, 2:], axis=0)) != len(p)
            or area(p[:, :2]) < 80000):
        raise ValueError('填写 4–64 组不重复的 DLP / 相机坐标，覆盖整个对位区域')
    return p


def synthetic_board():
    """Known 10 × 8 mm grid on a 0.04 mm/px plane, independent of user inputs."""
    board = Image.new('L', CANVAS, 235)
    draw = ImageDraw.Draw(board)
    for i in range(25):
        x, y = 780+(i%5)*250, 320+(i//5)*200
        radius = 30 if i == 0 else 18
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=16)
    # Use the same physical camera geometry as synthetic projection frames.
    return synthetic(board)


def scale_board(frame, matrix, dx, dy, tolerance):
    from camera_geometry import locate
    points = np.asarray(locate(rectify(frame, matrix), 'board')).reshape(5, 5, 2)
    camera_points = project(matrix, points.reshape(-1, 2))
    if (camera_points < 0).any() or (camera_points > [1279, 1023]).any():
        raise ValueError('标定板未完整进入相机视野')
    # Estimate axis scales independently, including a rotated board; reject shear/nonuniformity.
    a = np.diff(points, axis=1).reshape(-1, 2)
    b = np.diff(points, axis=0).reshape(-1, 2)
    lengths = np.r_[np.full(len(a), dx), np.full(len(b), dy)]
    delta = np.r_[a, b]
    squared, _, rank, _ = np.linalg.lstsq(delta**2, lengths**2, rcond=None)
    if rank != 2 or (squared <= 0).any():
        raise ValueError('标定板方向不明确，请将行列与 DLP 坐标轴大致对齐')
    sx, sy = np.sqrt(squared)
    residual = np.abs(np.linalg.norm(delta*[sx, sy], axis=1)/lengths-1)*100
    aa, bb = a.reshape(5, 4, 2).mean(axis=(0, 1))*[sx, sy], b.mean(axis=0)*[sx, sy]
    orthogonal = abs(float(aa@bb))/(np.linalg.norm(aa)*np.linalg.norm(bb))*100
    error = float(max(residual.max(), orthogonal))
    if error > tolerance:
        raise ValueError(f'尺寸一致性误差 {error:.2f}% 超出 {tolerance}%：检查板间距、平整度和视觉标定')
    return dict(sx=float(sx), sy=float(sy), error_percent=error,
                matrix=[[float(sx), 0, 0], [0, float(sy), 0], [0, 0, 1]], points=points.reshape(-1, 2).tolist())
