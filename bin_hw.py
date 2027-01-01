"""Shared hardware helpers for the AI bin.

Talks to the Feetech STS3215 servos through the Waveshare Bus Servo Adapter (A)
over USB (jumper cap on B). Works on the Pi and on a Windows PC.
Every other script imports from here.

Names: the LID is the whole spinning top, the CHUTE is the trapdoor on it that drops the item.
"""

import glob
import json
import sys
import os
import time

from scservo_sdk import COMM_SUCCESS, PortHandler, sms_sts
from scservo_sdk.sms_sts import (SMS_STS_ID, SMS_STS_MAX_ANGLE_LIMIT_L, SMS_STS_MIN_ANGLE_LIMIT_L,
                                 SMS_STS_MODE, SMS_STS_TORQUE_ENABLE)
from serial.tools import list_ports

# If auto-detect picks the wrong port, set it here, e.g. "COM5" on Windows or "/dev/ttyACM0" on the Pi.
# You can also run any script as:  python 01_scan.py COM5
PORT = None

BAUD = 1_000_000          # STS3215 factory default
LID_ID = 1                # servo under the lid that spins the whole top on the lazy susan
CHUTE_ID = 2              # servo on the lid that opens the trapdoor chute
LID_MARGIN = 60           # steps (~5 deg) of slack past the outermost taught slice
SPEED = 1500              # default steps/s (4096 steps = 1 turn). Lower = gentler
ACCEL = 50                # 0-254, lower = softer start/stop
# Lid HOME: re-centred once on 2026-12-27 (old raw 295 -> 2048). The bottom part is
# built around this, so never re-centre the lid again.
LID_HOME = 2048
LID_SPEED = 1000          # the lid carries the Pi + board, so keep it calm
LID_ACCEL = 30
CHUTE_SPEED = 3000        # near the servo's max; Ayrton tested max speed on the chute and it's fine
CHUTE_ACCEL = 100
# Chute positions measured 2026-12-27 after re-centring with the chute closed.
# Fully open by hand was 3149; 3100 stops just short of the end stop.
DEFAULT_CHUTE = {"closed": 2048, "open": 3100}
POSITIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "positions.json")


def find_port():
    """Find the adapter's USB serial port (COMx on Windows, /dev/ttyACM* on the Pi)."""
    for arg in sys.argv[1:]:
        if arg.upper().startswith("COM") or arg.startswith("/dev/"):
            return arg
    if PORT:
        return PORT
    ports = list(list_ports.comports())
    # The board's USB chip is a WCH CH343 (USB vendor id 0x1A86)
    for p in ports:
        if p.vid == 0x1A86 or "CH34" in (p.description or "").upper():
            return p.device
    usb = [p for p in ports if p.vid is not None]
    if len(usb) == 1:
        return usb[0].device
    for pattern in ("/dev/ttyACM*", "/dev/ttyUSB*"):
        found = sorted(glob.glob(pattern))
        if found:
            return found[0]
    listing = "\n".join(f"  {p.device}: {p.description}" for p in ports) or "  (none)"
    raise SystemExit(
        "Couldn't tell which port is the servo board. Ports I can see:\n" + listing +
        "\nCheck the USB cable and that the jumper cap is on B, then run e.g.  python 01_scan.py COM5"
    )


def deg_to_steps(deg):
    return int(round(deg * 4096 / 360)) % 4096


def steps_to_deg(steps):
    return steps * 360 / 4096


def only_one_copy():
    """Stop two scripts from moving the servos at the same time (Pi only)."""
    try:
        import fcntl
    except ImportError:
        return None                      # Windows
    lock = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".bin.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise SystemExit("The bin is already running, probably from auto start. Stop it first:\n"
                         "  bash autostart.sh stop")
    return lock                          # the lock lasts as long as this file stays open


