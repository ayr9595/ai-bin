"""The custom trash model: looks at a photo of the chute and says garbage, recycling or compost.

It was trained on about 3,000 free trash photos plus photos taken with this bin's own
camera (07_collect_data.py). It runs on the AI HAT if models/trash.hef exists,
otherwise on the Pi's normal processor with models/trash.onnx.
"""
import os

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
HEF = os.path.join(HERE, "models", "trash.hef")
ONNX = os.path.join(HERE, "models", "trash.onnx")
CLASSES = ["compost", "garbage", "recycling"]   # alphabetical, same order as training
SIZE = 224


def shrink(frame):
    """Squash the whole 16:9 camera view into the 224x224 square the model was trained on."""
    return np.array(Image.fromarray(frame[:, :, :3]).resize((SIZE, SIZE), Image.BICUBIC))


class TrashAI:
    def __init__(self):
        self.hailo = self.net = None
        if os.path.exists(HEF):
            try:
                from picamera2.devices import Hailo
                self.hailo = Hailo(HEF)
                self.where = "AI HAT"
            except Exception as e:
                print("AI HAT couldn't load the model, using the Pi processor instead:", e)
        if not self.hailo:
            import cv2
            self.net = cv2.dnn.readNetFromONNX(ONNX)
            self.where = "Pi processor"

    def scores(self, frame):
        """Return the three scores (they add up to 1) for one camera frame."""
        small = shrink(frame)
        if self.hailo:
            out = self.hailo.run(small)
        else:
            blob = small.astype(np.float32).transpose(2, 0, 1)[None] / 255
            self.net.setInput(blob)
            out = self.net.forward()
        return np.asarray(out, dtype=np.float32).reshape(-1)

    def close(self):
        if self.hailo:
            self.hailo.close()
