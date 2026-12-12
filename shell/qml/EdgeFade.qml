import QtQuick
import QtQuick.Effects

// Smooth multi-edge alpha mask for scrolling views so cards & artwork dissolve
// softly at top, bottom, left, and/or right edges instead of hard-clipping.
Item {
    id: root
    property Item target
    property real fadeHeight: 110       // bottom fade (px)
    property real topFadeHeight: 0      // top fade (px)
    property real leftFadeWidth: 0      // left fade (px)
    property real rightFadeWidth: 0     // right fade (px)
    anchors.fill: target
    visible: false
    layer.enabled: true

    Behavior on fadeHeight { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
    Behavior on topFadeHeight { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
    Behavior on leftFadeWidth { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
    Behavior on rightFadeWidth { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }

    readonly property real h: Math.max(1, height)
    readonly property real w: Math.max(1, width)
    readonly property real tFrac: Math.min(0.45, Math.max(0, topFadeHeight) / h)
    readonly property real bFrac: Math.min(0.45, Math.max(0, fadeHeight) / h)
    readonly property real lFrac: Math.min(0.45, Math.max(0, leftFadeWidth) / w)
    readonly property real rFrac: Math.min(0.45, Math.max(0, rightFadeWidth) / w)
    readonly property bool hasV: tFrac > 0.001 || bFrac > 0.001
    readonly property bool hasH: lFrac > 0.001 || rFrac > 0.001

    Rectangle {
        id: vMask
        anchors.fill: parent
        visible: !root.hasH
        layer.enabled: root.hasH && root.hasV
        gradient: Gradient {
            GradientStop { position: 0.0; color: root.tFrac > 0.001 ? "transparent" : "white" }
            GradientStop { position: Math.max(0.0, root.tFrac * 0.28); color: root.tFrac > 0.001 ? Qt.rgba(1, 1, 1, 0.22) : "white" }
            GradientStop { position: Math.max(0.0, root.tFrac * 0.62); color: root.tFrac > 0.001 ? Qt.rgba(1, 1, 1, 0.68) : "white" }
            GradientStop { position: Math.max(0.0, root.tFrac); color: "white" }
            GradientStop { position: Math.min(1.0, Math.max(root.tFrac, 1.0 - root.bFrac)); color: "white" }
            GradientStop { position: Math.min(1.0, Math.max(root.tFrac, 1.0 - root.bFrac * 0.62)); color: root.bFrac > 0.001 ? Qt.rgba(1, 1, 1, 0.68) : "white" }
            GradientStop { position: Math.min(1.0, Math.max(root.tFrac, 1.0 - root.bFrac * 0.28)); color: root.bFrac > 0.001 ? Qt.rgba(1, 1, 1, 0.22) : "white" }
            GradientStop { position: 1.0; color: root.bFrac > 0.001 ? "transparent" : "white" }
        }
    }

    Rectangle {
        id: hMask
        anchors.fill: parent
        visible: root.hasH && !root.hasV
        layer.enabled: root.hasH && root.hasV
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: root.lFrac > 0.001 ? "transparent" : "white" }
            GradientStop { position: Math.max(0.0, root.lFrac * 0.28); color: root.lFrac > 0.001 ? Qt.rgba(1, 1, 1, 0.22) : "white" }
            GradientStop { position: Math.max(0.0, root.lFrac * 0.62); color: root.lFrac > 0.001 ? Qt.rgba(1, 1, 1, 0.68) : "white" }
            GradientStop { position: Math.max(0.0, root.lFrac); color: "white" }
            GradientStop { position: Math.min(1.0, Math.max(root.lFrac, 1.0 - root.rFrac)); color: "white" }
            GradientStop { position: Math.min(1.0, Math.max(root.lFrac, 1.0 - root.rFrac * 0.62)); color: root.rFrac > 0.001 ? Qt.rgba(1, 1, 1, 0.68) : "white" }
            GradientStop { position: Math.min(1.0, Math.max(root.lFrac, 1.0 - root.rFrac * 0.28)); color: root.rFrac > 0.001 ? Qt.rgba(1, 1, 1, 0.22) : "white" }
            GradientStop { position: 1.0; color: root.rFrac > 0.001 ? "transparent" : "white" }
        }
    }

    MultiEffect {
        anchors.fill: parent
        visible: root.hasH && root.hasV
        source: vMask
        maskEnabled: true
        maskSource: hMask
        maskThresholdMin: 0.5
        maskSpreadAtMin: 1.0
    }
}
