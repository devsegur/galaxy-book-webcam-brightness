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
TARGET = 135  # face brightness wanted, 0-255
CLIP_LEVEL, CLIP_MAX = 245, 0.04  # at most 4% of the face may be blown out
DEADBAND = 0.3  # stops; smaller errors are left alone so the picture does not pump
MAX_STEP = 0.4  # stops per change (at most one change per second)
MIN_GAIN, MAX_GAIN = 128, 4096  # above 4x there is too much grain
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


def wanted_stops(skin):
    """How much to brighten (+) or darken (-) the face, in powers of 2."""
    luma = skin @ np.array([0.114, 0.587, 0.299])
    stops = 2.2 * math.log2(TARGET / max(float(np.median(luma)), 1.0))
    # Brighten only as far as the bright side of the face allows. Without this,
    # side light makes "too bright" and "too dark" take turns and the picture pumps.
    bright = float(np.quantile(skin.max(axis=2), 1 - CLIP_MAX))
    if bright > CLIP_LEVEL:
        return min(stops, -0.5)
    stops = min(stops, 2.2 * math.log2((CLIP_LEVEL - 10) / max(bright, 1.0)))
    if stops < 0 and np.median(luma) <= TARGET:
        return 0.0
    return 0.0 if abs(stops) < DEADBAND else stops


def frame_stops(frame):
    """No face: only leave a picture so blown out that a face could not be seen."""
    return -1.0 if float((frame.max(axis=2) > CLIP_LEVEL).mean()) > 0.5 else 0.0


def next_gain(gain, stops, camera_at_limit):
    # The camera's own auto-exposure undoes extra gain until it is at its limit.
    if stops > 0 and gain >= 1024 and not camera_at_limit:
        return gain
    step = max(-MAX_STEP, min(MAX_STEP, stops * 0.6))
    return round(max(MIN_GAIN, min(MAX_GAIN, gain * 2 ** step)))


def main():
    cam = load_gain()
    fd = cam.open_sensor()
    model = load_model()
    last_frame = time.monotonic()
    calm = 0
    while time.monotonic() - last_frame < IDLE_EXIT:
        time.sleep(0.2)
        frame = read_frame()
        if frame is None:
            continue
        last_frame = time.monotonic()
        skin = find_face(model, frame)
        stops = frame_stops(frame) if skin is None else wanted_stops(skin)
        # Two frames in a row must agree: a hand or a flash does not move the gain.
        calm = 0 if stops == 0 else calm + 1
        if calm < 2:
            continue
        gain = cam.current(fd)
        limit = cam.get(fd, ANALOGUE) >= 235 and cam.get(fd, EXPOSURE) >= 2900
        new = next_gain(gain, stops, limit or gain < 1024)
        if new != gain:
            cam.apply(fd, new)
            calm = 0  # look at the result before the next change
    try:
        os.unlink(FRAME)
    except FileNotFoundError:
        pass


if __name__ == "__main__":
    main()
