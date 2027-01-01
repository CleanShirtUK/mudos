import QtQuick
import Mudos

// Near black, with a band of silk drifting across the middle in the flavour's
// colour (a month's also lights the page from its foot). Still
// while a game is in front, so it costs nothing then.
Rectangle {
    id: root
    readonly property bool plain: Theme.accent.hslSaturation < 0.2
    color: "#0f0f0f"
    Rectangle {
        anchors.fill: parent
        visible: !root.plain
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.fade(Theme.accent, 0.10) }
            GradientStop { position: 0.55; color: Theme.fade(Theme.accent, 0.24) }
            GradientStop { position: 1.0; color: Theme.fade(Theme.accent, 0.42) }
        }
    }
    ShaderEffect {
        anchors.fill: parent
        property real time: waveClock.value
        property real h: height
        property color tint: root.plain ? "#e2e0ff" : Qt.tint("#ffffff", Theme.fade(Theme.accent, 0.35))
        fragmentShader: "qrc:/shaders/xmbwave.frag.qsb"
        AmbientClock { id: waveClock; rate: 0.2; period: 62831.85 }
    }
}
