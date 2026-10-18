"""Check real DLP startup and standby without starting an exposure.

Stop the web service and any other hardware users before running this script.
SPI must be opened/configured before controller startup, as in exposure_worker.
"""
import signal
import time

import RPi.GPIO as GPIO
import smbus
import spidev
from UV_projector.controller import DLPC1438, Mode


def timed_out(signum, frame):
    raise TimeoutError('Startup diagnostic exceeded its process deadline')


def main():
    signal.signal(signal.SIGALRM, timed_out)
    signal.alarm(35)
    GPIO.setmode(GPIO.BCM)
    bus = spi = dmd = None
    try:
        bus = smbus.SMBus(1)
        spi = spidev.SpiDev()
        spi.open(0, 0)
        spi.max_speed_hz = 125000000
        spi.mode = 3
        start = time.monotonic()
        dmd = DLPC1438(bus, spi)
        print(f'Startup OK: {time.monotonic() - start:.3f}s', flush=True)
        dmd.stop_exposure()
        start = time.monotonic()
        DLPC1438(bus, spi)
        print(f'Reuse OK: {time.monotonic() - start:.3f}s', flush=True)
        dmd.switch_mode(Mode.STANDBY)
        print('Standby OK; no exposure command sent', flush=True)
    finally:
        signal.alarm(0)
        GPIO.setup(DLPC1438.PROJ_ON, GPIO.OUT, initial=GPIO.LOW)
        if spi:
            spi.close()
        if bus:
            bus.close()
        GPIO.cleanup()


if __name__ == '__main__':
    main()
