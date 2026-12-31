"""The whole thing: wait for an item, figure out what it is, drop it in the right slice.

The item sits on the closed chute. The lid turns to the right slice, the chute
opens, then the chute closes and the lid goes back home the same way it came.

    python sort_bin.py --manual     # you type the category (tests the mechanics)
    python sort_bin.py              # AI picks the category (custom trash model)
    python sort_bin.py --stock      # use the stock 80-object model instead

The custom model (trash_ai.py) was trained on photos from this bin. The --stock AI uses the YOLOv8 model that ships with the AI HAT+. It already knows ~80
everyday objects (bottle, cup, banana, apple...). We map those to bins below.
Anything it doesn't recognise goes to garbage, because a wrong item in
recycling can contaminate the whole load.
"""
import argparse
import os
import time
from collections import Counter

import numpy as np
from picamera2 import Picamera2

import camera
from bin_hw import Bus, Chute, Lid, load_positions

# ---- tune these ----------------------------------------------------------
PIXEL_CHANGE = 30        # a pixel counts as "changed" if it differs by this much (0-255)
ITEM_AREA = 0.02         # item present if this fraction of the view changed (2%)
SETTLE_SECONDS = 0.8     # item must sit still this long before we classify
DROP_SECONDS = 1.2       # how long the chute stays open
MIN_SCORE = 0.40         # stock model: ignore AI guesses below this confidence
SURE_SCORE = 0.45        # custom model: less sure than this goes to garbage
DEFAULT_BIN = "garbage"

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


def capture_reference(cam, n=10):
    frames = [gray_small(cam.capture_array("lores")) for _ in range(n)]
    return np.mean(frames, axis=0)


def wait_for_item(cam, reference):
    print("\nWaiting for an item on the chute...")
    still_since = None
    prev = None
    while True:
        g = gray_small(cam.capture_array("lores"))
        changed = (np.abs(g - reference) > PIXEL_CHANGE).mean()
        moving = prev is not None and (np.abs(g - prev) > PIXEL_CHANGE).mean() > ITEM_AREA / 2
        prev = g
        if changed > ITEM_AREA and not moving:
            still_since = still_since or time.time()
            if time.time() - still_since >= SETTLE_SECONDS:
                return
        else:
            still_since = None
            if changed < ITEM_AREA / 4:
                reference = 0.95 * reference + 0.05 * g   # follow slow lighting changes


def make_ai_classifier():
    from picamera2.devices import Hailo

    hailo = Hailo(HEF)

    def classify(cam):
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

    def classify(cam):
        scores = ai.scores(cam.capture_array("main"))
        i = int(np.argmax(scores))
        looks = f", looks like {ai.looks_like}" if ai.looks_like else ""
        if scores[i] < SURE_SCORE:
            return DEFAULT_BIN, f"not sure, best guess was {CLASSES[i]} ({scores[i]:.0%}{looks})"
        return CLASSES[i], f"{scores[i]:.0%} sure{looks}"

    return ai, classify


def manual_classifier(bins):
    keys = {b[0]: b for b in bins}

    def classify(cam):
        while True:
            k = input(f"What is it? {'/'.join(keys)} > ").strip().lower()[:1]
            if k in keys:
                return keys[k], "typed by hand"

    return classify


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manual", action="store_true", help="type the category instead of using AI")
    ap.add_argument("--stock", action="store_true", help="use the stock 80-object model")
    args = ap.parse_args()

    pos = load_positions()
    bins = [b for b in pos["lid"] if b != "home"]
    os.makedirs("logs", exist_ok=True)

    with Bus() as bus, Picamera2() as cam:
        hailo = None
        if args.manual:
            classify = manual_classifier(bins)
        else:
            try:
                hailo, classify = make_ai_classifier() if args.stock else make_custom_classifier()
            except Exception as e:
                raise SystemExit(f"AI not ready ({e}). Run `hailortcli fw-control identify`, or use --manual.")

        camera.start(cam, ai_stream=True)   # full view + autofocus, same as 09

        lid = Lid(bus, pos)
        chute = Chute(bus, pos)
        chute.close()
        lid.go("home")
        print("Keep the chute EMPTY for a few seconds...")
        camera.lock_colours(cam, ask=False)
        reference = capture_reference(cam)
        zooms = hasattr(hailo, "set_empty")      # the custom AI zooms in using an empty-chute photo
        if zooms:
            hailo.set_empty(cam.capture_array("main"))

        try:
            while True:
                wait_for_item(cam, reference)
                stamp = int(time.time())
                cam.capture_file(f"logs/{stamp}.jpg")     # keep every item for training + B-roll
                target, why = classify(cam)
                if target not in pos["lid"]:
                    print(f"  '{target}' has no taught position, using {DEFAULT_BIN}")
                    target = DEFAULT_BIN
                print(f"  -> {target}   [{why}]")

                lid.go(target)
                chute.open()
                time.sleep(DROP_SECONDS)
                chute.close()
                lid.go("home")

                time.sleep(0.5)
                reference = capture_reference(cam)
                if zooms:
                    hailo.set_empty(cam.capture_array("main"))
        except KeyboardInterrupt:
            print("\nStopping. Parking the lid at home.")
            chute.close()
            lid.go("home")
        finally:
            if hailo:
                hailo.close()


if __name__ == "__main__":
    main()
