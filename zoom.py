"""Finds the item on the chute, so the AI can zoom in on it.

It compares the photo with a photo of the empty chute. Whatever changed is the item.
Without zooming, a small piece of cardboard is only a few pixels wide by the time the AI sees it.
"""
import numpy as np
from PIL import Image, ImageFilter

W, H = 480, 270              # size used for comparing, small so it's fast
CHANGE = 16                  # higher = only bigger differences count as the item
SOFTEN = 1.0                 # blur before comparing, so focus wobble isn't an item
SMOOTH = 8                   # changes spread wider than about this many pixels are light, not an item
DARKER_COUNTS = 0.5          # getting darker counts half as much as getting brighter (shadows)


def small(frame):
    return Image.fromarray(np.ascontiguousarray(frame[:, :, :3])).resize((W, H), Image.BOX)


def blur(a, radius):
    """Blur one layer of numbers (0-255)."""
    return np.asarray(Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(radius)), dtype=np.float32)


def box_blur(a, r):
    """Average over a (2r+1) square, done twice (close to a Gaussian). Works on any numbers."""
    for _ in range(2):
        for axis in (0, 1):
            p = np.pad(a, [(r + 1, r) if ax == axis else (0, 0) for ax in range(a.ndim)], mode="edge")
            c = np.cumsum(p, axis=axis, dtype=np.float64)
            a = ((np.take(c, range(2 * r + 1, c.shape[axis]), axis=axis) -
                  np.take(c, range(0, c.shape[axis] - 2 * r - 1), axis=axis)) / (2 * r + 1)).astype(np.float32)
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
        img = small(empty_frame)
        self.empty = self.prep(img)
        self.area = chute_area(img) if area is None else area
        yy, xx = np.mgrid[0:H, 0:W] / np.array([H, W]).reshape(2, 1, 1) - 0.5
        self.terms = np.stack([np.ones_like(xx), xx, yy, xx * xx, yy * yy, xx * yy], -1)

    def update(self, empty_frame, amount=0.25):
        """Blend a new photo of the (still empty) chute in, to follow slow light changes. Cheap."""
        self.empty = (1 - amount) * self.empty + amount * self.prep(small(empty_frame))

    @staticmethod
    def prep(img):
        """Soften the photo a little, so small focus changes don't look like an item."""
        return np.asarray(img.filter(ImageFilter.GaussianBlur(SOFTEN)), dtype=np.float32)

    def light_map(self, a, b, area):
        """How much brighter or darker each part of the chute got, as a smooth curve.

        Light from a window or a lamp changes smoothly across the chute, an item doesn't.
        So it fits a gentle curve to the change, ignoring the spots that fit worst (the item).
        """
        t = self.terms[area][::7]
        ratio = ((a[area] + 4) / (b[area] + 4))[::7]
        keep = np.ones(len(t), dtype=bool)
        for _ in range(3):
            coef = np.linalg.lstsq(t[keep], ratio[keep], rcond=None)[0]
            err = np.abs(t @ coef - ratio).max(1)
            keep = err <= np.percentile(err, 70)
        return np.clip(self.terms @ coef, 0.3, 3)

    def find(self, frame):
        """Return (left, top, right, bottom) as fractions of the photo, or None if nothing changed."""
        a, b, area = self.prep(small(frame)), self.empty, self.area
        b = b * self.light_map(a, b, area)             # undo changes in the light across the chute
        d = a - b
        # Keep only sharp changes. Light and shadows change gently across the chute, items have edges.
        d = d - box_blur(d, SMOOTH)
        light = d.mean(2)
        # A shadow only makes things darker, so darker counts for less than brighter
        light = np.where(light > 0, light, DARKER_COUNTS * light)
        colour = np.max([blur(np.abs(d[:, :, c] - d.mean(2)), 1.2) for c in range(3)], axis=0)
        ga, gb = a.mean(2), b.mean(2)
        edges = np.zeros((H, W), dtype=np.float32)
        lap = [np.abs(4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]) for g in (ga, gb)]
        edges[1:-1, 1:-1] = np.maximum(lap[0] - lap[1], 0)              # catches white things on a white chute
        change = 1.6 * colour + 0.75 * blur(np.abs(light), 1.2) + 2.5 * blur(edges * 8, 2) / 8
        m = grow(shrink_mask((change > CHANGE) & area, 3), 3)
        labels, n = blobs(grow(m, 13))
        if n == 0:
            return None
        size = np.array([(change * (m & (labels == i + 1))).sum() for i in range(n)])
        if size.max() < 700:
            return None
        ys, xs = np.nonzero(m & np.isin(labels, 1 + np.nonzero(size > 0.25 * size.max())[0]))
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
