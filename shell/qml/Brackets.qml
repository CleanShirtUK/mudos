import QtQuick
import Mudos

// Four corner marks, HUD-style: used on panels (surface.brackets) and as the
// focus when focus.shape is "brackets". anchors.fill the thing to frame.
Item {
    id: root
    property real size: 18
    property real thickness: 2
    property color color: Theme.accent
    Repeater {
        model: 4
        Item {
            required property int index
            readonly property bool atRight: index % 2 === 1
            readonly property bool atBottom: index >= 2
            x: atRight ? root.width - root.size : 0
            y: atBottom ? root.height - root.size : 0
            width: root.size; height: root.size
            Rectangle { width: parent.width; height: root.thickness; color: root.color; y: parent.atBottom ? parent.height - height : 0 }
            Rectangle { width: root.thickness; height: parent.height; color: root.color; x: parent.atRight ? parent.width - width : 0 }
        }
    }
}
