import QtQuick
import Mudos

// The colour of the month (the flavour), deep at the foot and light at the
// head, with slow ribbons of light drifting through. Still while a game is in
// front, so it costs nothing then.
Rectangle {
    id: root
    gradient: Gradient {
        GradientStop { position: 0.0; color: Qt.darker(Theme.accent, 1.35) }
        GradientStop { position: 0.55; color: Qt.darker(Theme.accent, 1.9) }
        GradientStop { position: 1.0; color: Qt.darker(Theme.accent, 3.4) }
    }
    Rectangle {   // a broad light from the top left
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.10) }
            GradientStop { position: 0.6; color: Qt.rgba(1, 1, 1, 0.0) }
        }
    }
    ShaderEffect {
        anchors.fill: parent
        property real time: 0
        property real h: height
        fragmentShader: "qrc:/shaders/xmbwave.frag.qsb"
        NumberAnimation on time {
            running: !Gamescope.gameInFront
            paused: running && !Ui.ambient
            from: 0; to: 6283.185; duration: 6283185 / 6; loops: Animation.Infinite
        }
    }
}
