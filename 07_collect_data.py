"""Step 6 (do this a lot): build your own training photos.

Put an item on the chute, press a key, and a photo is saved into
dataset/<category>/. These are what you'll train the custom model on later,
and they make great B-roll for the video.

Keys:  g = garbage   r = recycling   c = compost   e = empty chute   q = quit
"""
import os
import time

from picamera2 import Picamera2

KEYS = {"g": "garbage", "r": "recycling", "c": "compost", "e": "empty"}

with Picamera2() as cam:
    cam.configure(cam.create_still_configuration(main={"size": (1280, 960)}))
    cam.start()
    time.sleep(2)
    while True:
        key = input("[g/r/c/e, q to quit] > ").strip().lower()
        if key == "q":
            break
        if key not in KEYS:
            continue
        folder = os.path.join("dataset", KEYS[key])
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{int(time.time() * 1000)}.jpg")
        cam.capture_file(path)
        count = len(os.listdir(folder))
        print(f"  saved {path}  ({count} {KEYS[key]} photos)")