class Bus:
    """Thin wrapper so the other scripts stay short."""

    def __init__(self, port=None):
        self.lock = only_one_copy()
        self.port_name = port or find_port()
        self.port = PortHandler(self.port_name)
        if not self.port.openPort():
            raise SystemExit(f"Could not open {self.port_name}. Try: sudo usermod -aG dialout $USER, then log out and in.")
        if not self.port.setBaudRate(BAUD):
            raise SystemExit("Could not set baud rate")
        self.ph = sms_sts(self.port)

    def close(self):
        self.port.closePort()
        if self.lock:
            self.lock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _check(self, result, error, what):
        if result != COMM_SUCCESS:
            raise RuntimeError(f"{what}: {self.ph.getTxRxResult(result)}")
        if error != 0:
            # Error bits (voltage, overheat, overload...) are warnings, not fatal
            print(f"  warning from servo during {what}: {self.ph.getRxPacketError(error)}")

    def ping(self, sid):
        model, result, error = self.ph.ping(sid)
        return model if result == COMM_SUCCESS else None

    def scan(self, ids=range(0, 21)):
        return {sid: m for sid in ids if (m := self.ping(sid)) is not None}

    def move(self, sid, steps, speed=SPEED, accel=ACCEL, wait=True, timeout=5.0):
        result, error = self.ph.WritePosEx(sid, int(steps), speed, accel)
        self._check(result, error, f"move id {sid}")
        if wait:
            self.wait_until_stopped(sid, int(steps), timeout)

    def position(self, sid):
        pos, result, error = self.ph.ReadPos(sid)
        self._check(result, error, f"read id {sid}")
        return pos

    def wait_until_stopped(self, sid, target=None, timeout=5.0, tolerance=20):
        start = time.time()
        time.sleep(0.05)
        while time.time() - start < timeout:
            moving, result, _ = self.ph.ReadMoving(sid)
            if result == COMM_SUCCESS and not moving:
                if target is None or abs(self.position(sid) - target) <= tolerance:
                    return True
            time.sleep(0.02)
        print(f"  servo {sid} didn't reach its target in {timeout}s (jammed or too heavy?)")
        return False

    def torque(self, sid, on):
        result, error = self.ph.write1ByteTxRx(sid, SMS_STS_TORQUE_ENABLE, 1 if on else 0)
        self._check(result, error, f"torque id {sid}")

    def set_position_mode_and_limits(self, sid, low, high):
        """Normal (single-turn) servo mode with hard angle limits stored IN the servo,
        so even buggy code can't drive it past them."""
        low, high = max(1, int(low)), min(4094, int(high))
        self.ph.unLockEprom(sid)
        for addr, val, size in ((SMS_STS_MODE, 0, 1), (SMS_STS_MIN_ANGLE_LIMIT_L, low, 2),
                                (SMS_STS_MAX_ANGLE_LIMIT_L, high, 2)):
            write = self.ph.write1ByteTxRx if size == 1 else self.ph.write2ByteTxRx
            result, error = write(sid, addr, val)
            self._check(result, error, f"write limits id {sid}")
            time.sleep(0.02)
        self.ph.LockEprom(sid)

    def recentre(self, sid):
        """Make wherever the servo is RIGHT NOW read as 2048 (the middle of its range).

        Both servos are already done (lid home and chute closed = 2048). Don't
        run this on the lid again, because the bottom part is built around its home. Then every slice is well
        away from the 0/4095 seam, so the servo never takes the long way round.
        (Feetech trick: writing 128 to the torque register saves the offset.)
        """
        self.ph.unLockEprom(sid)
        result, error = self.ph.write1ByteTxRx(sid, SMS_STS_TORQUE_ENABLE, 128)
        self._check(result, error, f"recentre id {sid}")
        time.sleep(0.1)
        self.ph.LockEprom(sid)
        time.sleep(0.05)
        return self.position(sid)

    def change_id(self, old_id, new_id):
        self.ph.unLockEprom(old_id)
        result, error = self.ph.write1ByteTxRx(old_id, SMS_STS_ID, new_id)
        self._check(result, error, "change id")
        time.sleep(0.05)
        self.ph.LockEprom(new_id)


class Lid:
    """Moves the lid ONLY between taught positions, inside the taught range.

    The servo is in single-turn position mode, so it always goes straight to the
    target angle and comes back the same way it went. It can never do a full
    turn or keep spinning, so the Pi and power cables riding on the lid can't
    wind up. On top of that the range is clamped here and in the servo itself.
    """

    def __init__(self, bus, positions):
        self.bus = bus
        self.slots = positions["lid"]
        self.low = min(self.slots.values()) - LID_MARGIN
        self.high = max(self.slots.values()) + LID_MARGIN

    def go(self, name, speed=LID_SPEED):
        target = self.slots[name]
        if not self.low <= target <= self.high:
            raise RuntimeError(f"lid target {target} outside safe range {self.low}-{self.high}")
        self.bus.move(LID_ID, target, speed, LID_ACCEL, timeout=8.0)


class Chute:
    def __init__(self, bus, positions):
        self.bus = bus
        self.slots = positions.get("chute") or DEFAULT_CHUTE

    def open(self, speed=CHUTE_SPEED):
        self.bus.move(CHUTE_ID, self.slots["open"], speed, CHUTE_ACCEL)

    def close(self, speed=CHUTE_SPEED):
        self.bus.move(CHUTE_ID, self.slots["closed"], speed, CHUTE_ACCEL)


def load_positions():
    if not os.path.exists(POSITIONS_FILE):
        raise SystemExit("No positions.json yet. Run 04_teach_positions.py first.")
    with open(POSITIONS_FILE) as f:
        return json.load(f)


def save_positions(data):
    with open(POSITIONS_FILE, "w") as f:
        json.dump(data, f, indent=2)
    print(f"Saved {POSITIONS_FILE}")
