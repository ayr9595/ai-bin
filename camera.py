"""Camera setup shared by 06, 07 and sort_bin.py.

It matches 09_ai_photo_color.py, which worked on the Pi on 2026-12-29 (apple 78%, no blue tint):
  - full 16:9 sensor view, so the sides aren't trimmed off
  - continuous autofocus
  - white balance locked while the chute is empty, so items don't change the colours
  - the AI gets a 640x360 picture padded to 640x640
"""
import time

import numpy as np

SENSOR = {"output_size": (2304, 1296), "bit_depth": 10}   # the camera's full-view 16:9 mode
AI_SIZE = (640, 360)


def start(cam, main_size=(1920, 1080), ai_stream=False):
    """Set up and start the camera. ai_stream=True adds a small 640x360 picture for the AI."""
    streams = {"main": {"size": main_size, "format": "BGR888"}, "sensor": SENSOR}
    if ai_stream:
        streams["lores"] = {"size": AI_SIZE, "format": "BGR888"}
    cam.configure(cam.create_still_configuration(**streams))
    cam.start()
    cam.set_controls({"AfMode": 2})   # 2 = continuous autofocus
    time.sleep(2)


def lock_colours(cam, ask=True):
    """Lock white balance on the empty chute. Call it with nothing on the chute."""
    if ask:
        input("Leave the chute EMPTY, then press Enter: ")
    time.sleep(3)
    gains = cam.capture_metadata()["ColourGains"]
    cam.set_controls({"AwbEnable": False, "ColourGains": gains})
    print("Colours locked:", gains)
    return gains


def unlock(cam):
    """Let the camera adjust its colours and brightness again, before locking them for new light."""
    cam.set_controls({"AwbEnable": True, "AeEnable": True})


def lock_focus_and_light(cam):
    """Freeze focus and exposure on the empty chute.

    With autofocus left on, the camera refocuses down into the bin every time the
    chute opens, and for a moment the chute looks blurry. A blurry "empty chute"
    photo makes the sharp empty chute look like an item, so the bin sorts nothing.
    The chute is always the same distance from the camera, so one focus is enough.
    """
    if not cam.autofocus_cycle():                        # focus once on the chute, and wait
        print("  (autofocus wasn't sure, using its best guess)")
    m = cam.capture_metadata()
    controls = {"AfMode": 0, "AeEnable": False,
                "ExposureTime": m["ExposureTime"], "AnalogueGain": m["AnalogueGain"]}
    if "LensPosition" in m:
        controls["LensPosition"] = m["LensPosition"]
    cam.set_controls(controls)
    time.sleep(0.5)
    print(f"Focus and exposure locked (lens {m.get('LensPosition', '?')}, "
          f"exposure {m['ExposureTime']} us, gain {m['AnalogueGain']:.2f})")


def save(frame, path):
    """Save a camera array as a JPEG. "BGR888" arrays from picamera2 are in RGB order."""
    from PIL import Image
    Image.fromarray(np.ascontiguousarray(frame[:, :, :3])).save(path, quality=90)


def to_square(frame):
    """Pad a 640x360 picture with black bars to the 640x640 the AI model wants."""
    square = np.zeros((640, 640, 3), dtype=np.uint8)
    square[140:500] = frame[:, :, :3]
    return square
