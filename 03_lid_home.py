"""Move the lid servo to HOME (2048) and hold it there.

The lid servo was re-centred once on 2026-12-27 so that its old raw position 295
now reads 2048 = HOME. Build the bottom part with the servo sitting here, so the
lid's home lines up with the bin. Do NOT re-centre the lid again, or home moves.

Torque stays on while this runs, so the horn holds still. Ctrl+C to let go.
"""
import time

from bin_hw import LID_ACCEL, LID_HOME, LID_ID, Bus, steps_to_deg

with Bus() as bus:
    found = bus.scan()
    if LID_ID not in found:
        raise SystemExit(f"No lid servo (ID {LID_ID}) found. Servos on the bus: {list(found)}")
    now = bus.position(LID_ID)
    print(f"Lid servo is at {now} ({steps_to_deg(now - LID_HOME):+.0f} deg from home). Moving to home {LID_HOME}...")
    bus.move(LID_ID, LID_HOME, 400, LID_ACCEL, timeout=10)
    print(f"At {bus.position(LID_ID)}. Holding. Ctrl+C when you're done lining things up.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        bus.torque(LID_ID, False)
        print("\nTorque off.")
