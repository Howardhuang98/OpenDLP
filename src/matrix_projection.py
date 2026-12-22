"""Bounded simultaneous matrix exposure. Hardware access is injected for tests.

The light source uses one PWM and one finite frame budget. Only the inactive
FPGA buffer is uploaded; swaps remove expired coupons from the active image.
Host deadlines are not a measurement of optical timing accuracy.
"""
import time

import numpy as np


FRAME = 1 / 60
TOLERANCE = 2 * FRAME


def project_group(dmd, labels, group, read_active, report, *, clock=time.monotonic, sleep=time.sleep):
    steps = group['steps']
    remaining = set(group['cells'])
    completed = []

    def upload(ids):
        start = clock()
        with labels.point([255 if i in ids else 0 for i in range(256)]) as mask:
            pixels = np.asarray(mask, dtype=np.uint8).T.copy()
        dmd.send_pixeldata_to_buffer(pixels, 0, 0)
        del pixels
        return clock()-start

    report(dict(phase='preparing', completed=[]))
    upload_seconds = upload(remaining)
    tick = clock()
    dmd.swap_buffer()
    swap_seconds = clock()-tick

    # Every mask has identical full-frame dimensions and transfer size. Measure
    # the initial upload and preload just the next mask, not all future masks.
    # This avoids spending the time saved on redundant preflight transfers.
    if len(steps) > 1:
        remaining.difference_update(steps[0]['off'])
        upload_seconds = max(upload_seconds, upload(remaining))
        reserve = max(upload_seconds*1.5, upload_seconds+.05) + max(swap_seconds*2, .005)
        # The first transition is preloaded before light starts. The final
        # deadline is handled by the finite hardware exposure, not an upload.
        gaps = [(b['at_frame']-a['at_frame'])*FRAME for a,b in zip(steps[:-2],steps[1:-1])]
        if (gaps and min(gaps) < reserve) or swap_seconds > TOLERANCE:
            raise RuntimeError(f'矩阵换图速度不足，请增大曝光时间间隔（建议至少 {reserve:.2f} 秒）')

    # Never use indefinite exposure: the controller turns the light off even
    # if the host process stops responding. PRINT_ACTIVE anchors the host clock.
    dmd.expose_pattern(exposed_frames=group['frames'])
    wait_until = clock()+1
    while not read_active():
        if clock() >= wait_until:
            raise RuntimeError('矩阵曝光未收到 PRINT_ACTIVE 信号')
        sleep(.002)
    started = clock()
    report(dict(phase='active', started_at=started, completed=[]))

    for index, step in enumerate(steps[:-1]):
        deadline = started+step['at_frame']*FRAME
        while clock() < deadline:
            if not read_active():
                raise RuntimeError('矩阵曝光提前结束，未完成本组')
            sleep(min(.005, max(0, deadline-clock())))
        if clock()-deadline > TOLERANCE:
            raise RuntimeError('矩阵换图错过截止时间，已停止本组')
        if not read_active():
            raise RuntimeError('矩阵曝光提前结束，未完成本组')
        dmd.swap_buffer()
        if clock()-deadline > TOLERANCE:
            raise RuntimeError('矩阵切换耗时过长，已停止本组')
        completed.extend(step['off'])
        report(dict(phase='active', started_at=started, completed=list(completed)))
        if index+1 < len(steps)-1:
            remaining.difference_update(steps[index+1]['off'])
            upload(remaining)
            next_deadline = started+steps[index+1]['at_frame']*FRAME
            if clock() > next_deadline:
                raise RuntimeError('矩阵传图赶不上截止时间，已停止本组，请增大时间间隔')

    end = started+group['frames']*FRAME
    while read_active():
        if clock() > end+.25:
            raise RuntimeError('矩阵曝光结束信号超时')
        sleep(.005)
    if clock() < end-TOLERANCE:
        raise RuntimeError('矩阵曝光提前结束，未完成本组')
    completed.extend(steps[-1]['off'])
    report(dict(phase='completed', started_at=started, completed=completed))
