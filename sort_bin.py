"""The whole thing: wait for an item, figure out what it is, drop it in the right slice.

The item sits on the closed chute. The lid turns to the right slice, the chute
opens, then the chute closes and the lid goes back home the same way it came.

    python sort_bin.py --manual     # you type the category (tests the mechanics)
    python sort_bin.py              # AI picks the category (custom trash model)
    python sort_bin.py --stock      # use the stock 80-object model instead
    python sort_bin.py --auto       # runs by itself with nobody at a computer (see autostart.sh)

The custom model (trash_ai.py) was trained on photos from this bin. The --stock AI uses the YOLOv8 model that ships with the AI HAT+. It already knows ~80
everyday objects (bottle, cup, banana, apple...). We map those to bins below.
Anything it doesn't recognise goes to garbage, because a wrong item in
recycling can contaminate the whole load.
"""
import argparse
import os
import shutil
import socket
import time
from collections import Counter

import numpy as np
from picamera2 import Picamera2

import camera
from bin_hw import CHUTE_ID, LID_ID, Bus, Chute, Lid, load_positions
from zoom import ItemFinder, grow, small

# ---- tune these ----------------------------------------------------------
PIXEL_CHANGE = 30        # a pixel counts as "moving" if it differs by this much (0-255)
MOVING_AREA = 0.01       # something is moving if this fraction of the view changed (1%)
SETTLE_SECONDS = 0.7     # item must be seen, sitting still, this long before we classify
STEADY_SECONDS = 0.6     # after the lid gets home, wait this long before learning the empty chute
REFRESH_SECONDS = 2.0    # while the chute stays empty, blend in a fresh look this often (slow light changes)
QUIET_SECONDS = 4.0      # ...but only after nothing in view has moved for this long
GIVE_UP_EMPTY = 3        # after this many "nothing there after all", re-learn the empty chute
DROP_SECONDS = 1.2       # how long the chute stays open
MIN_SCORE = 0.40         # stock model: ignore AI guesses below this confidence
SURE_SCORE = 0.45        # custom model: less sure than this goes to garbage
DEFAULT_BIN = "garbage"
LIGHT_CHANGE = 1.8       # room this many times brighter or darker than when the camera was locked: lock it again
TOO_DARK = 12            # green plastic darker than this (0-255) means the lights are off, so wait
FREE_SPACE = 2e9         # stop saving photos when the SD card has less than this many bytes left

# COCO object -> bin. Edit freely, these are Toronto-style rules of thumb.
COCO_TO_BIN = {
    "bottle": "recycling", "cup": "recycling", "wine glass": "garbage",
    "book": "recycling",
    "banana": "compost", "apple": "compost", "orange": "compost",
    "broccoli": "compost", "carrot": "compost", "sandwich": "compost",
    "pizza": "compost", "donut": "compost", "cake": "compost", "hot dog": "compost",
    "fork": "garbage", "knife": "garbage", "spoon": "garbage",
    "toothbrush": "garbage", "scissors": "garbage",
}

COCO = """person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign
parking_meter bench bird cat dog horse sheep cow elephant bear zebra giraffe backpack umbrella handbag tie
suitcase frisbee skis snowboard sports_ball kite baseball_bat baseball_glove skateboard surfboard tennis_racket
bottle wine_glass cup fork knife spoon bowl banana apple sandwich orange broccoli carrot hot_dog pizza donut
cake chair couch potted_plant bed dining_table toilet tv laptop mouse remote keyboard cell_phone microwave oven
toaster sink refrigerator book clock vase scissors teddy_bear hair_drier toothbrush""".split()
COCO = [c.replace("_", " ") for c in COCO]
HEF = "/usr/share/hailo-models/yolov8s_h8l.hef"
# ---------------------------------------------------------------------------


def gray_small(frame):
    """Shrink + grayscale a frame so comparing them is fast."""
    g = frame[..., :3].mean(axis=2)
    return g[::8, ::8].astype(np.float32)


def alive():
    """Tell auto start that the program isn't stuck. Without this for 3 minutes, it gets restarted."""
    address = os.environ.get("NOTIFY_SOCKET")
    if address:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(b"WATCHDOG=1", address.replace("@", "\0", 1) if address[0] == "@" else address)


def wait_for_servos(pos):
    """Auto start: wait until both servos answer, however long it takes to plug the 12V in.

    Returns the open servo connection. It also waits if the lid isn't where it could have
    parked itself, because going home from there could pull on the cables.
    """
    lid = Lid(None, pos)
    said = None
    while True:
        alive()
        problem, bus = "can't find the servo board, check its USB cable", None
        try:
            bus = Bus()
            problem = "the servos don't answer, check the 12V plug"
            if bus.ping(LID_ID) is not None and bus.ping(CHUTE_ID) is not None:
                here = bus.position(LID_ID)
                if lid.low <= here <= lid.high:
                    bus.move(LID_ID, here, 300, wait=False)      # hold still right where it is
                    bus.torque(LID_ID, True)
                    return bus
                problem = "the lid is turned too far, turn it back to garbage by hand"
                bus.torque(LID_ID, False)
        except (SystemExit, RuntimeError, OSError) as e:
            if "already running" in str(e):
                raise
        if bus:
            bus.close()
        if problem != said:
            print("Waiting:", problem)
            said = problem
        time.sleep(2)


