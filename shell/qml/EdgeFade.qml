import QtQuick
import QtQuick.Effects

// Smooth multi-edge alpha mask for scrolling views so cards & artwork dissolve
// softly at top, bottom, left, and/or right edges instead of hard-clipping.
Item {
    id: root
    property Item target
    property point offset: Qt.point(0, 0)
    property real fadeHeight: 110       // bottom fade (px)
    property real topFadeHeight: 0      // top fade (px)
    property real topInset: 0           // solid transparent band at top (px, instant)
    property real bottomInset: 0        // solid transparent band at bottom (px, instant)
    property real leftFadeWidth: 0      // left fade (px)
    property real rightFadeWidth: 0     // right fade (px)
    x: target ? target.x + offset.x : 0
    y: target ? target.y + offset.y : 0
    width: target ? target.width : 0
    height: target ? target.height : 0
    visible: false
    layer.enabled: true

    Behavior on fadeHeight { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
    Behavior on topFadeHeight { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
    Behavior on leftFadeWidth { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
    Behavior on rightFadeWidth { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }

    readonly property real h: Math.max(1, height)
    readonly property real w: Math.max(1, width)
    readonly property real tiFrac: Math.min(0.45, Math.max(0, topInset) / h)
    readonly property real tFade: Math.min(0.45 - tiFrac, Math.max(0, topFadeHeight) / h)
    readonly property real tEnd: tiFrac + tFade
    readonly property real biFrac: Math.min(0.45, Math.max(0, bottomInset) / h)
    readonly property real bFade: Math.min(0.45 - biFrac, Math.max(0, fadeHeight) / h)
    readonly property real bStart: Math.max(tEnd, 1.0 - biFrac - bFade)
    readonly property real bEnd: Math.max(bStart, 1.0 - biFrac)
    readonly property real lFrac: Math.min(0.45, Math.max(0, leftFadeWidth) / w)
    readonly property real rFrac: Math.min(0.45, Math.max(0, rightFadeWidth) / w)
    readonly property bool hasV: tiFrac > 0.001 || tFade > 0.001 || bFade > 0.001 || biFrac > 0.001
    readonly property bool hasH: lFrac > 0.001 || rFrac > 0.001

    Rectangle {
        id: vMask
        anchors.fill: parent
        visible: !root.hasH
        layer.enabled: root.hasH && root.hasV
        gradient: Gradient {
            GradientStop { position: 0.0; color: root.tiFrac > 0.001 || root.tFade > 0.001 ? "transparent" : "white" }
            GradientStop { position: root.tiFrac; color: root.tFade > 0.001 || root.tiFrac > 0.001 ? "transparent" : "white" }
            GradientStop { position: Math.min(root.tEnd, root.tiFrac + (root.tFade > 0.001 ? root.tFade * 0.28 : (root.tiFrac > 0.001 ? 0.001 : 0))); color: root.tFade > 0.001 ? Qt.rgba(1, 1, 1, 0.22) : "white" }
            GradientStop { position: Math.min(root.tEnd, root.tiFrac + (root.tFade > 0.001 ? root.tFade * 0.62 : (root.tiFrac > 0.001 ? 0.001 : 0))); color: root.tFade > 0.001 ? Qt.rgba(1, 1, 1, 0.68) : "white" }
            GradientStop { position: Math.min(1.0, root.tFade > 0.001 ? root.tEnd : (root.tiFrac > 0.001 ? Math.min(root.bStart, root.tiFrac + 0.001) : root.tEnd)); color: "white" }
            GradientStop { position: root.bStart; color: "white" }
            GradientStop { position: Math.min(root.bEnd, root.bStart + root.bFade * 0.38); color: root.bFade > 0.001 ? Qt.rgba(1, 1, 1, 0.68) : "white" }
            GradientStop { position: Math.min(root.bEnd, root.bStart + root.bFade * 0.72); color: root.bFade > 0.001 ? Qt.rgba(1, 1, 1, 0.22) : "white" }
            GradientStop { position: root.bEnd; color: root.bFade > 0.001 || root.biFrac > 0.001 ? "transparent" : "white" }
            GradientStop { position: 1.0; color: root.bFade > 0.001 || root.biFrac > 0.001 ? "transparent" : "white" }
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
