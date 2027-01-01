"""The bin's AI: looks at a photo of the chute and says garbage, recycling or compost.

How it decides:
  1. It compares the photo to a photo of the empty chute to find the item, and zooms in on it
     (zoom.py). Small pieces are too blurry otherwise.
  2. The "object" model looks at the zoomed photo. It's PE-Core, made by Meta from billions of
     captioned photos. It matches what it sees to a list of about 520 object names, like
     "a pencil" or "an apple core", and each name belongs to a bin. It also got a small extra layer
     trained on photos from this bin, thousands of made-up ones (real trash photos pasted onto the
     chute) and thousands of photos of other people's trash. It runs on the Pi's processor.
     It also remembers the photos this bin was trained on. If the item looks almost the same as
     one of them, that photo's bin gets extra votes.
  3. If that wasn't a clear win, PE-Core's big brother looks at the same zoomed photo, and its
     opinion counts double. It's a lot slower but better with trash it has never seen. Its file is
     too big for GitHub, so it's stored in 4 parts.
  4. The small custom model, trained only on trash photos, runs on the AI HAT if it can. Its vote
     counts for less, because it calls too many things recycling.

It can also tell when there's nothing on the chute: nothing_there is True when the first look says the
photo is just a bare chute, even with a shadow on it or out of focus. It learned that from 77 photos of
the bin sorting nothing at all.

Recycling also has to win by a bit (RECYCLING_PENALTY), since one wrong thing in the
recycling can ruin the good stuff.
"""
import glob
import os

import numpy as np
from PIL import Image

import zoom

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "models")
HEF = os.path.join(MODELS, "trash.hef")
ONNX = os.path.join(MODELS, "trash.onnx")
CLASSES = ["compost", "garbage", "recycling"]   # alphabetical, same order as training
SIZE = 224                   # picture size for the small custom model
ZOOM_SIZE = 512              # size of the zoomed photo of the item
FAST_SIZE = 224              # picture size for the object model
BIG_SIZE = 336               # picture size for its big brother
LOOK_TWICE = True            # False = never ask the big one: faster, but less accurate
SURE_ENOUGH = 4              # skip the big one when the first look is this sure, higher = asks it more often
BIG_VOTE = 2                 # how much the big one counts next to the first look
TAUGHT_VOTE = 0.6            # 0 = only trust the object names, 1 = only trust the extra trained layer
SMALL_MODEL_VOTE = 0.15      # how much the small custom model counts
MEMORY_VOTE = 30             # how much a photo it remembers counts, 0 = off
MEMORY_MATCH = 0.85          # how alike (0 to 1) two photos have to be before memory counts
RECYCLING_PENALTY = 0.75     # higher = fewer things go in recycling, 0 = off
EMPTY_SCORE = 0.3            # how sure it has to be that the chute is bare (about -1 to 1), higher = says it less often


def shrink(frame):
    """Squash the whole 16:9 camera view into the 224x224 square the models expect."""
    return np.array(Image.fromarray(np.ascontiguousarray(frame[:, :, :3])).resize((SIZE, SIZE), Image.BICUBIC))


def log_softmax(z):
    z = z - z.max()
    return z - np.log(np.exp(z).sum())


def resize(picture, size):
    """Any picture to a square of this size."""
    how = Image.BOX if picture.shape[0] > 2 * size else Image.BICUBIC
    return np.array(Image.fromarray(np.ascontiguousarray(picture[:, :, :3])).resize((size, size), how))


