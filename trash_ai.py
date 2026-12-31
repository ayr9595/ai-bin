"""The bin's AI: looks at a photo of the chute and says garbage, recycling or compost.

Three AIs vote:
  1 and 2. Two "object" models (OpenCLIP, trained by other people on 400 million captioned
           photos). They compare the photo to a list of about 150 object names, like "a pencil"
           or "an apple core", and each name belongs to a bin. They also got a small extra
           layer trained on photos from this bin's own camera. They run on the Pi's processor.
  3.       The small custom model, trained only on trash photos. It runs on the AI HAT if
           it can. Its vote counts for less, because it calls too many things recycling.

Recycling also has to win by a bit (RECYCLING_PENALTY), since one wrong thing in the
recycling can ruin the good stuff.
"""
import os

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "models")
HEF = os.path.join(MODELS, "trash.hef")
ONNX = os.path.join(MODELS, "trash.onnx")
CLASSES = ["compost", "garbage", "recycling"]   # alphabetical, same order as training
SIZE = 224
SMALL_MODEL_VOTE = 0.15      # how much the small custom model counts
RECYCLING_PENALTY = 0.5      # higher = fewer things go in recycling, 0 = off


def shrink(frame):
    """Squash the whole 16:9 camera view into the 224x224 square the models expect."""
    return np.array(Image.fromarray(frame[:, :, :3]).resize((SIZE, SIZE), Image.BICUBIC))


def log_softmax(z):
    z = z - z.max()
    return z - np.log(np.exp(z).sum())


class ObjectModels:
    """The two models that know everyday objects by name."""

    def __init__(self):
        import onnxruntime
        self.head = dict(np.load(os.path.join(MODELS, "see_head.npz")))
        self.nets = {k: onnxruntime.InferenceSession(os.path.join(MODELS, f"see_{k}.onnx"),
                                                     providers=["CPUExecutionProvider"])
                     for k in ("b32", "b16")}

    def vote(self, small):
        """Return log scores for the 3 bins, plus the object name it looks most like."""
        h = self.head
        image = small.astype(np.float32).transpose(2, 0, 1)[None] / 255
        total, looks = np.zeros(3), 0
        for k, net in self.nets.items():
            seen = net.run(None, {"image": image})[0][0]
            match = 50 * h[k + "_text"] @ seen                      # how well each name fits
            names = np.array([np.logaddexp.reduce(match[h["word_bin"] == b]) for b in range(3)])
            names = log_softmax(names)
            taught = log_softmax(names + h[k + "_w"] @ ((seen - h[k + "_mean"]) * 10) + h[k + "_b"])
            total += (names + taught) / 4
            looks = looks + np.exp(log_softmax(match))
        return total, str(h["words"][int(np.argmax(looks))])


class TrashAI:
    def __init__(self):
        self.hailo = self.net = self.objects = None
        self.looks_like = ""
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
        try:
            self.objects = ObjectModels()
            self.where += " + object models"
        except ImportError:
            print("The object models are OFF, so expect worse guesses. To turn them on:")
            print("  pip install onnxruntime --break-system-packages")

    def small_scores(self, small):
        """The small custom model's three scores (they add up to 1)."""
        if self.hailo:
            out = self.hailo.run(small)
        else:
            blob = small.astype(np.float32).transpose(2, 0, 1)[None] / 255
            self.net.setInput(blob)
            out = self.net.forward()
        return np.asarray(out, dtype=np.float32).reshape(-1)

    def scores(self, frame):
        """Return the three scores (they add up to 1) for one camera frame.

        self.looks_like is then the object name the photo matches best.
        """
        small = shrink(frame)
        own = self.small_scores(small)
        if not self.objects:
            return own
        votes, self.looks_like = self.objects.vote(small)
        votes = votes + SMALL_MODEL_VOTE * np.log(own + 1e-4)
        votes[CLASSES.index("recycling")] -= RECYCLING_PENALTY
        return np.exp(log_softmax(votes))

    def close(self):
        if self.hailo:
            self.hailo.close()