def save_photos(photos):
    """Save photos as {path: frame}. A full SD card must never stop the sorting."""
    try:
        if shutil.disk_usage("logs").free > FREE_SPACE:
            for path, frame in photos.items():
                camera.save(frame, path)
    except OSError as e:
        print("  (couldn't save the photo:", e, ")")


def is_moving(a, b):
    return (np.abs(gray_small(a) - gray_small(b)) > PIXEL_CHANGE).mean() > MOVING_AREA


def wait_until_steady(cam, wait=STEADY_SECONDS):
    """Let the lid stop wobbling and hands get out of the way before we look."""
    time.sleep(wait)
    prev = cam.capture_array("lores")
    for _ in range(50):
        time.sleep(0.2)
        frame = cam.capture_array("lores")
        if not is_moving(prev, frame):
            return
        prev = frame


def look_at_empty(cam, area=None, n=4):
    """Remember what the empty chute looks like, so anything new on it stands out."""
    frames = [cam.capture_array("lores")[:, :, :3] for _ in range(n)]
    empty = np.mean(frames, axis=0).astype(np.uint8)
    return ItemFinder(empty, area), empty


def wait_for_item(cam, finder, refresh):
    """Return once something new has sat still on the chute for SETTLE_SECONDS.

    "Still" means the view hasn't changed since the start of that wait, not just
    since the last frame, so a hand that slowly moves away doesn't count. While
    the chute stays empty it blends the latest frame into the "empty" picture
    every few seconds (refresh), so slow changes in the room light don't count.
    """
    print("\nWaiting for an item on the chute...")
    still_since = anchor = prev = None
    last_refresh = quiet_since = time.monotonic()
    while True:
        alive()
        frame = cam.capture_array("lores")
        if prev is not None and is_moving(prev, frame):
            quiet_since = time.monotonic()                      # a hand or something moved
        prev = frame
        box = finder.find(frame)
        if box and anchor is not None and not is_moving(anchor, frame):
            if time.monotonic() - still_since >= SETTLE_SECONDS:
                return
        elif box:
            still_since, anchor = time.monotonic(), frame       # something new: start timing
        else:
            still_since = anchor = None
            # Only blend in a new look once nothing has moved for a while, so a hand
            # placing something (like clear tape) never becomes part of "empty".
            now = time.monotonic()
            if now - last_refresh > REFRESH_SECONDS and now - quiet_since > QUIET_SECONDS:
                refresh(frame)
                last_refresh = now


def make_ai_classifier():
    from picamera2.devices import Hailo

    hailo = Hailo(HEF)

    def classify(cam, frame):
        votes = Counter()
        best = {}
        for _ in range(5):
            frame = camera.to_square(cam.capture_array("lores"))
            outputs = hailo.run(frame)
            for class_id, dets in enumerate(outputs):
                for det in dets:
                    score = float(det[4])
                    if score >= MIN_SCORE:
                        name = COCO[class_id]
                        votes[name] += score
                        best[name] = max(best.get(name, 0), score)
        # Only trash items get a vote. Things like "person" (a hand, or a big close-up
        # apple) or "dining table" are ignored, so they can't outvote a real item.
        known = Counter({n: v for n, v in votes.items() if n in COCO_TO_BIN})
        if not known:
            seen = ", ".join(votes) or "nothing"
            return DEFAULT_BIN, f"no trash item recognised (saw: {seen})"
        name, _ = known.most_common(1)[0]
        return COCO_TO_BIN[name], f"{name} ({best[name]:.0%})"

    return hailo, classify


def make_custom_classifier():
    from trash_ai import CLASSES, TrashAI

    ai = TrashAI()
    print("Custom trash model running on:", ai.where)

    def classify(cam, frame):
        scores = ai.scores(frame)
        if getattr(ai, "nothing_there", False):
            return None, "the AI sees a bare chute"
        i = int(np.argmax(scores))
        looks = f", looks like {ai.looks_like}" if ai.looks_like else ""
        if scores[i] < SURE_SCORE:
            return DEFAULT_BIN, f"not sure, best guess was {CLASSES[i]} ({scores[i]:.0%}{looks})"
        return CLASSES[i], f"{scores[i]:.0%} sure{looks}"

    return ai, classify


