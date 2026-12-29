#!/usr/bin/env bash
# Second camera, "Webcam Effects": reads the "Camera Relay" device, adds what this project
# does to the picture and shows the result as its own camera. Used with camera-relay
# v0.3.59 and newer, whose launcher (rightly) refuses foreign video steps.
# camera-relay's own monitor runs the steps only while an app uses this camera.
set -euo pipefail

# Virtual cameras are the ones without real hardware behind them.
FROM='' TO=''
for file in /sys/devices/virtual/video4linux/video*/name; do
    name=$(cat "$file" 2>/dev/null) || continue
    dev=/dev/$(basename "$(dirname "$file")")
    case "$name" in
        "Webcam Effects") TO=$dev ;;
        *"Camera Relay"*) FROM=$dev ;;
        *) OTHER=${OTHER:-$dev} ;; # camera-relay also accepts a device with another name
    esac
done
FROM=${FROM:-${OTHER:-}}
[ -n "$FROM" ] || { echo "camera-relay's virtual camera not found" >&2; exit 1; }
[ -n "$TO" ] || { echo "the virtual camera \"Webcam Effects\" not found, see README.md" >&2; exit 1; }
FRAMES="$XDG_RUNTIME_DIR/webcam-gain"
mkdir -p -m 700 "$FRAMES"
DRAW=()
if gst-inspect-1.0 --exists webcamfx 2>/dev/null; then DRAW=(! webcamfx); fi

exec /usr/local/bin/camera-relay-monitor "$TO" 1920 1080 -- \
    gst-launch-1.0 -q v4l2src "device=$FROM" \
    ! video/x-raw,format=YUY2,width=1920,height=1080 \
    ! queue leaky=downstream max-size-buffers=3 ! videobalance saturation=1.2 ! tee name=t \
    t. ! queue leaky=downstream max-size-buffers=1 ! videorate drop-only=true \
    ! video/x-raw,framerate=2/1 ! videoscale ! videoconvert \
    ! video/x-raw,format=BGR,width=300,height=300 \
    ! multifilesink "location=$FRAMES/frame.bgr" next-file=buffer sync=false async=false \
    t. ! queue leaky=downstream max-size-buffers=3 "${DRAW[@]}" \
    ! video/x-raw,format=YUY2,width=1920,height=1080 ! fdsink fd=3 sync=false
