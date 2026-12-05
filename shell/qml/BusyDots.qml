import QtQuick
import Mudos

Row {
    id: dots
    spacing: 14
    Repeater {
        model: 3
        Rectangle {
            required property int index
            width: 16; height: 16; radius: 8
            color: Theme.accent
            SequentialAnimation on opacity {
                running: dots.visible   // hidden animations still cost CPU
                loops: Animation.Infinite
                PauseAnimation { duration: index * 160 }
                NumberAnimation { from: 0.25; to: 1; duration: 360 }
                NumberAnimation { from: 1; to: 0.25; duration: 360 }
                PauseAnimation { duration: (2 - index) * 160 }
            }
        }
    }
}
