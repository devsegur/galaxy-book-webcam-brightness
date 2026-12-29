#!/usr/bin/env bash
# Removes everything install.sh added. camera-relay itself stays.
set -euo pipefail

LIB="$HOME/.local/lib/webcam-gain"
UNITS="$HOME/.config/systemd/user"
WIDGET=br.segur.webcambrilho

systemctl --user disable --now webcam-auto.path 2>/dev/null || true
systemctl --user stop webcam-auto.service 2>/dev/null || true
systemctl --user disable --now webcam-reactions.path 2>/dev/null || true
systemctl --user stop webcam-reactions.service 2>/dev/null || true
python3 "$HOME/.local/bin/webcam-gain.py" 1024 >/dev/null 2>&1 || true # back to normal

systemctl --user disable --now webcam-fx.service 2>/dev/null || true
rm -f "$UNITS/webcam-fx.service" "$UNITS/webcam-auto.path" "$UNITS/webcam-auto.service" \
    "$UNITS/camera-relay.service.d/webcam-gain.conf" \
    "$HOME/.local/bin/webcam-gain.py" "$HOME/.config/webcam-gain" "$HOME/.config/webcam-gain-taste" "$HOME/.config/webcam-gain-reactions" \
    "$UNITS/webcam-reactions.path" "$UNITS/webcam-reactions.service" \
    "$UNITS/camera-relay.service.d/webcam-reactions.conf" \
    "${XDG_DATA_HOME:-$HOME/.local/share}/gstreamer-1.0/plugins/libgstwebcamfx.so"
rm -rf "$LIB" "$HOME/.cache/webcam-gain"
systemctl --user daemon-reload
if command -v kpackagetool6 >/dev/null; then
    kpackagetool6 -t Plasma/Applet -r "$WIDGET" >/dev/null 2>&1 || true
fi
if [ -e /etc/systemd/system/webcam-effects-device.service ]; then
    echo "The second camera needs root to remove:"
    echo "  sudo systemctl disable --now webcam-effects-device.service"
    echo "  sudo rm /etc/systemd/system/webcam-effects-device.service"
fi
echo "Removed. When you are not in a call: systemctl --user restart camera-relay"
