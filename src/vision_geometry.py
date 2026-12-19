"""Planar camera registration. Measurements are in native DLP pixels."""
import numpy as np
from PIL import Image, ImageDraw, ImageChops
from camera_geometry import fit, project
from image_preview import CANVAS

try:
    import cv2 as cv
    cv.setNumThreads(1)
    ar = cv.aruco
    DICT = ar.getPredefinedDictionary(ar.DICT_4X4_50)
except (ImportError, AttributeError) as exc:
    raise ImportError('视觉对位需要带 ArUco 的 OpenCV 与 NumPy') from exc

SENSOR = (1280, 1024)
TAGS = [(x, y) for y in range(144, 1440, 288) for x in range(160, 2560, 320)]


def hull(points):
    return cv.convexHull(np.asarray(points, np.float32)).reshape(-1, 2)


def area(points):
    return cv.contourArea(hull(points))


def overlap(h):
    inv = np.linalg.inv(h)
    footprint = project(inv, [(0, 0), (1279, 0), (1279, 1023), (0, 1023)])
    size, vertices = cv.intersectConvexConvex(hull(footprint), hull([(0, 0), (2559, 0), (2559, 1439), (0, 1439)]))
    if size < 200000:
        raise ValueError('相机与投影重叠不足，请扩大视野')
    return hull(vertices)


def rectify(frame, h):
    # Pixel centres, not pixel edges. Warp only the camera, never the artwork.
    return Image.fromarray(cv.warpPerspective(np.asarray(frame), np.asarray(h, float), CANVAS,
                                              flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP))


def targets(stage, h=None, region=None):
    image = Image.new('L', CANVAS)
    draw = ImageDraw.Draw(image)
    if stage == 'codes':
        for i, (x, y) in enumerate(TAGS):
            marker = (ar.generateImageMarker if hasattr(ar, 'generateImageMarker') else ar.drawMarker)(DICT, i, 144)
            draw.rectangle((x-96, y-96, x+95, y+95), fill=255)
            image.paste(Image.fromarray(marker), (x-72, y-72))
        return image, TAGS
    if stage == 'squares':
        poly = overlap(h)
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
    if hasattr(ar, 'ArucoDetector'):
        corners, ids, _ = ar.ArucoDetector(DICT).detectMarkers(diff)
    else:
        corners, ids, _ = ar.detectMarkers(diff, DICT)
    keys = [] if ids is None else ids.ravel().tolist()
    if len(keys) < 4 or len(set(keys)) != len(keys) or not set(keys) <= set(range(len(TAGS))):
        raise ValueError(f'识别到 {len(keys)} 个编码，请确保至少 4 个不同标记完整清晰')
    src = [TAGS[i] for i in keys]
    if area(src) < 100000:
        raise ValueError('编码集中在同一行或局部，请调整相机角度')
    quad = np.array([[-72, -72], [71, -72], [71, 71], [-72, 71]])
    design = (np.array(src)[:, None, :] + quad).reshape(-1, 2)
    observed = np.array(corners).reshape(-1, 2)
    h = fit(design, observed)
    if np.linalg.norm(project(h, design)-observed, axis=1).max() > 6:
        raise ValueError('编码角点不一致，请检查反光、焦距和镜头畸变')
    overlap(h)
    return h, len(keys)


def measure(diff, h, points, crosses=False):
    # Rectify before centroiding; an oblique quad's centroid isn't its centre.
    image = np.asarray(rectify(Image.fromarray(diff), h))
    found = []
    for x, y in points:
        left, top = round(x)-70, round(y)-70
        patch = image[top:top+141, left:left+141]
        if patch.shape != (141, 141) or patch.max() < 45:
            raise ValueError(f'标记 ({x}, {y}) 未被完整拍到')
        mask = cv.threshold(patch, int(patch.max())*.5, 255, cv.THRESH_BINARY)[1]
        contours = [c for c in cv.findContours(mask, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]
                    if cv.contourArea(c) > 80]
        if len(contours) != 1:
            raise ValueError(f'标记 ({x}, {y}) 被遮挡或存在干扰')
        a, b, w, ht = cv.boundingRect(contours[0])
        m = cv.moments(mask, binaryImage=True)
        fill = m['m00']/(w*ht)
        valid = (56 <= min(w, ht) <= max(w, ht) <= 75 and .21 < fill < .44 if crosses
                 else 89 <= min(w, ht) <= max(w, ht) <= 111 and .9 < fill <= 1)
        if not valid or min(a, b, 141-a-w, 141-b-ht) < 2:
            raise ValueError(f'标记 ({x}, {y}) 形状异常，请检查清晰度和亮度')
        found.append((left+m['m10']/m['m00'], top+m['m01']/m['m00']))
    observed = project(h, found)
    refined = h if crosses else fit(points, observed)
    error = np.linalg.norm(project(np.linalg.inv(refined), observed)-points, axis=1)
    return refined, error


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
