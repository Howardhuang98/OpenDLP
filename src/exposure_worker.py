"""One bounded exposure per process; SIGTERM requests immediate cleanup."""
import json
import os
import signal
import sys
import time
from pathlib import Path

import numpy as np
import RPi.GPIO as GPIO
import smbus
import spidev
from PIL import Image
from UV_projector.controller import DLPC1438, Mode


def interrupted(signum, frame):
    raise InterruptedError("Exposure stopped or timed out")


def notify_observer(fd, event):
    # Non-blocking, best effort. Camera failures must never delay UV cleanup.
    try:
        os.write(fd, event)
    except (InterruptedError, TimeoutError):
        raise
    except OSError:
        pass


def main():
    job = json.loads(Path(sys.argv[1]).read_text())
    observer_fd = int(sys.argv[2]) if len(sys.argv) == 3 else None
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGALRM, interrupted)
    GPIO.setmode(GPIO.BCM)
    bus = spi = dmd = None
    try:
        signal.alarm(45)
        bus = smbus.SMBus(1)
        spi = spidev.SpiDev()
        spi.open(0, 0)
        spi.max_speed_hz = 125000000
        spi.mode = 3
        dmd = DLPC1438(bus, spi)
        dmd.configure_external_print(LED_PWM=job['pwm'])
        dmd.switch_mode(Mode.EXTERNALPRINT)
        if 'matrix' in job:
            from exposure_matrix import layout
            from matrix_projection import project_group
            matrix = job['matrix']
            plan = matrix['plan']
            state = dict(id=matrix['id'], group=matrix['group']['index'])
            def report(update):
                state.update(update)
                path = Path(job['matrix_progress'])
                temporary = path.with_suffix('.tmp')
                temporary.write_text(json.dumps(state), encoding='utf-8')
                temporary.replace(path)
            try:
                with layout(plan['parameters'], plan['cells'])[0] as labels:
                    # Includes preflight uploads as well as the finite exposure.
                    signal.alarm(int(job['seconds'])+45)
                    project_group(dmd, labels, matrix['group'],
                                  lambda: bool(GPIO.input(dmd.PRINT_ACTIVE)), report)
            except Exception as exc:
                # Turn off light before filesystem reporting, which may block.
                try:
                    dmd.stop_exposure()
                finally:
                    report(dict(phase='failed', error=str(exc)))
                raise
            return
        with Image.open(job['image']) as image:
            try:
                with image.convert('L') as gray:
                    pixels = np.asarray(gray, dtype=np.uint8).T.copy()
            finally:
                image.close()
        dmd.send_pixeldata_to_buffer(pixels, 0, 0)
        # The FPGA owns its uploaded copy. Do not retain the host image for
        # up to 600 seconds alongside the recording camera.
        del pixels
        dmd.swap_buffer()
        signal.alarm(0)
        signal.alarm(int(job['seconds']) + 15)
        dmd.expose_pattern(exposed_frames=job['frames'])
        print('EXPOSING', flush=True)
        seen = False
        high_samples = 0
        start = time.monotonic()
        while time.monotonic() - start < job['frames'] / 60 + 0.5:
            high = bool(GPIO.input(dmd.PRINT_ACTIVE))
            seen |= high
            if observer_fd is not None:
                if high:
                    high_samples += 1
                    if high_samples == 2:
                        notify_observer(observer_fd, b'H')
                elif high_samples >= 2:
                    notify_observer(observer_fd, b'L')
                    observer_fd = None
                else:
                    high_samples = 0
            time.sleep(0.02)
        if not seen:
            raise RuntimeError('PRINT_ACTIVE was not observed')
        print('Exposure confirmed by PRINT_ACTIVE', flush=True)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.alarm(8)
        try:
            if dmd:
                dmd.stop_exposure()
                dmd.switch_mode(Mode.STANDBY)
        finally:
            signal.alarm(0)
            GPIO.setup(DLPC1438.PROJ_ON, GPIO.OUT)
            GPIO.output(DLPC1438.PROJ_ON, GPIO.LOW)
            if spi:
                spi.close()
            if bus:
                bus.close()
            GPIO.cleanup()
            if observer_fd is not None:
                notify_observer(observer_fd, b'L')


if __name__ == '__main__':
    main()
