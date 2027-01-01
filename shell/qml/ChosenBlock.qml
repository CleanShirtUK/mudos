import QtQuick
import Mudos

// The one look of a chosen row, button or tile: a block of the accent, and the
// only bright block on the screen. Hard-edged it is flat with a solid shadow;
// where the theme is glass it is the screen's one piece of it; on a blade it is
// a wash of white light. What is in use,
// or where you are, is flat grey in both.
//   ChosenBlock { anchors.fill: parent; chosen: row.current; inUse: row.modelData.inUse }
Item {
    id: block
    property color tint: Theme.accent
    property real radius: Theme.radius
    property bool chosen: true
    property bool inUse: false
    // On something that is glass itself (a sheet, the keyboard): flat.
    property bool flat: false
    property int lift: Theme.chosenLift     // 0: no shadow, where it fills its place edge to edge
    Gel { anchors.fill: parent; radius: block.radius; tint: block.tint; visible: block.chosen && !Theme.hard && !Theme.bladed && (!Theme.glassy || block.flat) }
    Loader {
        anchors.fill: parent
        active: Theme.bladed && block.chosen
        sourceComponent: BladeLight { tile: true; radius: Math.min(block.radius, height / 2) }
    }
    Loader {
        anchors.fill: parent
        active: Theme.glassy && block.chosen && !block.flat
        sourceComponent: GlassBlock { radius: block.radius; tint: block.tint }
    }
    Rectangle {
        x: block.lift; y: block.lift
        width: parent.width; height: parent.height
        visible: Theme.hard && block.chosen && block.lift > 0
        color: Theme.text
    }
    Rectangle {
        anchors.fill: parent
        visible: Theme.panes && (block.inUse && !block.chosen || Theme.hard && block.chosen)
        radius: Math.min(block.radius, height / 2)
        color: block.chosen ? block.tint : Theme.resting
        border.width: block.chosen && block.lift > 0 ? Theme.edge : 0
        border.color: Theme.background
    }
}
