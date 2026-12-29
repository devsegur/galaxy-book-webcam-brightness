# Galaxy Book webcam brightness for Linux

A brightness slider in the KDE tray for the laptop's built-in camera, plus an
automatic mode that looks at your face and keeps it well lit.

It changes the **camera sensor itself**, not the finished picture. So a blown-out
face can be recovered, and darker settings also have less grain.

![KDE Plasma 6](https://img.shields.io/badge/KDE-Plasma%206-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

## Is it for you?

It is for laptops with the **OmniVision OV02C10** sensor behind Intel IPU6, such as
the Samsung Galaxy Book3 and Book4 families, when the camera looks too dark or too
bright and apps offer no control for it.

Check your sensor:

```bash
cat /sys/class/video4linux/v4l-subdev*/name | grep ov02c10
```

> **Tested on one machine only:** Galaxy Book4 (940XGK), Core Ultra 5 125H, Fedora 44,
> Plasma 6.8 on Wayland, Microsoft Edge. Reports from other models are welcome.

## Requirements

- [camera-relay](https://github.com/Andycodeman/samsung-galaxy-book-linux-fixes)
  installed as a user service. It makes the camera work in ordinary apps, and this
  project plugs into it.
- `gcc`, `python3` (with `venv`), `curl`, and read/write access to `/dev/v4l-subdev*`.
- Optional, for reactions: GStreamer and cairo development files. On Fedora,
  `sudo dnf install gstreamer1-plugins-base-devel cairo-devel`. Without them the rest
  still installs.
- KDE Plasma 6 for the tray slider. On other desktops, use the terminal command.

## Install

```bash
git clone https://github.com/devsegur/galaxy-book-webcam-brightness
cd galaxy-book-webcam-brightness
./install.sh
```

The installer needs no root. It downloads OpenVINO (about 260 MB) and a 2 MB face-detection model
from Intel. Then, when you are **not in a call**, turn it on:

```bash
systemctl --user restart camera-relay
systemctl --user restart plasma-plasmashell
```

The camera icon appears in the tray. If not, look under the `^` arrow.

To remove everything: `./uninstall.sh`

### camera-relay v0.3.59 or newer: a second camera

You have it if `/usr/local/bin/camera-relay-gst` exists. Its launcher accepts no video steps
or libraries from other projects, for good security reasons, so nothing of this project
runs inside it. Instead, a second virtual camera reads the relay's camera and adds
automatic brightness and reactions. Creating it needs root, once. The installer prints
these commands too:

```bash
sudo install -m 644 systemd/webcam-effects-device.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now webcam-effects-device.service
systemctl --user restart camera-relay webcam-fx
```

Then choose the camera **Webcam Effects** in your apps. What is different there:

- The slider starts at 1x. Going darker needs a library inside the relay.
- The colour table in `tuning/` is not used. The relay's project has its own.
- Only one app at a time can read the relay's camera. If an app uses it directly, Webcam
  Effects stays black.

Updating camera-relay from an older version? Run `./uninstall.sh` first, update it, then
run `./install.sh` again.

## Use

**Tray:** click the icon and drag the slider, or scroll over the icon. Turn on
*Automatic, by face* to let it work alone. While it is on, the slider sets how bright you
like your face, and automatic stays on. Only the switch turns it off.

**Terminal:**

```bash
webcam-gain.py            # show the current value
webcam-gain.py 512        # 0.5x (1024 is 1x, range 128 to 8192)
webcam-gain.py auto on    # or: auto off
webcam-gain.py auto 0.5   # automatic, brighter than normal (-1 to 1, 0 is normal)
webcam-gain.py restore    # apply the saved value again
```

The sensor forgets its value on reboot. The tray widget restores it at login; without
the widget, run `webcam-gain.py restore` at login yourself.

## Reactions with hand gestures

Off by default. Turn on *Hand gesture reactions* in the tray, or run
`webcam-gain.py reactions on`. Hold the gesture for about one second:

| Gesture | Effect |
|---|---|
| One thumb up | A thumbs-up bubble above your hand |
| Two thumbs up | Fireworks |
| Two victory hands | Confetti |

The effect is drawn into the camera picture, so everyone in the call sees it. A gesture
fires once; lower your hand before the next one. Cost while the switch is on and the camera
is in use: about 18% of one CPU core, 34% while two hands are visible. When off, the
picture passes through unchanged.

## How it works

| Part | What it does |
|---|---|
| Above 1x | Raises the sensor's digital gain, which libcamera leaves at 1x. |
| Below 1x | libcamera's auto-exposure keeps rewriting the analogue gain, so changing it from outside does not last. `gaincap.so` is loaded into camera-relay with `LD_PRELOAD` and caps the gain that auto-exposure can ask for. |
| Automatic | camera-relay writes two 300×300 frames per second to RAM. `auto.py` finds the largest face and moves the gain in small steps. It protects the bright side of the face first, then brightens the rest as far as that allows. |
| Reactions | `webcamfx`, a small GStreamer element, draws the effects and writes five 480×270 pictures per second to RAM while the switch is on. `reactions.py` finds the gestures in them. |
| Colours | A colour table without pink blown-out areas (`tuning/simple/ov02c10.yaml`) and 20% more saturation. Tuned in daylight on one laptop; edit the matrix if your colours look off. |

Measured on the machine above:

| Level | Average picture brightness (0–255) |
|---|---|
| 1x | 113 |
| 0.5x | 85 |
| 0.25x | 66 |

**Cost:** face detection takes about 2% of one CPU core in a benchmark at two frames
per second, and the service uses about 80 MB of memory. It runs only while an app uses
the camera.

## Privacy

- Frames stay in RAM, in a folder only your user can open. While automatic mode is on,
  each frame is deleted right after it is read. While it is off, one last 300×300 frame
  stays there until you log out.
- The face-detection service has no network access (`PrivateNetwork=yes`).
- The installer removes OpenVINO's usage-tracking package.
- It detects that there is a face. It does not recognise who it is.

## Limits

- **The colour table is for libcamera 0.7 and camera-relay before v0.3.59.** libcamera 0.8.0 fixed how blown-out areas are
  handled ([patches](https://patchwork.libcamera.org/cover/26996/)), so this table is not
  needed for that there and colours may look off. Not tested on 0.8. To use your system's
  own colours, delete the `LIBCAMERA_IPA_CONFIG_PATH` line in
  `~/.config/systemd/user/camera-relay.service.d/webcam-gain.conf`, then run
  `systemctl --user daemon-reload` and `systemctl --user restart camera-relay`.
  See your version with `ls /usr/local/lib64/libcamera.so.*`, or where yours is installed.
- Works only in apps that use the camera-relay device. Apps that open the camera
  through PipeWire get no darker than 1x.
- In a bright room, auto-exposure already uses little gain, so the first steps below 1x
  may do nothing.
- It cannot fix uneven light. If one side of your face is blown out and the other is
  dark, soften that light.
- **The NPU does not work yet on Fedora 44.** The code tries it first and then uses the
  CPU. `intel-npu-driver` comes without the model compiler, and Fedora's
  `intel-npu-compiler` (2025.1) does not load with current OpenVINO. The CPU cost is so
  low that you lose little. If it works on your system, please open an issue.

## If something breaks

```bash
journalctl --user -u webcam-auto.service -n 20      # automatic mode
journalctl --user -u webcam-fx.service -n 20        # second camera
tail "$XDG_RUNTIME_DIR/camera-relay.log"            # camera
```

No picture at all? Remove the hook and restart the camera:

```bash
rm ~/.config/systemd/user/camera-relay.service.d/webcam-gain.conf
systemctl --user daemon-reload
systemctl --user restart camera-relay
```

## Em português

Controle de brilho da câmera do notebook na bandeja do KDE, com modo automático que
ajusta pelo seu rosto. Feito para o sensor OV02C10 (Galaxy Book3 e Book4). Instale o
[camera-relay](https://github.com/Andycodeman/samsung-galaxy-book-linux-fixes), rode
`./install.sh` e, fora de uma chamada, reinicie a câmera e o painel com os comandos
acima. A tela aparece em português se o sistema estiver em português.

## License

MIT, except `tuning/`, which is CC0 like the file it is based on. The face-detection model,
[face-detection-retail-0005](https://github.com/openvinotoolkit/open_model_zoo/tree/master/models/intel/face-detection-retail-0005),
is by Intel (Apache 2.0). The gesture model is
[MediaPipe's gesture recognizer](https://ai.google.dev/edge/mediapipe/solutions/vision/gesture_recognizer)
by Google (Apache 2.0). Both are downloaded during install, not included here.
