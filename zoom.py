"""Finds the item on the chute, so the AI can zoom in on it.

It compares the photo with a photo of the empty chute. Whatever changed is the item.
Without zooming, a small piece of cardboard is only a few pixels wide by the time the AI sees it.
"""
import numpy as np
from PIL import Image, ImageFilter

W, H = 480, 270              # size used for comparing, small so it's fast
CHANGE = 16                  # higher = only bigger differences count as the item


def small(frame):
    return Image.fromarray(np.ascontiguousarray(frame[:, :, :3])).resize((W, H), Image.BOX)


def blur(a, radius):
    """Blur one layer of numbers (0-255)."""
    return np.asarray(Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(radius)), dtype=np.float32)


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
    def __init__(self, empty_frame):
        """empty_frame: a photo of the chute with nothing on it."""
        img = small(empty_frame)
        self.empty = np.asarray(img, dtype=np.float32)
        self.area = chute_area(img)

    def find(self, frame):
        """Return (left, top, right, bottom) as fractions of the photo, or None if nothing changed."""
        a, b, area = np.asarray(small(frame), dtype=np.float32), self.empty, self.area
        b = b * np.median((a[area] + 4) / (b[area] + 4), axis=0)        # ignore small light changes
        d = a - b
        light = d.mean(2)
        colour = np.max([blur(np.abs(d[:, :, c] - light), 1.2) for c in range(3)], axis=0)
        ga, gb = blur(a.mean(2), 1), blur(b.mean(2), 1)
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
