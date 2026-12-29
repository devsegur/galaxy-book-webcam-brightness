"""Webcam auto brightness: finds the face (NPU, else CPU) and moves the gain until it is well lit.

Started by webcam-auto.path when camera-relay writes a frame (the relay only does it
while an app uses the camera). Ends by itself when frames stop.
Frames stay in RAM, are deleted after reading and are never sent anywhere.
"""
import importlib.util
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FRAME = os.path.join(os.environ["XDG_RUNTIME_DIR"], "webcam-gain", "frame.bgr")
SIZE = 300  # model input, the relay already scales to it
TARGET = 150  # face brightness wanted, 0-255
CLIP_LEVEL, CLIP_MAX = 245, 0.15  # at most 15% of the face may be blown out
DEADBAND = 0.3  # stops; smaller errors are left alone so the picture does not pump
CLOSE_ENOUGH = 0.1  # once moving, go on until this close
BRIGHTEN_FRAMES, DARKEN_FRAMES = 2, 6  # frames that must agree; a flash must not darken
MAX_STEP = 0.4  # stops per change (at most one change per second)
GLIDE_STEP, GLIDE_WAIT = 0.04, 0.05  # each change is a short fade, not a jump
DARK_ROOM = 45  # mean of the picture; faces are found from about here
MAX_GAIN = 4096  # above 4x there is too much grain
IDLE_EXIT = 8  # seconds without frames
EXPOSURE, ANALOGUE = 0x00980911, 0x009E0903


def load_gain():
    path = os.path.expanduser("~/.local/bin/webcam-gain.py")
    spec = importlib.util.spec_from_file_location("webcam_gain", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_model():
    import openvino as ov
    core = ov.Core()
    core.set_property({"CACHE_DIR": os.path.expanduser("~/.cache/webcam-gain")})
    model = core.read_model(HERE + "/model/face-detection-retail-0005.xml")
    for device in ("NPU", "CPU"):
        if device not in core.available_devices:
            continue
        config = {"PERFORMANCE_HINT": "LATENCY"}
        if device == "CPU":
            config["INFERENCE_NUM_THREADS"] = 1  # 2% of a core instead of 11%
        try:
            compiled = core.compile_model(model, device, config)
            compiled(np.zeros((1, 3, SIZE, SIZE), np.float32))
            print("face detection on", device, flush=True)
            return compiled
        except Exception as e:  # a driver mismatch must not stop auto brightness
            print(device, "failed:", str(e).splitlines()[0], flush=True)
    sys.exit("no device can run the model")


def read_frame():
    try:
        with open(FRAME, "rb") as f:
            data = f.read()
        os.unlink(FRAME)
    except FileNotFoundError:
        return None
    if len(data) != SIZE * SIZE * 3:
        return None  # caught in the middle of a write
    return np.frombuffer(data, np.uint8).reshape(SIZE, SIZE, 3)


def find_face(model, frame):
    """Pixels of the middle of the largest face, or None."""
    out = model(frame.transpose(2, 0, 1)[None].astype(np.float32))[0].reshape(-1, 7)
    faces = [d for d in out if d[0] >= 0 and d[2] > 0.6]
    if not faces:
        return None
    x0, y0, x1, y1 = max(faces, key=lambda d: (d[5] - d[3]) * (d[6] - d[4]))[3:7] * SIZE
    w, h = x1 - x0, y1 - y0
    # Leave out hair and background at the edges of the box.
    a, b = int(max(0, y0 + h * 0.2)), int(min(SIZE, y1 - h * 0.1))
    c, d = int(max(0, x0 + w * 0.15)), int(min(SIZE, x1 - w * 0.15))
    skin = frame[a:b, c:d]
    return skin if skin.size else None


def wanted_stops(skin, taste=0.0):
    """How much to brighten (+) or darken (-) the face, in powers of 2.

    taste: how much brighter or darker than normal the user likes it, same unit.
    """
    luma = skin @ np.array([0.114, 0.587, 0.299])
    stops = taste + 2.2 * math.log2(TARGET / max(float(np.median(luma)), 1.0))
    # Brighten only as far as the bright side of the face allows. Without this,
    # side light makes "too bright" and "too dark" take turns and the picture pumps.
    allowed = min(0.5, CLIP_MAX * 2 ** taste)
    bright = float(np.quantile(skin.max(axis=2), 1 - allowed))
    if bright > CLIP_LEVEL:
        return min(stops, -DEADBAND)
    if stops > 0:
        stops = min(stops, max(0.0, 2.2 * math.log2((CLIP_LEVEL - 10) / max(bright, 1.0))))
    return stops


class Decider:
    """Says when to act: starts on a clear error that lasts, then goes all the way."""

    def __init__(self, taste):
        self.taste, self.moving, self.agree, self.sign = taste, False, 0, 0

    def act(self, stops, taste):
        if taste != self.taste:  # the user moved the slider: answer at once
            self.taste, self.moving, self.agree = taste, True, DARKEN_FRAMES
        if abs(stops) < (CLOSE_ENOUGH if self.moving else DEADBAND):
            self.moving, self.agree = False, 0
            return False
        sign = 1 if stops > 0 else -1
        self.agree = self.agree + 1 if sign == self.sign or self.agree >= DARKEN_FRAMES else 1
        self.sign = sign
        if self.agree < (BRIGHTEN_FRAMES if sign > 0 or self.moving else DARKEN_FRAMES):
            return False
        self.moving, self.agree = True, 0
        return True


def frame_stops(frame):
    """No face: only leave a picture too blown out or too dark for a face to be seen."""
    if float((frame.max(axis=2) > CLIP_LEVEL).mean()) > 0.5:
        return -1.0
    # Below 3 it is not a dark room: the relay sends black until the camera is ready.
    return 1.0 if 3 < float(frame.mean()) < DARK_ROOM else 0.0


def next_gain(gain, stops, camera_at_limit, min_gain=128):
    # The camera's own auto-exposure undoes extra gain until it is at its limit.
    if stops > 0 and gain >= 1024 and not camera_at_limit:
        return gain
    step = max(-MAX_STEP, min(MAX_STEP, stops * 0.9))
    return round(max(min_gain, min(MAX_GAIN, gain * 2 ** step)))


def glide(cam, fd, old, new):
    steps = max(1, math.ceil(abs(math.log2(new / old)) / GLIDE_STEP))
    for i in range(1, steps + 1):
        cam.apply(fd, round(old * (new / old) ** (i / steps)))
        time.sleep(GLIDE_WAIT)
    read_frame()  # drop the frame taken during the fade


def main():
    cam = load_gain()
    fd = cam.open_sensor()
    model = load_model()
    last_frame = time.monotonic()
    decider = Decider(cam.taste())
    while time.monotonic() - last_frame < IDLE_EXIT:
        time.sleep(0.2)
        frame = read_frame()
        if frame is None:
            continue
        last_frame = time.monotonic()
        taste = cam.taste()
        skin = find_face(model, frame)
        stops = frame_stops(frame) if skin is None else wanted_stops(skin, taste)
        if not decider.act(stops, taste):
            continue
        gain = cam.current(fd)
        limit = cam.get(fd, ANALOGUE) >= 235 and cam.get(fd, EXPOSURE) >= 2900
        new = next_gain(gain, stops, limit or gain < 1024, cam.MIN_GAIN)
        if new != gain:
            glide(cam, fd, gain, new)
    try:
        os.unlink(FRAME)
    except FileNotFoundError:
        pass


if __name__ == "__main__":
    main()
