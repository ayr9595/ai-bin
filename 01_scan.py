"""Step 1: find every servo on the bus and print its ID, position and model.

Run with the 12V supply plugged in (servos need power to answer).
"""
from bin_hw import Bus, steps_to_deg

with Bus() as bus:
    print(f"Adapter on {bus.port_name}. Scanning IDs 0-20...")
    found = bus.scan()
    if not found:
        print("No servos answered. Is the 12V supply on and the servo cable clicked in?")
    for sid, model in found.items():
        pos = bus.position(sid)
        print(f"  ID {sid}: model {model}, position {pos} ({steps_to_deg(pos):.1f} deg)")
