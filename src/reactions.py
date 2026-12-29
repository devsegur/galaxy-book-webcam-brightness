"""Webcam reactions: finds hand gestures and tells the video element "webcamfx" what to draw.

One thumb up: thumb. Two thumbs up: fireworks. Two victory hands: confetti.

Started by webcam-reactions.path when webcamfx writes a picture (only while the switch is
on and an app uses the camera). Ends by itself when pictures stop. Pictures stay in RAM,
are deleted after reading and are never sent anywhere.

The four models are MediaPipe's gesture recognizer (Google, Apache 2.0), run by OpenVINO.
The steps between them follow MediaPipe's: palm box, turned square around the hand,
21 points, gesture.
"""
import math
import os
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(os.environ["XDG_RUNTIME_DIR"], "webcam-gain")
PICTURE, TRIGGER = os.path.join(DIR, "hand.rgb"), os.path.join(DIR, "fx")
W, H = 480, 270
GESTURES = ["None", "Closed_Fist", "Open_Palm", "Pointing_Up", "Thumb_Down", "Thumb_Up",
            "Victory", "ILoveYou"]
MIN_PALM, MIN_HAND, MIN_GESTURE = 0.5, 0.5, 0.6
HOLD = 5  # pictures in a row (5 per second): about 1 second, so it does not fire by accident
LENGTH = {"thumb": 2.4, "confetti": 4.0, "fireworks": 4.6}  # seconds, same as webcamfx.c
IDLE_EXIT = 8  # seconds without pictures; longer than any effect, which pauses them


def palm_anchors():
    points = []
    for cells, each in ((24, 2), (12, 6)):
        for y in range(cells):
            for x in range(cells):
                points += [((x + 0.5) / cells, (y + 0.5) / cells)] * each
    return np.array(points, np.float32)


ANCHORS = palm_anchors()


def sample(image, xs, ys):
    """Bilinear reading of image at float positions, black outside. 0 to 1."""
    h, w = image.shape[:2]
    x0, y0 = np.floor(xs).astype(int), np.floor(ys).astype(int)
    fx, fy = (xs - x0)[..., None], (ys - y0)[..., None]
    padded = np.pad(image, ((1, 1), (1, 1), (0, 0))).astype(np.float32)

    def at(x, y):
        return padded[np.clip(y + 1, 0, h + 1), np.clip(x + 1, 0, w + 1)]

    top = at(x0, y0) * (1 - fx) + at(x0 + 1, y0) * fx
    low = at(x0, y0 + 1) * (1 - fx) + at(x0 + 1, y0 + 1) * fx
    return ((top * (1 - fy) + low * fy) / 255).astype(np.float32)


