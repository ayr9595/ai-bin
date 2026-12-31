"""Try the custom trash model without moving any servos.

Put an item on the chute, press Enter, and it says which bin it would pick.
Every photo is saved in test_photos/ so mistakes can be used for training later.
"""
import os
import time

import numpy as np
from picamera2 import Picamera2

import camera
from trash_ai import CLASSES, TrashAI

ai = TrashAI()
print("Running on:", ai.where)
os.makedirs("test_photos", exist_ok=True)

try:
    with Picamera2() as cam:
        camera.start(cam, ai_stream=True)
        camera.lock_colours(cam)
        ai.set_empty(cam.capture_array("main"))     # the chute is still empty here
        while input("\nPut an item on, press Enter (q to quit): ").strip().lower() != "q":
            start = time.time()
            scores = ai.scores(cam.capture_array("main"))
            took = time.time() - start
            for i in np.argsort(-scores):
                print(f"  {CLASSES[i]:10s} {scores[i]:4.0%} {'#' * int(scores[i] * 30)}")
            best = CLASSES[int(np.argmax(scores))]
            cam.capture_file(f"test_photos/{int(time.time() * 1000)}_{best}.jpg")
            if ai.looks_like:
                print(f"  looks like: {ai.looks_like}")
            print(f"  -> {best}  ({took:.1f}s)")
finally:
    ai.close()
