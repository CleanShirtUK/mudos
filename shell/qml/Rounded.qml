import QtQuick
import QtQuick.Effects
import Mudos

// Clips its children to the theme's corner: rounded at `radius`, or cut at
// 45° for chamfer themes. (Item.clip only ever cuts a plain rectangle.)
Item {
    id: root
    property real radius: Theme.radius
    readonly property bool chamfer: Theme.shape.corner === "chamfer"
    default property alias content: inner.data
    // Greyed out (e.g. a game that cannot be installed yet): -1 is greyscale.
    property real saturation: 0
    property real brightness: 0

    Item {
        id: inner
        anchors.fill: parent
        layer.enabled: true
        visible: false
    }
    Rectangle {
        id: roundMask
        anchors.fill: parent
        visible: false
        layer.enabled: !root.chamfer
        radius: root.radius
        antialiasing: true
    }
    ChamferRect {
        id: cutMask
        anchors.fill: parent
        visible: false
        layer.enabled: root.chamfer
        cut: Math.min(height / 3, 14)
        fill: "white"
    }
    MultiEffect {
        anchors.fill: parent
        source: inner
        maskEnabled: true
        maskSource: root.chamfer ? cutMask : roundMask
        saturation: root.saturation
        brightness: root.brightness
        // Soft edge over one pixel, so the curve is antialiased.
        maskThresholdMin: 0.5
        maskSpreadAtMin: 1.0
    }
}
