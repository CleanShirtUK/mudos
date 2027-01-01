import QtQuick
import Mudos

// Blades: a game's achievements as its page on the original: the chosen one in
// full in a frame across the top, and under it a picture for each.
Item {
    id: view
    property var items: []
    readonly property alias current: grid.currentIndex
    readonly property var chosen: items[grid.currentIndex] || null
    readonly property bool secret: !!chosen && !!chosen.hidden && !chosen.unlocked
    onActiveFocusChanged: if (activeFocus) grid.forceActiveFocus()
    Rectangle {
        id: top
        visible: !!view.chosen
        width: parent.width; height: 116
        radius: Theme.radius
        color: Qt.rgba(1, 1, 1, 0.07)
        border.width: 2; border.color: Qt.rgba(0, 0, 0, 0.46)
        component Words: Text {
            x: 26
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            elide: Text.ElideRight
        }
        Words { y: 16; width: top.width - 52 - how.width - 30; text: !view.chosen ? "" : view.secret ? qsTr("Hidden achievement") : view.chosen.name || "" }
        Words { y: 64; width: top.width - 52; font.pixelSize: Theme.textSmall + 1
                text: !view.chosen ? "" : view.secret ? qsTr("Keep playing to find out what it is.") : view.chosen.description || "" }
        Words { id: how; y: 16; x: top.width - 26 - width
                text: !view.chosen ? "" : view.chosen.unlocked ? (view.chosen.unlockedAt ? qsTr("Unlocked %1").arg(Format.ago(view.chosen.unlockedAt)) : qsTr("Unlocked"))
                    : view.chosen.rarity >= 0 ? qsTr("%1% have it").arg(Format.number(view.chosen.rarity, 1)) : qsTr("Locked") }
    }
    GridView {
        id: grid
        readonly property int columns: 10
        y: top.height + 24
        width: parent.width + 24
        height: Math.floor((parent.height - y) / cellHeight) * cellHeight
        cellWidth: Math.floor(width / columns)
        cellHeight: cellWidth - 2
        clip: true
        focus: true
        model: view.items.length
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height
        highlightMoveDuration: Theme.normal
        delegate: Item {
            id: cell
            required property int index
            width: grid.cellWidth; height: grid.cellHeight
            BladeTile {
                width: grid.cellWidth - 24; height: width
                entry: view.items[cell.index] || ({})
                selected: cell.GridView.isCurrentItem && grid.activeFocus
                onTapped: { grid.currentIndex = cell.index; grid.forceActiveFocus() }
            }
        }
        Keys.onPressed: event => Sounds.step(grid, event)
    }
    MoreBelow { view: grid }
}
