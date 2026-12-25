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
    // Set smaller as a whole when longer words (a translation) would not fit.
    property real room: 0
    transformOrigin: Item.TopLeft
    scale: room > 0 ? Math.min(1, room / width) : 1

    // At boot it unrolls from the drop the logo became (BootSplash): the
    // capsule widens from a circle, the spaces appear left to right, and the
    // lens drops into place last.
    property real unroll: 1
    property real labelsIn: 100
    property real lensDrop: 0
    Connections {
        target: Motion
        function onCued(kind) { if (kind === "boot" && Motion.full) bootIn.restart() }
        function onSettled() {
            if (!bootIn.running) return
            bootIn.stop(); bar.unroll = 1; bar.labelsIn = 100; bar.lensDrop = 0
        }
    }
    SequentialAnimation {
        id: bootIn
        ScriptAction { script: { bar.unroll = 0; bar.labelsIn = 0; bar.lensDrop = 1 } }
        PauseAnimation { duration: Motion.ms(480) }
        ParallelAnimation {
            SpringAnimation { target: bar; property: "unroll"; to: 1; spring: Motion.spring(3.2); damping: Motion.damping(0.55); epsilon: 0.002 }
            SequentialAnimation {
                PauseAnimation { duration: Motion.ms(90) }
                NumberAnimation { target: bar; property: "labelsIn"; to: bar.tabs.length + 1; duration: Motion.ms(420) }
            }
            SequentialAnimation {
                PauseAnimation { duration: Motion.ms(300) }
                SpringAnimation { target: bar; property: "lensDrop"; to: 0; spring: Motion.spring(3.4); damping: Motion.damping(0.24); epsilon: 0.002 }
            }
        }
        PropertyAction { target: bar; property: "labelsIn"; value: 100 }
    }
    LiquidGlass {
        x: 0
        width: Math.max(bar.height, bar.height + (bar.width - bar.height) * bar.unroll)
        height: parent.height
        frost: 7
        tint: Qt.rgba(1, 1, 1, 0.07)
    }
    // The lens: each edge on its own spring, the one in front quicker.
    // The labels as the Repeater makes them: its itemAt() is still empty
    // while they arrive, and tells no binding when they have.
    property var made: []
    readonly property Item target: made[current] || null
    property real leftEdge: target ? target.x + row.x - 26 : 0
    property real rightEdge: target ? target.x + row.x + target.width + 26 : 0
    readonly property bool movingRight: (target ? target.x : 0) > lens.x
    // Only a move between spaces flows; at start the lens is simply there.
    property bool settled: false
    onCurrentChanged: settled = true
    Behavior on leftEdge { enabled: bar.settled; SpringAnimation { spring: bar.movingRight ? 2.2 : 4.5; damping: 0.22; epsilon: 0.2 } }
    Behavior on rightEdge { enabled: bar.settled; SpringAnimation { spring: bar.movingRight ? 4.5 : 2.2; damping: 0.22; epsilon: 0.2 } }
    LiquidGlass {
        id: lens
        x: bar.leftEdge
        y: 8 - bar.lensDrop * 80
        opacity: 1 - Math.min(1, bar.lensDrop * 1.4)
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
        spacing: 48
        ButtonHint {   // the bumpers change tab
            button: "lb"
            anchors.verticalCenter: parent.verticalCenter
            opacity: Math.min(1, bar.labelsIn)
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
                opacity: (index === bar.current ? 1 : 0.78) * Math.max(0, Math.min(1, bar.labelsIn - index))
                font.family: Theme.displayFont
                font.pixelSize: Theme.textLarge
                font.weight: index === bar.current ? Font.Bold : Font.DemiBold
                style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.25)
            }
        }
        ButtonHint {
            button: "rb"
            anchors.verticalCenter: parent.verticalCenter
            opacity: Math.max(0, Math.min(1, bar.labelsIn - bar.tabs.length))
        }
    }
}
