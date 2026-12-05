import QtQuick
import Mudos

// A progress bar: value 0..1, or any negative value for "working, unknown amount".
Item {
    id: strip
    property real value: 0
    property color color: Theme.accent
    readonly property bool indeterminate: value < 0
    clip: true

    Rectangle {
        visible: !strip.indeterminate
        height: parent.height
        width: parent.width * Math.max(0, Math.min(1, strip.value))
        radius: height / 2
        color: strip.color
        Behavior on width { NumberAnimation { duration: 250 } }
    }
    Rectangle {
        id: runner
        visible: strip.indeterminate
        height: parent.height
        width: parent.width * 0.3
        radius: height / 2
        color: strip.color
        SequentialAnimation on x {
            running: strip.indeterminate && strip.visible
            loops: Animation.Infinite
            NumberAnimation { from: -runner.width; to: strip.width; duration: 1100; easing.type: Easing.InOutQuad }
        }
    }
}
