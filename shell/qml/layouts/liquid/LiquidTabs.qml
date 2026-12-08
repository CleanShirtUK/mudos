import QtQuick
import Mudos

// A floating capsule of glass with the spaces in it; the selection is a lens
// of thicker glass that flows to the next one, its leading edge first, so it
// stretches as it goes and settles with a wobble.
Item {
    id: bar
    property var tabs: []
    property int current: 0
    width: row.width + 40
    height: 92

    LiquidGlass {
        anchors.fill: parent
        frost: 7
        tint: Qt.rgba(1, 1, 1, 0.07)
    }
    // The lens: each edge on its own spring, the one in front quicker.
    readonly property Item target: { labels.count; row.width; return labels.itemAt(current) }
    property real leftEdge: target ? target.x + row.x - 26 : 0
    property real rightEdge: target ? target.x + row.x + target.width + 26 : 0
    readonly property bool movingRight: (target ? target.x : 0) > lens.x
    Behavior on leftEdge { SpringAnimation { spring: bar.movingRight ? 2.2 : 4.5; damping: 0.22; epsilon: 0.2 } }
    Behavior on rightEdge { SpringAnimation { spring: bar.movingRight ? 4.5 : 2.2; damping: 0.22; epsilon: 0.2 } }
    LiquidGlass {
        id: lens
        x: bar.leftEdge
        y: 8
        width: Math.max(40, bar.rightEdge - bar.leftEdge)
        height: parent.height - 16
        refraction: 90
        aberration: 1.2
        frost: 2
        shine: 1.3
        tint: Theme.fade(Theme.accent, 0.28)
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 52
        Repeater {
            id: labels
            model: bar.tabs
            Text {
                required property string modelData
                required property int index
                anchors.verticalCenter: parent.verticalCenter
                text: modelData
                color: "white"
                opacity: index === bar.current ? 1 : 0.78
                font.family: Theme.displayFont
                font.pixelSize: Theme.textLarge
                font.weight: index === bar.current ? Font.Bold : Font.DemiBold
                style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.25)
            }
        }
    }
}
