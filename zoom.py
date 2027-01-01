"""Finds the item on the chute, so the bin knows when to sort and the AI can zoom in on it.

The chute has a fine brushed texture. A shadow makes it darker, but the texture is still there.
An item covers it up, even clear tape. So for every small spot it checks if the texture still matches
the photo of the empty chute, and the spots that don't match are the item.

This needs the camera's focus to stay locked, because a blurry photo has no texture.
"""
import numpy as np
from PIL import Image, ImageFilter

W, H = 480, 270              # size used for comparing, small so it's fast
FINE = 3                     # only details smaller than about this many pixels count as texture
SPOT = 6                     # size of the spots it compares
GONE = 0.2                   # a spot is surely covered when its texture matches less than this (1 = same)
DOUBTFUL = 0.5               # below this, a spot still counts if it touches one that's surely covered
SMALLEST = 60                # ignore covered areas smaller than this many pixels


def small(frame):
    return Image.fromarray(np.ascontiguousarray(frame[:, :, :3])).resize((W, H), Image.BOX)


def average(a, r):
    """Average over the (2r+1) square around each pixel."""
    for axis in (0, 1):
        n = a.shape[axis]
        p = np.pad(a, [(r + 1, r) if x == axis else (0, 0) for x in (0, 1)], mode="edge")
        c = np.cumsum(p, axis=axis, dtype=np.float32)
        a = (np.take(c, range(2 * r + 1, 2 * r + 1 + n), axis=axis) - np.take(c, range(n), axis=axis)) / (2 * r + 1)
    return a


def grow(mask, size):
    return np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(size))) > 0


def shrink_mask(mask, size):
    return np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.MinFilter(size))) > 0


def blobs(mask):
    """Label touching areas of a mask 1, 2, 3... (0 = nothing)."""
    m = mask[::3, ::3]
    labels = np.zeros(m.shape, dtype=np.int32)
    n = 0
    for y, x in zip(*np.nonzero(m)):
        if labels[y, x]:
            continue
        n += 1
        labels[y, x] = n
        todo = [(y, x)]
        while todo:
            a, b = todo.pop()
            for c, d in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
                if 0 <= c < m.shape[0] and 0 <= d < m.shape[1] and m[c, d] and not labels[c, d]:
                    labels[c, d] = n
                    todo.append((c, d))
    return labels.repeat(3, 0).repeat(3, 1)[:H, :W], n


def chute_area(empty):
    """True where the light chute is in the empty photo (not the green plastic or the black rim)."""
    a = np.asarray(empty, dtype=np.float32)
    top, low = a.max(2), a.min(2)
    m = (top - low < 0.37 * top) & (top > 0.45 * np.percentile(top, 90))
    m = grow(shrink_mask(m, 7), 7)
    labels, n = blobs(m)
    if n == 0:
        return np.ones((H, W), dtype=bool)
    m = labels == 1 + np.argmax([(labels == i + 1).sum() for i in range(n)])
    # fill each row from edge to edge, so shiny or dark spots on the chute still count
    out = np.zeros_like(m)
    for y in np.nonzero(m.any(1))[0]:
        x = np.nonzero(m[y])[0]
        out[y, x[0]:x[-1] + 1] = True
    return shrink_mask(out, 9)


class ItemFinder:
    def __init__(self, empty_frame, area=None):
        """empty_frame: a photo of the chute with nothing on it.

        area: where the chute is, from an earlier ItemFinder (finder.area). The chute
        doesn't move in the picture, so passing it skips the slowest part.
        """
        self.area = shrink_mask(chute_area(small(empty_frame)), 5) if area is None else area
        self.learn(self.texture(empty_frame))

    def learn(self, texture):
        self.empty = texture
        # also try it moved by 1 pixel each way, because the chute never closes in exactly the same spot
        self.moved = [np.roll(texture, (y, x), (0, 1)) for y in (-1, 0, 1) for x in (-1, 0, 1)]
        self.power = [average(t * t, SPOT) + 0.5 for t in self.moved]

    def update(self, empty_frame, amount=0.25):
        """Blend a new photo of the (still empty) chute in, to follow slow changes. Cheap."""
        self.learn((1 - amount) * self.empty + amount * self.texture(empty_frame))

    @staticmethod
    def texture(frame):
        """Just the fine details, without the light and shadows."""
        gray = np.asarray(small(frame).convert("L"), dtype=np.float32)
        return gray - average(gray, FINE)

    def match(self, frame):
        """How well each spot's texture matches the empty chute: 1 = the same, 0 = something's covering it."""
        t = self.texture(frame)
        power = average(t * t, SPOT) + 0.5
        return np.max([average(t * e, SPOT) / np.sqrt(power * p) for e, p in zip(self.moved, self.power)], axis=0)

    def find(self, frame):
        """Return (left, top, right, bottom) as fractions of the photo, or None if the chute is empty."""
        m = self.match(frame)
        gone = grow(shrink_mask((m < GONE) & self.area, 3), 3)
        item = gone | ((m < DOUBTFUL) & self.area)
        labels, n = blobs(grow(item, 3))
        if n == 0:
            return None
        size = np.bincount((labels * gone).ravel(), minlength=n + 1)[1:]
        if size.max() < SMALLEST:
            return None
        ys, xs = np.nonzero(item & np.isin(labels, 1 + np.nonzero(size > 0.25 * size.max())[0]))
        return (np.percentile(xs, 0.5) / W, np.percentile(ys, 0.5) / H,
                np.percentile(xs, 99.5) / W, np.percentile(ys, 99.5) / H)


def zoom(frame, box, size, extra=1.2, smallest=0.135):
    """Cut a square around the box (a bit bigger than the item) and resize it."""
    h, w = frame.shape[:2]
    side = int(min(max(max((box[2] - box[0]) * w, (box[3] - box[1]) * h) * extra, smallest * w), h))
    x = int(min(max((box[0] + box[2]) / 2 * w - side / 2, 0), w - side))
    y = int(min(max((box[1] + box[3]) / 2 * h - side / 2, 0), h - side))
    cut = np.ascontiguousarray(frame[y:y + side, x:x + side, :3])
    return np.asarray(Image.fromarray(cut).resize((size, size), Image.BICUBIC))
