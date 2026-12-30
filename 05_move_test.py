"""Step 4: visit every taught position so you can check nothing hits anything.

The lid always goes home -> slice -> home, so it retraces its path and the
cables never wind up. Runs at half speed by default. Full speed:  python 05_move_test.py full
"""
import sys
import time

from bin_hw import CHUTE_SPEED, LID_SPEED, Bus, Chute, Lid, load_positions

full = "full" in sys.argv
lid_speed = LID_SPEED if full else LID_SPEED // 2
chute_speed = CHUTE_SPEED if full else CHUTE_SPEED // 2
pos = load_positions()

with Bus() as bus:
    lid, chute = Lid(bus, pos), Chute(bus, pos)
    chute.close(chute_speed)
    lid.go("home", lid_speed)
    for name in pos["lid"]:
        if name == "home":
            continue
        print(f"lid -> {name}")
        lid.go(name, lid_speed)
        time.sleep(0.5)
        print("  chute open / close")
        chute.open(chute_speed)
        time.sleep(0.5)
        chute.close(chute_speed)
        print("lid -> home")
        lid.go("home", lid_speed)
print("Done.")
