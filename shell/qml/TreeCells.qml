import QtQuick
import Mudos

// Blocks of one width side by side in a row of a hard-edged menu (TreeRow): the
// console's drives. Each has its name over how it stands. The one shown is
// grey, and the accent while the row has the controller.
Item {
    id: cells
    property var item: ({ cells: [], at: 0 })
    property bool lit: false
    property bool open: false
    signal tapped(int index)
    readonly property real gap: 24
    readonly property real each: (width - gap * (item.cells.length - 1)) / Math.max(1, item.cells.length)
    height: 120
    function spanOf(i) { return { x: i * (each + gap), w: each, y: 0, h: height } }
    Repeater {
        model: cells.item.cells.length
        Item {
            id: cell
            required property int index
            readonly property var entry: cells.item.cells[index] || ({})
            readonly property bool on: index === cells.item.at
            readonly property bool lit: on && cells.lit
            x: index * (cells.each + cells.gap)
            width: cells.each
            height: cells.height
            Rectangle {   // one that is not shown, by its edge
                anchors { fill: parent; rightMargin: Theme.chosenLift }
                visible: !cell.on && !Theme.bladed
                radius: Theme.radius
                color: "transparent"
                border.width: Theme.hard ? Theme.edge : 2
                border.color: Theme.hard ? Theme.rule : Theme.fade(Theme.text, 0.2)
            }
            ChosenBlock { visible: !Theme.bladed; anchors { fill: parent; rightMargin: Theme.chosenLift } chosen: cell.lit && !Theme.glassy; inUse: cell.on && !cell.lit }
            BladeLight { visible: Theme.bladed && cell.on; opacity: cell.lit ? 1 : 0.35; anchors.fill: parent }
            Text {
                x: 24; y: 22
                width: parent.width - 48 - Theme.chosenLift
                text: cell.entry.text || ""
                textFormat: Text.PlainText
                color: cell.lit ? Theme.selectedText : Theme.text
                font.family: Theme.headingFont
                font.pixelSize: Theme.textBody
                font.weight: Theme.labelWeight
                elide: Text.ElideRight
            }
            Text {
                x: 24; y: 66
                width: parent.width - 48 - Theme.chosenLift
                text: cell.entry.value || ""
                textFormat: Text.PlainText
                color: cell.lit ? Theme.selectedText : cell.on ? Theme.text : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                elide: Text.ElideRight
            }
            TapHandler { onTapped: { Ui.touchMode = true; cells.tapped(cell.index) } }
        }
    }
}
