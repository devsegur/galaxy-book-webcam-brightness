#!/usr/bin/env python3
"""Laptop webcam brightness (ov02c10 sensor, 1024 = 1x, range 128 to 8192).

webcam-gain.py          print the current gain
webcam-gain.py 3072     set the gain and remember it
webcam-gain.py auto on  let face detection set the brightness (auto off stops it)
webcam-gain.py auto 0.5 same, but brighter than normal (-1 to 1, 0 is normal)
webcam-gain.py reactions on  draw effects on hand gestures (reactions off stops it)
webcam-gain.py restore  apply the remembered gain (the sensor forgets it on reboot)

Above 1x: sensor digital gain. Below 1x: digital gain stays at 1x and
~/.local/lib/webcam-gain/gaincap.so, preloaded into camera-relay, reads the saved
value and caps the analogue gain of auto-exposure. Not with camera-relay v0.3.59+.

Backend of the Plasma tray widget "br.segur.webcambrilho".
"""
import fcntl
import glob
import os
import struct
import subprocess
import sys

S_CTRL, G_CTRL, DIGITAL_GAIN = 0xC008561C, 0xC008561B, 0x009F0905
UNIT, MAX_GAIN = 1024, 8192
# Below 1x needs gaincap.so inside camera-relay; its launcher (v0.3.59+) does not allow that.
MIN_GAIN = UNIT if os.path.exists("/usr/local/bin/camera-relay-gst") else 128
AUTO = "webcam-auto"
STATE = os.path.expanduser("~/.config/webcam-gain")
TASTE = STATE + "-taste"
REACTIONS = "webcam-reactions"
REACTIONS_ON = STATE + "-reactions"  # the video element looks for this file


def open_sensor():
    # The subdev number can change between boots, so find it by name.
    for name_file in glob.glob("/sys/class/video4linux/v4l-subdev*/name"):
        with open(name_file) as f:
            if f.read().startswith("ov02c10"):
                return os.open("/dev/" + name_file.split("/")[-2], os.O_RDWR)
    sys.exit("webcam sensor not found")


def get(fd, control=DIGITAL_GAIN):
    b = bytearray(struct.pack("Ii", control, 0))
    fcntl.ioctl(fd, G_CTRL, b)
    return struct.unpack("Ii", b)[1]


def put(fd, gain):
    b = bytearray(struct.pack("Ii", DIGITAL_GAIN, max(UNIT, gain)))
    fcntl.ioctl(fd, S_CTRL, b)


def saved():
    try:
        with open(STATE) as f:
            return int(f.read())
    except (OSError, ValueError):
        return UNIT


def save(value, path=STATE):
    # Replace in one step: the relay reads the gain file on every frame.
    with open(path + ".tmp", "w") as f:
        f.write(str(value))
    os.replace(path + ".tmp", path)


def taste():
    """How much brighter (+) or darker (-) than normal the user likes auto."""
    try:
        with open(TASTE) as f:
            return max(-1.0, min(1.0, float(f.read())))
    except (OSError, ValueError):
        return 0.0


def number(text):
    try:
        return float(text)
    except ValueError:
        return None


def current(fd):
    digital = get(fd)
    return max(MIN_GAIN, min(saved(), UNIT)) if digital == UNIT else digital


def apply(fd, gain):
    gain = max(MIN_GAIN, min(MAX_GAIN, gain))
    put(fd, gain)
    save(gain)


def systemctl(*args):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True).returncode == 0


def reactions():
    if not systemctl("cat", REACTIONS + ".path"):
        return "none"  # not installed
    return "on" if os.path.exists(REACTIONS_ON) else "off"


def switch_reactions(on):
    if reactions() == "none":
        sys.exit("reactions are not installed, see README.md")
    if on:
        systemctl("enable", "--now", REACTIONS + ".path")
        save("on", REACTIONS_ON)
        return
    if os.path.exists(REACTIONS_ON):
        os.unlink(REACTIONS_ON)
    systemctl("disable", "--now", REACTIONS + ".path")
    systemctl("stop", REACTIONS + ".service")
    picture = os.path.join(os.environ["XDG_RUNTIME_DIR"], "webcam-gain", "hand.rgb")
    if os.path.exists(picture):
        os.unlink(picture)


def main():
    args = sys.argv[1:]
    known = not args or args in (["restore"], ["auto", "on"], ["auto", "off"],
                                 ["reactions", "on"], ["reactions", "off"]) \
        or (len(args) == 1 and args[0].isdigit()) \
        or (len(args) == 2 and args[0] == "auto" and number(args[1]) is not None)
    if not known:
        sys.exit(__doc__)
    if args[:1] == ["reactions"]:
        switch_reactions(args[1] == "on")
        args = []
    fd = open_sensor()
    if args == ["restore"]:
        put(fd, saved())
    elif args[:1] == ["auto"] and args[1] != "off":
        if args[1] != "on":
            save(max(-1.0, min(1.0, number(args[1]))), TASTE)
        systemctl("enable", "--now", AUTO + ".path")
    elif args:
        # Setting a value by hand also turns auto off, else auto would undo it.
        systemctl("disable", "--now", AUTO + ".path")
        systemctl("stop", AUTO + ".service")
        if args[0] != "auto":
            apply(fd, int(args[0]))
    print(current(fd), "auto" if systemctl("is-enabled", AUTO + ".path") else "manual",
          taste(), reactions(), MIN_GAIN)


if __name__ == "__main__":
    main()