class Hands:
    def __init__(self):
        import openvino as ov
        core = ov.Core()
        core.set_property({"CACHE_DIR": os.path.expanduser("~/.cache/webcam-gain")})

        def load(name):
            model = core.read_model(f"{HERE}/model/{name}.tflite")
            if model.inputs[0].partial_shape.is_dynamic:
                model.reshape({model.inputs[0]: [1, 128]})
            return core.compile_model(
                model, "CPU", {"PERFORMANCE_HINT": "LATENCY", "INFERENCE_NUM_THREADS": 1})

        self.palm = load("hand_detector")
        self.points = load("hand_landmarks_detector")
        self.embed = load("gesture_embedder")
        self.classify = load("canned_gesture_classifier")

    def palms(self, image):
        """Turned squares (x, y, size, angle) in pixels, best first, two at most.

        A wide picture is read as two overlapping squares: whole, hands are too small.
        """
        h, w = image.shape[:2]
        candidates = []
        for left in (0, w - h):
            grid = (np.arange(192) + 0.5) * h / 192 - 0.5
            xs, ys = np.meshgrid(grid + left, grid)
            out = self.palm(sample(image, xs, ys)[None])
            boxes = next(v for v in out.values() if v.shape[-1] == 18)[0]
            score = next(v for v in out.values() if v.shape[-1] == 1)[0, :, 0]
            score = 1 / (1 + np.exp(-np.clip(score, -100, 100)))
            for i in np.flatnonzero(score >= MIN_PALM):
                candidates.append((float(score[i]), left, boxes[i] / 192, ANCHORS[i]))
        found = []
        for _, left, box, anchor in sorted(candidates, key=lambda c: -c[0]):
            cx, cy = (box[:2] + anchor) * h + (left, 0)
            size = max(box[2], box[3]) * h
            if any(math.hypot(cx - f[4], cy - f[5]) < size * 0.6 for f in found):
                continue  # the same palm again
            keys = box[4:].reshape(7, 2)
            dx, dy = keys[2] - keys[0]  # wrist to middle finger
            angle = math.pi / 2 - math.atan2(-dy, dx)
            shift = 0.5 * box[3] * h  # the square covers the fingers too
            found.append((cx + shift * math.sin(angle), cy - shift * math.cos(angle),
                          size * 2.6, angle, cx, cy))
            if len(found) == 2:
                break
        return [f[:4] for f in found]

    def gesture(self, image, square):
        """(name, score, x, y) of the hand in a square, x and y from 0 to 1, or None."""
        cx, cy, size, angle = square
        h, w = image.shape[:2]
        cos, sin = math.cos(angle), math.sin(angle)
        grid = ((np.arange(224) + 0.5) / 224 - 0.5) * size
        u, v = np.meshgrid(grid, grid)
        crop = sample(image, cx + u * cos - v * sin - 0.5, cy + u * sin + v * cos - 0.5)
        out = self.points(crop[None])
        big = [out[i].reshape(21, 3) for i in range(len(out)) if out[i].size == 63]
        small = [float(out[i].reshape(-1)[0]) for i in range(len(out)) if out[i].size == 1]
        if small[0] < MIN_HAND:
            return None
        # Points inside the square are 0 to 224; the world points are in metres.
        flat, world = sorted(big, key=lambda p: -np.abs(p).max())
        flat = flat / 224
        px = np.stack([cx + size * ((flat[:, 0] - 0.5) * cos - (flat[:, 1] - 0.5) * sin),
                       cy + size * ((flat[:, 0] - 0.5) * sin + (flat[:, 1] - 0.5) * cos),
                       flat[:, 2] * size], 1)
        world = np.stack([world[:, 0] * cos - world[:, 1] * sin,
                          world[:, 0] * sin + world[:, 1] * cos, world[:, 2]], 1)

        def normal(p):
            p = p - p[0]
            return (p / (np.ptp(p[:, :2], axis=0).max() + 1e-5))[None].astype(np.float32)

        right = np.array([[small[1]]], np.float32)
        inputs = {}
        for port in self.embed.inputs:
            name = port.any_name
            inputs[name] = (right if tuple(port.shape) == (1, 1)
                            else normal(world) if "world" in name else normal(px))
        scores = self.classify(self.embed(inputs)[0])[0].reshape(-1)
        best = int(scores.argmax())
        x, y = px[:, 0].mean() / w, px[:, 1].min() / h
        return GESTURES[best], float(scores[best]), float(x), float(y)

    def look(self, image):
        hands = (self.gesture(image, square) for square in self.palms(image))
        return [g for g in hands if g]


class Reactions:
    """Turns gestures into one reaction: held for a second, then released before the next."""

    def __init__(self):
        self.held, self.count, self.released, self.quiet_until = None, 0, True, 0.0

    def see(self, hands, now):
        names = [g[0] for g in hands if g[1] >= MIN_GESTURE]
        want = ("fireworks" if names.count("Thumb_Up") == 2 else
                "confetti" if names.count("Victory") == 2 else
                "thumb" if names.count("Thumb_Up") == 1 else None)
        if want != self.held:
            self.held, self.count = want, 0
        self.count += 1
        if want is None:
            self.released = self.released or self.count >= 2
            return None
        if self.count < HOLD or not self.released or now < self.quiet_until:
            return None
        self.released, self.quiet_until = False, now + LENGTH[want] + 1
        x, y = next(g[2:] for g in hands if g[0] in ("Thumb_Up", "Victory"))
        return f"{want} {round(x * 1000)} {round(y * 1000)}"


def read_picture():
    try:
        with open(PICTURE, "rb") as f:
            data = f.read()
        os.unlink(PICTURE)
    except FileNotFoundError:
        return None
    return np.frombuffer(data, np.uint8).reshape(H, W, 3) if len(data) == W * H * 3 else None


def main():
    hands, reactions = Hands(), Reactions()
    last = time.monotonic()
    while time.monotonic() - last < IDLE_EXIT:
        time.sleep(0.05)
        picture = read_picture()
        if picture is None:
            continue
        last = time.monotonic()
        order = reactions.see(hands.look(picture), last)
        if order:
            with open(TRIGGER + ".tmp", "w") as f:
                f.write(order)
            os.replace(TRIGGER + ".tmp", TRIGGER)
            print(order.split()[0], flush=True)
    for path in (PICTURE, TRIGGER):
        if os.path.exists(path):
            os.unlink(path)


if __name__ == "__main__":
    main()
