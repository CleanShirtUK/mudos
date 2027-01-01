import QtQuick
import Mudos

// Over the whole screen, from a page that may be drawn in a pane of it
// (Ui.whole): an on-screen keyboard with what is being typed.
Item {
    id: over
    property bool dims: false        // what is behind it, all but the bar
    property Item from: null         // gone while the page it is for is out of sight
    visible: !from || from.visible
    anchors { leftMargin: Ui.overLeft(parent); rightMargin: Ui.overRight(parent) }
    anchors.fill: parent
    z: 90
    Component.onCompleted: { const to = Ui.whole(parent); if (to !== parent) { from = parent; parent = to } }
    Rectangle {
        visible: over.dims
        y: Theme.panes ? Theme.barHeight : 0
        width: parent.width
        height: parent.height - y
        color: Theme.panes ? Theme.scrim : Theme.fade(Theme.scrim, 0.85)
    }
}
