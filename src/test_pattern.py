"""Project a crosshair and checkerboard for ten seconds, then enter standby."""
import signal
import time

import numpy as np
import RPi.GPIO as GPIO
import smbus
import spidev

from UV_projector.controller import DLPC1438, Mode


def timeout_handler(signum, frame):
    raise TimeoutError("Projector operation timed out")


def main():
    signal.signal(signal.SIGALRM, timeout_handler)
    GPIO.setmode(GPIO.BCM)
    i2c = spi = projector = None
    try:
        i2c = smbus.SMBus(1)
        spi = spidev.SpiDev()
        spi.open(0, 0)
        spi.max_speed_hz = 125000000
        spi.mode = 3
        signal.alarm(45)
        projector = DLPC1438(i2c, spi)
        projector.configure_external_print(LED_PWM=100)
        projector.switch_mode(Mode.EXTERNALPRINT)
        # Controller array order is (width, height).
        pattern = np.zeros((2560, 1440), dtype=np.uint8)
        for x in range(8):
            for y in range(6):
                if (x + y) % 2 == 0:
                    pattern[768+x*128:768+(x+1)*128,
                            336+y*128:336+(y+1)*128] = 255
        pattern[1276:1284, 160:1280] = 255
        pattern[512:2048, 716:724] = 255
        projector.send_pixeldata_to_buffer(pattern, 0, 0)
        projector.swap_buffer()
        projector.expose_pattern(exposed_frames=600)
        active_seen = False
        deadline = time.monotonic() + 11
        while time.monotonic() < deadline:
            active_seen |= bool(GPIO.input(projector.PRINT_ACTIVE))
            time.sleep(0.02)
        print(f"PRINT_ACTIVE observed: {active_seen}", flush=True)
        if not active_seen:
            raise RuntimeError("Exposure was not confirmed by PRINT_ACTIVE")
    finally:
        signal.alarm(0)
        try:
            if projector is not None:
                signal.alarm(10)
                projector.stop_exposure()
                projector.switch_mode(Mode.STANDBY)
        finally:
            signal.alarm(0)
            GPIO.setup(DLPC1438.PROJ_ON, GPIO.OUT)
            GPIO.output(DLPC1438.PROJ_ON, GPIO.LOW)
            if spi is not None:
                spi.close()
            if i2c is not None:
                i2c.close()
            GPIO.cleanup()


if __name__ == "__main__":
    main()
