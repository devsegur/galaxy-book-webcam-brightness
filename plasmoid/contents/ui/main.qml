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
    property int pending: -1 // newest value not sent yet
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

    function setGain(value) {
        auto = false;
        gain = Math.max(minGain, Math.min(maxGain, Math.round(value)));
        pending = gain;
        flush();
    }

    // One command at a time: while dragging, only the newest value is sent.
    function flush() {
        if (pending >= 0 && sensor.connectedSources.length === 0) {
            const value = pending;
            pending = -1;
            run(value);
        }
    }

    Plasmoid.icon: "camera-web-symbolic"
    Plasmoid.status: PlasmaCore.Types.ActiveStatus
    toolTipMainText: root.tr("Camera brightness", "Brilho da câmera")
    toolTipSubText: error || label(gain) + (auto ? tr(" · automatic", " · automático") : tr(" (scroll to adjust)", " (role para ajustar)"))

    P5Support.DataSource {
        id: sensor
        engine: "executable"
        onNewData: (source, data) => {
            disconnectSource(source);
            if (data["exit code"] === 0) {
                root.error = "";
                if (root.pending < 0) {
                    const [value, mode] = data.stdout.trim().split(" ");
                    root.gain = parseInt(value);
                    root.auto = mode === "auto";
                }
            } else {
                root.error = root.tr("Camera not found", "Câmera não encontrada");
            }
            Qt.callLater(root.flush);
        }
    }

    Component.onCompleted: run("restore")
    onExpandedChanged: expanded => {
        if (expanded && pending < 0) {
            run("");
        }
    }

    // Follow the automatic changes while the panel is open.
    Timer {
        interval: 1000
        repeat: true
        running: root.expanded && root.auto
        onTriggered: if (root.pending < 0 && sensor.connectedSources.length === 0) root.run("")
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
                root.setGain(root.gain * Math.pow(2, notches * root.stop));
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
        Layout.minimumHeight: Kirigami.Units.gridUnit * 8
        Layout.preferredHeight: Kirigami.Units.gridUnit * 8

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
                    text: root.label(root.gain)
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
                    from: -3 // powers of 2: 1/8x to 8x, with 1x in the middle
                    to: 3
                    stepSize: root.stop
                    value: Math.log2(root.gain / root.unit)
                    onMoved: root.setGain(root.unit * Math.pow(2, value))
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
                        root.run(checked ? "auto on" : "auto off");
                        checked = Qt.binding(() => root.auto);
                    }
                }
                PlasmaComponents.Button {
                    text: "Normal"
                    icon.name: "edit-undo-symbolic"
                    enabled: !root.error && root.gain !== root.unit
                    onClicked: root.setGain(root.unit)
                }
            }

            Item { Layout.fillHeight: true }
        }
    }
}
