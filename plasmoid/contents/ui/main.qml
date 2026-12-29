import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents
import org.kde.plasma.extras as PlasmaExtras
import org.kde.plasma.plasma5support as P5Support
import org.kde.plasma.plasmoid

PlasmoidItem {
    id: root

    readonly property int unit: 1024 // sensor value for 1x
    readonly property int minGain: unit / 8
    readonly property int maxGain: unit * 8
    readonly property real stop: 0.25 // slider step, in powers of 2

    property int gain: unit
    property bool auto: false
    property int lowest: 128 // 1024 when camera-relay does not allow less than 1x
    property real taste: 0 // auto: brighter (+) or darker (-) than normal, powers of 2
    property string reactions: "none" // none (not installed), on, off
    property string pending: "" // newest command not sent yet
    property string error: ""

    function tr(en, pt) {
        return Qt.locale().name.startsWith("pt") ? pt : en;
    }

    function label(value) {
        return (value / unit).toLocaleString(Qt.locale(), "f", 2) + "×";
    }

    function run(arg) {
        sensor.connectSource("python3 -I \"$HOME/.local/bin/webcam-gain.py\" " + arg);
    }

    // The slider goes from -1 to 1. By hand it is the gain, 1/8x to 8x. With auto on
    // it is how bright the user likes the face, and auto stays on.
    readonly property real level: auto ? taste : Math.log2(gain / unit) / 3
    readonly property real levelStep: auto ? 0.25 : stop / 3
    readonly property string levelText: !auto ? label(gain)
        : tr("auto", "automático") + (taste === 0 ? "" : (taste > 0 ? " +" : " −") + Math.abs(taste).toLocaleString(Qt.locale(), "f", 2))

    function setLevel(value) {
        value = Math.max(-1, Math.min(1, value));
        if (auto) {
            taste = Math.round(value * 4) / 4;
            send("auto " + taste);
        } else {
            gain = Math.max(minGain, Math.min(maxGain, Math.round(unit * Math.pow(2, value * 3))));
            send(String(gain));
        }
    }

    function send(command) {
        pending = command;
        flush();
    }

    // One command at a time: while dragging, only the newest value is sent.
    function flush() {
        if (pending !== "" && sensor.connectedSources.length === 0) {
            const command = pending;
            pending = "";
            run(command);
        }
    }

    Plasmoid.icon: "camera-web-symbolic"
    Plasmoid.status: PlasmaCore.Types.ActiveStatus
    toolTipMainText: root.tr("Camera brightness", "Brilho da câmera")
    toolTipSubText: error || levelText + tr(" (scroll to adjust)", " (role para ajustar)")

    P5Support.DataSource {
        id: sensor
        engine: "executable"
        onNewData: (source, data) => {
            disconnectSource(source);
            if (data["exit code"] === 0) {
                root.error = "";
                if (root.pending === "") {
                    const [value, mode, taste, reactions, lowest] = data.stdout.trim().split(" ");
                    root.gain = parseInt(value);
                    root.auto = mode === "auto";
                    root.taste = parseFloat(taste);
                    root.reactions = reactions;
                    root.lowest = parseInt(lowest) || 128;
                }
            } else {
                root.error = root.tr("Camera not found", "Câmera não encontrada");
            }
            Qt.callLater(root.flush);
        }
    }

    Component.onCompleted: run("restore")
    onExpandedChanged: expanded => {
        if (expanded && pending === "") {
            run("");
        }
    }

    // Follow the automatic changes while the panel is open.
    Timer {
        interval: 1000
        repeat: true
        running: root.expanded && root.auto
        onTriggered: if (root.pending === "" && sensor.connectedSources.length === 0) root.run("")
    }

    compactRepresentation: MouseArea {
        property int wheelDelta: 0
        hoverEnabled: true
        onClicked: root.expanded = !root.expanded
        onWheel: wheel => {
            wheelDelta += wheel.angleDelta.y;
            const notches = Math.trunc(wheelDelta / 120);
            if (notches !== 0) {
                wheelDelta -= notches * 120;
                root.setLevel(root.level + notches * root.levelStep);
            }
        }
        Kirigami.Icon {
            anchors.fill: parent
            source: Plasmoid.icon
            active: parent.containsMouse
        }
    }

    fullRepresentation: PlasmaExtras.Representation {
        Layout.minimumWidth: Kirigami.Units.gridUnit * 18
        Layout.minimumHeight: Kirigami.Units.gridUnit * (root.reactions === "none" ? 8 : 11)
        Layout.preferredHeight: Layout.minimumHeight

        contentItem: ColumnLayout {
            spacing: Kirigami.Units.smallSpacing

            RowLayout {
                Layout.margins: Kirigami.Units.largeSpacing
                Layout.bottomMargin: 0
                PlasmaComponents.Label {
                    Layout.fillWidth: true
                    text: root.error || root.tr("Camera brightness", "Brilho da câmera")
                }
                PlasmaComponents.Label {
                    visible: !root.error
                    text: root.levelText
                    font.weight: Font.DemiBold
                }
            }

            RowLayout {
                Layout.leftMargin: Kirigami.Units.largeSpacing
                Layout.rightMargin: Kirigami.Units.largeSpacing
                enabled: !root.error
                Kirigami.Icon {
                    source: "brightness-low-symbolic"
                    implicitWidth: Kirigami.Units.iconSizes.small
                    implicitHeight: implicitWidth
                }
                PlasmaComponents.Slider {
                    id: slider
                    Layout.fillWidth: true
                    from: root.auto || root.lowest < root.unit ? -1 : 0
                    to: 1
                    stepSize: root.levelStep
                    value: root.level
                    onMoved: root.setLevel(value)
                    Accessible.name: root.tr("Camera brightness", "Brilho da câmera")
                }
                Kirigami.Icon {
                    source: "brightness-high-symbolic"
                    implicitWidth: Kirigami.Units.iconSizes.small
                    implicitHeight: implicitWidth
                }
            }

            RowLayout {
                Layout.margins: Kirigami.Units.largeSpacing
                Layout.topMargin: 0
                PlasmaComponents.Switch {
                    Layout.fillWidth: true
                    text: root.tr("Automatic, by face", "Automático pelo rosto")
                    enabled: !root.error
                    checked: root.auto
                    onToggled: {
                        root.auto = checked;
                        root.send(checked ? "auto on" : "auto off");
                        checked = Qt.binding(() => root.auto);
                    }
                }
                PlasmaComponents.Button {
                    text: "Normal"
                    icon.name: "edit-undo-symbolic"
                    enabled: !root.error && root.level !== 0
                    onClicked: root.setLevel(0)
                }
            }

            PlasmaComponents.Switch {
                Layout.leftMargin: Kirigami.Units.largeSpacing
                visible: root.reactions !== "none"
                text: root.tr("Hand gesture reactions", "Reações com gestos")
                checked: root.reactions === "on"
                onToggled: {
                    root.reactions = checked ? "on" : "off";
                    root.send("reactions " + root.reactions);
                    checked = Qt.binding(() => root.reactions === "on");
                }
            }
            PlasmaComponents.Label {
                Layout.fillWidth: true
                Layout.leftMargin: Kirigami.Units.largeSpacing
                Layout.rightMargin: Kirigami.Units.largeSpacing
                visible: root.reactions !== "none"
                text: root.tr("Hold 1 s: 👍 thumb · 👍👍 fireworks · ✌️✌️ confetti", "Segure 1 s: 👍 joinha · 👍👍 fogos · ✌️✌️ confete")
                font: Kirigami.Theme.smallFont
                opacity: 0.7
                elide: Text.ElideRight
            }

            Item { Layout.fillHeight: true }
        }
    }
}