class ObjectModel:
    """The models that know everyday objects by name: a fast one, and a big one for hard cases."""

    def __init__(self):
        import onnxruntime
        self.head = dict(np.load(os.path.join(MODELS, "see_head.npz")))
        self.fast = onnxruntime.InferenceSession(os.path.join(MODELS, "see_fast.onnx"),
                                                 providers=["CPUExecutionProvider"])
        self.big = None
        self.emptiness = -1.0        # how much the last photo looked like a bare chute
        parts = sorted(glob.glob(os.path.join(MODELS, "see_pe.onnx.part*")))
        if LOOK_TWICE and parts:
            whole_file = b"".join(open(p, "rb").read() for p in parts)
            self.big = onnxruntime.InferenceSession(whole_file, providers=["CPUExecutionProvider"])

    def look(self, picture, which):
        """Log scores for the 3 bins from one square picture, how well each name fits, and what it saw."""
        net, size = (self.fast, FAST_SIZE) if which == "fast" else (self.big, BIG_SIZE)
        h = self.head
        image = resize(picture, size).astype(np.float32).transpose(2, 0, 1)[None] / 255
        seen = net.run(None, {"image": image})[0][0]
        match = 80 * h[which + "_text"] @ seen
        names = log_softmax(np.array([np.logaddexp.reduce(match[h["word_bin"] == b]) for b in range(3)]))
        taught = h[which + "_w"] @ (seen - h[which + "_mean"]) + h[which + "_b"]
        votes = TAUGHT_VOTE * log_softmax(names + taught) + (1 - TAUGHT_VOTE) * names
        return votes, np.exp(log_softmax(match)), seen

    def remember(self, seen):
        """Extra votes if this item looks a lot like one it was already shown."""
        alike = self.head["memory"].astype(np.float32) @ seen
        best = np.array([alike[self.head["memory_bin"] == b].max() for b in range(3)])
        sure = np.clip((best.max() - MEMORY_MATCH) / (1 - MEMORY_MATCH), 0, 1)
        return MEMORY_VOTE * sure * (best - best.max())

    def lead(self, votes):
        """How far ahead the best bin is of the second best."""
        votes = votes.copy()
        votes[CLASSES.index("recycling")] -= RECYCLING_PENALTY
        second, first = np.sort(votes)[-2:]
        return first - second

    def vote(self, frame, box):
        """Log scores for the 3 bins, plus how well each object name fits."""
        picture = zoom.zoom(frame, box, ZOOM_SIZE) if box is not None else frame
        votes, names, seen = self.look(picture, "fast")
        if "empty_w" in self.head:
            self.emptiness = float(self.head["empty_w"] @ (seen / np.linalg.norm(seen)) + self.head["empty_b"])
            if self.emptiness > EMPTY_SCORE:
                return 2 * votes, names          # nothing there, so don't waste time on a second look
        memory = self.remember(seen)
        total = 2 * votes + memory
        if self.big and self.lead(total) <= SURE_ENOUGH:
            big_votes, big_names, _ = self.look(picture, "big")
            total = 2 * (votes + BIG_VOTE * big_votes) / (1 + BIG_VOTE) + memory
            names = names + BIG_VOTE * big_names
        return total, names

    def best_name(self, names, bin_number):
        """The best fitting object name out of the ones that belong in this bin."""
        return str(self.head["words"][int(np.argmax(names * (self.head["word_bin"] == bin_number)))])


class TrashAI:
    def __init__(self):
        self.hailo = self.net = self.objects = self.finder = None
        self.looks_like = ""
        self.nothing_there = False   # True when the last photo was just a bare chute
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
            self.objects = ObjectModel()
            self.where += " + object model"
        except ImportError:
            print("The object model is OFF, so expect worse guesses. To turn it on:")
            print("  pip install onnxruntime --break-system-packages")

    def set_empty(self, frame):
        """Show it the empty chute once, so it can tell where the item is and zoom in on it."""
        self.finder = zoom.ItemFinder(frame)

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

        Bigger frames are better, because it zooms in. self.looks_like is then the best
        matching object name in the bin it picked. Check self.nothing_there before you trust them.
        """
        small = shrink(frame)
        own = self.small_scores(small)
        if not self.objects:
            return own
        box = self.finder.find(frame) if self.finder else None
        votes, names = self.objects.vote(frame, box)
        # believe it sooner if nothing stood out on the chute in the first place
        self.nothing_there = self.objects.emptiness > (EMPTY_SCORE if box or not self.finder else 0)
        votes = votes + SMALL_MODEL_VOTE * np.log(own + 1e-4)
        votes[CLASSES.index("recycling")] -= RECYCLING_PENALTY
        self.looks_like = self.objects.best_name(names, int(np.argmax(votes)))
        return np.exp(log_softmax(votes))

    def close(self):
        if self.hailo:
            self.hailo.close()
