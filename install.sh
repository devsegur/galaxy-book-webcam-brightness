#!/usr/bin/env bash
# Installs for the current user only. No sudo. Safe to run again to update.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

LIB="$HOME/.local/lib/webcam-gain"
UNITS="$HOME/.config/systemd/user"
WIDGET=br.segur.webcambrilho
MODEL=face-detection-retail-0005
MODEL_URL="https://storage.openvinotoolkit.org/repositories/open_model_zoo/2023.0/models_bin/1/$MODEL/FP16"

die() { echo "ERROR: $*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || die "run it as your normal user, not root"
for c in gcc python3 curl sha384sum systemctl; do
    command -v "$c" >/dev/null || die "missing command: $c"
done
grep -qs '^ov02c10' /sys/class/video4linux/v4l-subdev*/name ||
    die "no ov02c10 camera sensor found (this project supports only that sensor)"
systemctl --user cat camera-relay.service >/dev/null 2>&1 ||
    die "camera-relay is not installed, see Requirements in README.md"
if grep -qs RELAY_COLOR_FILTER "$UNITS/camera-relay.service"; then
    echo "WARNING: your camera-relay.service sets RELAY_COLOR_FILTER; this install overrides it."
fi

echo "Files..."
mkdir -p "$LIB/model" "$LIB/tuning/simple" "$HOME/.local/bin" "$UNITS/camera-relay.service.d"
install -m 755 src/webcam-gain.py "$HOME/.local/bin/webcam-gain.py"
install -m 644 src/auto.py src/gaincap.c "$LIB/"
install -m 644 tuning/simple/ov02c10.yaml "$LIB/tuning/simple/"
# Build aside, then swap: a running relay may have the old library loaded.
gcc -O2 -Wall -shared -fPIC -o "$LIB/gaincap.so.new" src/gaincap.c
mv "$LIB/gaincap.so.new" "$LIB/gaincap.so"

echo "Face detection model..."
fetch() { # extension, sha384
    local file="$LIB/model/$MODEL.$1"
    if ! echo "$2  $file" | sha384sum --check --status 2>/dev/null; then
        curl -fsSL -o "$file.new" "$MODEL_URL/$MODEL.$1"
        echo "$2  $file.new" | sha384sum --check --status || die "wrong checksum: $MODEL.$1"
        mv "$file.new" "$file"
    fi
}
fetch xml ab274f1c676d239ce312b88c6b6ef146310afcec555123b9a964bc6bcbbfe88a1d15467b3079e9fb3ca8074087501d67
fetch bin e745bb7f1dc4a6ab8df277f406f1ac42303d579b5fd049928ddcfb8082760d648d50f0b870f959d828abac63d2df3288

echo "Reactions..."
PLUGINS="${XDG_DATA_HOME:-$HOME/.local/share}/gstreamer-1.0/plugins"
REACTIONS=no
if pkg-config --exists gstreamer-video-1.0 cairo 2>/dev/null; then
    mkdir -p "$PLUGINS"
    # shellcheck disable=SC2046
    gcc -O2 -Wall -shared -fPIC -o "$LIB/webcamfx.new" src/webcamfx.c \
        $(pkg-config --cflags --libs gstreamer-video-1.0 gstreamer-base-1.0 cairo) -lm
    mv "$LIB/webcamfx.new" "$PLUGINS/libgstwebcamfx.so"
    # Without the element the camera would not start, so check before using it.
    if gst-inspect-1.0 --exists webcamfx 2>/dev/null; then REACTIONS=yes; fi
fi
if [ "$REACTIONS" = yes ]; then
    install -m 644 src/reactions.py "$LIB/"
    GESTURES_SHA=3b9de56e90b12fe9c21082386c6fced067e5b118991202e57b76a34d9ece5badd1cf0a864cef0aa594d884ae1702954e
    if ! echo "$GESTURES_SHA  $LIB/model/gesture_recognizer.task" | sha384sum --check --status 2>/dev/null; then
        curl -fsSL -o "$LIB/model/gesture.new" https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task
        echo "$GESTURES_SHA  $LIB/model/gesture.new" | sha384sum --check --status || die "wrong checksum: gesture model"
        mv "$LIB/model/gesture.new" "$LIB/model/gesture_recognizer.task"
    fi
    # The .task file is a zip with two zips inside; the four models are in those.
    python3 -I - "$LIB/model" <<'PY'
import io, sys, zipfile
with zipfile.ZipFile(sys.argv[1] + "/gesture_recognizer.task") as outer:
    for part in outer.namelist():
        with zipfile.ZipFile(io.BytesIO(outer.read(part))) as inner:
            for name in ("hand_detector", "hand_landmarks_detector", "gesture_embedder", "canned_gesture_classifier"):
                if name + ".tflite" in inner.namelist():
                    with open(f"{sys.argv[1]}/{name}.tflite", "wb") as f:
                        f.write(inner.read(name + ".tflite"))
PY
else
    echo "  skipped: needs the GStreamer and cairo development packages (see README.md)"
fi

echo "OpenVINO (about 260 MB, in its own folder)..."
[ -x "$LIB/venv/bin/python" ] || python3 -m venv "$LIB/venv"
"$LIB/venv/bin/python" -c 'import openvino' 2>/dev/null ||
    "$LIB/venv/bin/pip" install --quiet --disable-pip-version-check 'openvino>=2026.5,<2027'
# Usage tracking (Google Analytics), not needed to run a model.
"$LIB/venv/bin/pip" uninstall --quiet --disable-pip-version-check -y openvino-telemetry 2>/dev/null || true

echo "Services..."
# camera-relay v0.3.59+ starts the camera with a launcher that takes no foreign video steps
# or libraries, so there everything runs in a second camera. See README.md.
SECOND=no
if [ -e /usr/local/bin/camera-relay-gst ]; then SECOND=yes; fi
install -m 644 systemd/webcam-auto.path systemd/webcam-auto.service "$UNITS/"
if [ "$SECOND" = yes ]; then
    rm -f "$UNITS/camera-relay.service.d/webcam-gain.conf"
    install -m 755 src/webcam-fx.sh "$LIB/"
    install -m 644 systemd/webcam-fx.service "$UNITS/"
else
    install -m 644 systemd/camera-relay-dropin.conf "$UNITS/camera-relay.service.d/webcam-gain.conf"
fi
if [ "$REACTIONS" = yes ]; then
    install -m 644 systemd/webcam-reactions.path systemd/webcam-reactions.service "$UNITS/"
fi
if [ "$REACTIONS" = yes ] && [ "$SECOND" = no ]; then
    # Same video steps as above, plus the element that draws, last.
    { echo '[Service]'; grep '^Environment="RELAY_COLOR_FILTER=' systemd/camera-relay-dropin.conf | sed 's/"$/ ! webcamfx"/'; } \
        > "$UNITS/camera-relay.service.d/webcam-reactions.conf"
else
    rm -f "$UNITS/camera-relay.service.d/webcam-reactions.conf"
fi
systemctl --user daemon-reload

if command -v kpackagetool6 >/dev/null; then
    echo "Tray widget..."
    if [ -d "$HOME/.local/share/plasma/plasmoids/$WIDGET" ]; then
        kpackagetool6 -t Plasma/Applet -u plasmoid >/dev/null
    else
        kpackagetool6 -t Plasma/Applet -i plasmoid >/dev/null
    fi
else
    echo "KDE Plasma 6 not found: no tray widget, use webcam-gain.py in a terminal."
fi

if [ "$SECOND" = yes ]; then
    systemctl --user enable webcam-fx.service 2>/dev/null
    cat <<'MSG'

Installed. Create the second camera (once, needs root), then start it:
  sudo install -m 644 systemd/webcam-effects-device.service /etc/systemd/system/
  sudo systemctl daemon-reload
  sudo systemctl enable --now webcam-effects-device.service
  systemctl --user restart camera-relay webcam-fx
In your apps, choose the camera "Webcam Effects".
MSG
    exit
fi

cat <<'MSG'

Installed. To turn it on, when you are not in a call:
  systemctl --user restart camera-relay
  systemctl --user restart plasma-plasmashell    # only to update the widget
  python3 ~/.local/bin/webcam-gain.py auto on    # or use the switch in the tray
MSG
