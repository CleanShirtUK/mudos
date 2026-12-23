import QtQuick
import Mudos

// Busy. Liquid (Full motion): three drops that drift together, merge and
// split again (busydrops). Otherwise three dots that pulse in turn.
Item {
    id: dots
    // Pause with the rest of the ambient motion (Ui.ambient) when nobody is
    // there, e.g. the controller-pairing screen left up overnight. Off for
    // dots that mean "still loading".
    property bool pauseWhenIdle: false
    readonly property bool liquid: Theme.surfaceStyle.material === "liquid" && Motion.full
    readonly property bool running: visible && !(pauseWhenIdle && !Ui.ambient)
    implicitWidth: 76
    implicitHeight: 16

    ShaderEffect {
        visible: dots.liquid
        anchors { fill: parent; margins: -10 }
        property size size: Qt.size(width, height)
        property real t: 0
        property color tint: Theme.accent
        fragmentShader: "qrc:/shaders/busydrops.frag.qsb"
        NumberAnimation on t { running: dots.liquid && dots.running; from: 0; to: 1000; duration: 1000000; loops: Animation.Infinite }
    }
    Row {
        visible: !dots.liquid
        spacing: 14
        Repeater {
            model: 3
            Rectangle {
                required property int index
                width: 16; height: 16; radius: 8
                color: Theme.accent
                SequentialAnimation on opacity {
                    running: !dots.liquid && dots.visible   // hidden animations still cost CPU
                    paused: running && dots.pauseWhenIdle && !Ui.ambient
                    loops: Animation.Infinite
                    PauseAnimation { duration: index * 160 }
                    NumberAnimation { from: 0.25; to: 1; duration: 360 }
                    NumberAnimation { from: 1; to: 0.25; duration: 360 }
                    PauseAnimation { duration: (2 - index) * 160 }
                }
            }
        }
    }
}
