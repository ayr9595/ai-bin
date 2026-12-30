"""Step 4: teach the bin where home and each slice are (do this with the lid mounted).

Home is fixed at 2048: the lid servo was re-centred once and the bottom part is
built around it, so this script never re-centres the lid.
  1. The lid moves to home (2048), then torque turns off.
  2. Turn it by hand to each slice and press Enter.
  3. It goes back home.
The lid's range (taught slices +~5 deg) gets saved INSIDE the servo too.

The chute already has measured positions (closed 2048, open 3100). To re-teach the
chute as well, run:  python 04_teach_positions.py chute
"""
import os
import sys
import threading

from bin_hw import (CHUTE_ID, DEFAULT_CHUTE, LID_ACCEL, LID_HOME, LID_ID, LID_MARGIN, POSITIONS_FILE, Bus, load_positions,
                    save_positions, steps_to_deg)

BINS = ["garbage", "recycling", "compost"]
SEAM_LOW, SEAM_HIGH = 150, 3945     # within ~13 deg of the seam counts as "too close"


def read_until_enter(bus, sid, prompt):
    """Keep sampling while you turn it by hand, so we notice if it crosses the 0/360 seam."""
    done = threading.Event()
    threading.Thread(target=lambda: (input(prompt), done.set()), daemon=True).start()
    crossed, last = False, bus.position(sid)
    while not done.wait(0.03):
        now = bus.position(sid)
        if abs(now - last) > 2048:
            crossed = True
        last = now
    return bus.position(sid), crossed


teach_chute = "chute" in sys.argv
old = load_positions() if os.path.exists(POSITIONS_FILE) else {}
data = {"lid": {}, "chute": old.get("chute") or dict(DEFAULT_CHUTE)}

with Bus() as bus:
    print("Moving the lid to home...")
    bus.move(LID_ID, LID_HOME, 400, LID_ACCEL, timeout=10)
    data["lid"]["home"] = LID_HOME
    bus.torque(LID_ID, False)
    print("Lid torque is OFF. Turn it by hand.\n")

    seam = False
    for name in BINS:
        pos, crossed = read_until_enter(bus, LID_ID, f"Turn the lid to '{name}' and press Enter...")
        seam |= crossed or not (SEAM_LOW < pos < SEAM_HIGH)
        data["lid"][name] = pos
        print(f"  {name} = {pos} ({steps_to_deg(pos - 2048):+.0f} deg from home)")

    if teach_chute:
        bus.torque(CHUTE_ID, False)
        input("Move the chute to CLOSED and press Enter (it gets re-centred here)...")
        data["chute"]["closed"] = bus.recentre(CHUTE_ID)
        bus.torque(CHUTE_ID, False)
        pos, _ = read_until_enter(bus, CHUTE_ID, "Open the chute fully by hand and press Enter...")
        data["chute"]["open"] = pos - 50 if pos > data["chute"]["closed"] else pos + 50   # stay off the end stop
        print(f"  chute closed = {data['chute']['closed']}, open = {data['chute']['open']}")

    if seam:
        bus.torque(LID_ID, True)
        raise SystemExit(
            "\nA slice is more than ~165 deg from home, so it's on or past the servo's 0/360 seam. "
            "Home is fixed, so the slices need to sit within about 165 deg either side of it. "
            "Check the bottom part lines up with home and run this again. Nothing was saved.")

    low = min(data["lid"].values()) - LID_MARGIN
    high = max(data["lid"].values()) + LID_MARGIN
    print(f"\nLid swing: {steps_to_deg(low - 2048):+.0f} to {steps_to_deg(high - 2048):+.0f} deg from home")
    bus.set_position_mode_and_limits(LID_ID, low, high)
    c = data["chute"]
    bus.set_position_mode_and_limits(CHUTE_ID, min(c.values()) - 30, max(c.values()) + 30)
    print("Saved those limits inside the servos.")

    bus.torque(LID_ID, True)
    bus.torque(CHUTE_ID, True)
    print("Back to home...")
    bus.move(LID_ID, LID_HOME, 400, LID_ACCEL, timeout=10)
save_positions(data)
