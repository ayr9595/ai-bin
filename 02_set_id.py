"""Step 2: give each servo its own ID. Both servos ship as ID 1.

Plug in ONLY the chute servo (the trapdoor one), then run:  python 02_set_id.py 1 2
That makes the chute servo ID 2. The lid servo stays ID 1.
(On Windows you can add the port at the end:  python 02_set_id.py 1 2 COM5)
"""
import sys

from bin_hw import Bus

nums = [a for a in sys.argv[1:] if a.isdigit()]
if len(nums) != 2:
    raise SystemExit("usage: python 02_set_id.py OLD_ID NEW_ID   (e.g. 1 2)")
old_id, new_id = int(nums[0]), int(nums[1])

with Bus() as bus:
    found = bus.scan()
    if len(found) != 1:
        raise SystemExit(f"Found servos {list(found)}. Plug in exactly ONE servo before changing IDs.")
    if old_id not in found:
        raise SystemExit(f"No servo with ID {old_id}. Found {list(found)}.")
    bus.change_id(old_id, new_id)
    print("Now on the bus:", list(bus.scan()))
