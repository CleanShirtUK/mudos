import QtQuick
import Mudos

// A floating capsule of glass with the spaces in it; the selection is a lens
// of thicker glass that slides to the next one.
Item {
    id: bar
    property var tabs: []
    property int current: 0
    width: row.width + 40
    height: 92
    // Set smaller as a whole when longer words (a translation) would not fit.
    property real room: 0
    transformOrigin: Item.TopLeft
    scale: room > 0 ? Math.min(1, room / width) : 1

    // At boot it fades in as the boot screen clears: its place in that, for
    // whoever sets its opacity (LiquidHome).
    Choreo { id: bootIn; target: bar; kinds: ["boot"] }
    readonly property real entrance: bootIn.fade
    opacity: entrance
    LiquidGlass {
        width: bar.width
        height: parent.height
        frost: 7
        tint: Qt.rgba(1, 1, 1, 0.07)
    }
    // The labels as the Repeater makes them: its itemAt() is still empty
    // while they arrive, and tells no binding when they have.
    property var made: []
    readonly property Item target: made[current] || null
    property real leftEdge: target ? target.x + row.x - 26 : 0
    property real rightEdge: target ? target.x + row.x + target.width + 26 : 0
    // Only a move between spaces slides; at start the lens is simply there.
    property bool settled: false
    onCurrentChanged: settled = true
    Behavior on leftEdge { enabled: bar.settled; NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
    Behavior on rightEdge { enabled: bar.settled; NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
    LiquidGlass {
        id: lens
        x: bar.leftEdge
        y: 8
        width: Math.max(40, bar.rightEdge - bar.leftEdge)
        height: parent.height - 16
        refraction: 28
        aberration: 0.3
        frost: 2
        shine: 1.1
        tint: Theme.fade(Theme.accent, 0.28)
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 48
        ButtonHint {   // the bumpers change tab
            button: "lb"
            anchors.verticalCenter: parent.verticalCenter
        }
        Repeater {
            id: labels
            model: bar.tabs
            onItemAdded: (index, item) => { const m = bar.made.slice(); m[index] = item; bar.made = m }
            onItemRemoved: (index, item) => { const m = bar.made.slice(); m[index] = null; bar.made = m }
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
        ButtonHint {
            button: "rb"
            anchors.verticalCenter: parent.verticalCenter
        }
    }
}
