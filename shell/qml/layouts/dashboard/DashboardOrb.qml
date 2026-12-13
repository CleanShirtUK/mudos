import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import Mudos

// The glowing core: a sphere of cold light in a silver collar. `art` shows
// inside it (the game the menu is about), seen through the glass.
Item {
    id: orb
    property var game: null
    property real glow: 1
    width: 420; height: 420

    Shape {   // halo
        anchors.centerIn: parent
        width: parent.width * 1.9; height: width
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: orb.width * 0.95; centerY: orb.width * 0.95; centerRadius: orb.width * 0.95
                focalX: centerX; focalY: centerY
                GradientStop { position: 0.0; color: Theme.fade(Theme.accent, 0.55 * orb.glow) }
                GradientStop { position: 0.45; color: Theme.fade(Theme.accent, 0.18 * orb.glow) }
                GradientStop { position: 1.0; color: "transparent" }
            }
            PathAngleArc { centerX: orb.width * 0.95; centerY: orb.width * 0.95; radiusX: orb.width * 0.95; radiusY: radiusX; sweepAngle: 360 }
        }
    }
    Shape {   // silver collar
        anchors.fill: parent
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 0; y1: 0; x2: orb.width; y2: orb.height
                GradientStop { position: 0.0; color: "#f2f5f8" }
                GradientStop { position: 0.35; color: "#8a95a3" }
                GradientStop { position: 0.6; color: "#dfe5eb" }
                GradientStop { position: 1.0; color: "#4c5663" }
            }
            PathAngleArc { centerX: orb.width / 2; centerY: orb.height / 2; radiusX: orb.width / 2; radiusY: radiusX; sweepAngle: 360 }
        }
    }
    Item {   // the core
        id: core
        anchors.centerIn: parent
        width: parent.width * 0.86; height: width
        layer.enabled: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: coreMask; maskThresholdMin: 0.5; maskSpreadAtMin: 0.2 }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.lighter(Theme.accent, 1.5) }
                GradientStop { position: 0.55; color: Qt.darker(Theme.accent, 1.6) }
                GradientStop { position: 1.0; color: Qt.darker(Theme.accent, 3.2) }
            }
        }
        GameArt {
            anchors.fill: parent
            visible: !!orb.game
            kind: "hero"
            art: orb.game ? orb.game.art : ({})
            title: ""
            provider: orb.game ? orb.game.provider : ""
            opacity: 0.85
        }
        Rectangle {   // tinted glass over the picture
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Theme.fade(Qt.lighter(Theme.accent, 1.3), 0.15) }
                GradientStop { position: 0.7; color: Theme.fade(Theme.accent, 0.35) }
                GradientStop { position: 1.0; color: Theme.fade(Qt.darker(Theme.accent, 3), 0.85) }
            }
        }
    }
    Item {
        id: coreMask
        anchors.fill: core
        visible: false
        layer.enabled: true
        Rectangle { anchors.fill: parent; radius: width / 2; color: "black" }
    }
    Rectangle {   // the shine on the glass
        x: parent.width * 0.2; y: parent.height * 0.13
        width: parent.width * 0.42; height: parent.height * 0.22
        radius: height / 2
        rotation: -28
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.6) }
            GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
        }
    }
    SequentialAnimation on glow {
        running: !Gamescope.gameInFront
        paused: running && !Ui.ambient
        loops: Animation.Infinite
        NumberAnimation { to: 0.7; duration: 2200; easing.type: Easing.InOutSine }
        NumberAnimation { to: 1.0; duration: 2200; easing.type: Easing.InOutSine }
    }
}