def manual_classifier(bins):
    keys = {b[0]: b for b in bins}

    def classify(cam, frame):
        while True:
            k = input(f"What is it? {'/'.join(keys)} > ").strip().lower()[:1]
            if k in keys:
                return keys[k], "typed by hand"

    return classify


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manual", action="store_true", help="type the category instead of using AI")
    ap.add_argument("--stock", action="store_true", help="use the stock 80-object model")
    ap.add_argument("--auto", action="store_true", help="started by autostart.sh, with nobody at a computer")
    args = ap.parse_args()

    pos = load_positions()
    bins = [b for b in pos["lid"] if b != "home"]
    os.makedirs("logs", exist_ok=True)

    with (wait_for_servos(pos) if args.auto else Bus()) as bus, Picamera2() as cam:
        hailo = None
        if args.manual:
            classify = manual_classifier(bins)
        else:
            try:
                hailo, classify = make_ai_classifier() if args.stock else make_custom_classifier()
            except Exception as e:
                raise SystemExit(f"AI not ready ({e}). Run `hailortcli fw-control identify`, or use --manual.")

        camera.start(cam, ai_stream=True)   # full view, same as 09

        lid = Lid(bus, pos)
        chute = Chute(bus, pos)
        chute.close()
        lid.go("home", *([300] if args.auto else []))     # slow, someone may be standing right there
        zooms = hasattr(hailo, "set_empty")      # the custom AI zooms in using an empty-chute photo
        state = {}

        def relearn(force=False):
            old = state.get("finder")
            area = old.area if old else None                  # the chute doesn't move in the picture
            finder, empty = look_at_empty(cam, area)
            if old and not force and old.find(empty):
                # The view doesn't match the last empty chute: a hand or a new item is
                # already there. Keep the old "empty" so that item still gets noticed.
                print("  (something's on the chute already, keeping the last empty photo)")
                return old
            state["finder"], state["empty"] = finder, empty
            state["light"] = brightness(cam.capture_array("lores"))
            if zooms:
                hailo.finder = ItemFinder(cam.capture_array("main"), state["finder"].area)
            return state["finder"]

        def refresh(frame):
            state["finder"].update(frame)
            if zooms and getattr(hailo, "finder", None):
                hailo.finder.update(frame)

        def brightness(frame):
            """How bright the green plastic around the chute is. An item barely changes that."""
            if "around" not in state:
                state["around"] = ~grow(state["finder"].area, 31)
            return float(np.median(np.asarray(small(frame).convert("L"))[state["around"]]))

        def light_changed(frame):
            now, then = brightness(frame) + 1, state["light"] + 1
            return max(now / then, then / now) > LIGHT_CHANGE

        def looks_bare():
            """Ask the AI about the whole view, without comparing it to an older empty photo."""
            hailo.finder = None
            hailo.scores(cam.capture_array("main"))
            return hailo.nothing_there

        def get_ready(again=False):
            """Lock the camera on the empty chute and learn what empty looks like."""
            tries = 0
            while True:
                alive()                                      # (the longest wait in here is 20 s)
                if not args.auto:
                    print("Keep the chute EMPTY and your hands away for a few seconds...")
                if again or tries:
                    camera.unlock(cam)
                    time.sleep(1)
                camera.lock_colours(cam, ask=False)
                camera.lock_focus_and_light(cam)
                wait_until_steady(cam, 0.5)
                relearn(force=True)
                if not args.auto or not getattr(hailo, "objects", None):
                    return
                tries += 1
                if tries > 9 and state["light"] >= TOO_DARK:
                    print("Still not sure the chute is empty, starting anyway")
                    return
                if state["light"] < TOO_DARK:
                    if tries == 1:
                        print("Waiting: it's too dark to see")
                    time.sleep(20)
                elif looks_bare():
                    relearn(force=True)
                    return
                elif tries % 3 == 0:
                    print("Something's still on the chute, dropping it in garbage")
                    lid.go(DEFAULT_BIN, 300)
                    chute.open()
                    time.sleep(DROP_SECONDS)
                    chute.close()
                    lid.go("home")
                else:
                    print("Something's on the chute, waiting for it to clear")
                    time.sleep(3)

        get_ready()
        bare_in_a_row = 0

        try:
            while True:
                wait_for_item(cam, state["finder"], refresh)
                if light_changed(cam.capture_array("lores")):
                    print("  (the light changed a lot, setting the camera up again)")
                    get_ready(again=True)
                    continue
                time.sleep(0.1)
                frame = cam.capture_array("main")         # the exact picture the AI judges
                stamp = int(time.time())
                target, why = classify(cam, frame)
                name = target or "nothing"
                save_photos({f"logs/{stamp}_{name}.jpg": frame,                  # training + B-roll
                             f"logs/{stamp}_{name}_empty.jpg": state["empty"]})   # what "empty" was then
                if target is None:
                    bare_in_a_row += 1
                    print(f"  -> not moving   [{why}]")
                    if bare_in_a_row >= GIVE_UP_EMPTY:
                        print("  (re-learning the empty chute, the light must have changed)")
                        wait_until_steady(cam, 0.5)
                        relearn(force=True)
                        bare_in_a_row = 0
                    continue
                bare_in_a_row = 0
                if target not in pos["lid"]:
                    print(f"  '{target}' has no taught position, using {DEFAULT_BIN}")
                    target = DEFAULT_BIN
                print(f"  -> {target}   [{why}]")

                lid.go(target)
                chute.open()
                time.sleep(DROP_SECONDS)
                chute.close()
                lid.go("home")

                wait_until_steady(cam)
                relearn()
        except KeyboardInterrupt:
            print("\nStopping. Parking the lid at home.")
            chute.close()
            lid.go("home")
        finally:
            if hailo:
                hailo.close()


if __name__ == "__main__":
    main()
