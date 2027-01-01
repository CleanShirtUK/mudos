import QtQuick
import Mudos

// Ways into a collection as tiles, four across (three where the page is
// narrow: Blades, between its edges): the Library's and Ready to install's
// front pages, and a kind's stores and systems. The rows share the height
// there is; more rows than that scroll.
// tiles: [{ key, title, line, items (covers), icon? | search?, run }]
GridView {
    id: tiles
    property var entries: []
    property int columns: width / 4 - gap < 340 ? 3 : 4
    property int rowsShown: 0            // 0: as many as there are, or as fit
    readonly property real gap: Theme.cardGap
    readonly property int rowCount: Math.max(1, Math.ceil(entries.length / columns))
    readonly property int rowsFit: rowsShown || Math.max(1, Math.min(rowCount, Math.floor(height / 190)))
    signal activated(var tile)
    // Up from the first row, for what is above.
    signal leftTop()

    cellWidth: width / columns
    cellHeight: Math.min(260, height / rowsFit)
    interactive: contentHeight > height + 1
    snapMode: GridView.SnapToRow
    boundsBehavior: Flickable.StopAtBounds
    highlightRangeMode: GridView.ApplyRange
    preferredHighlightBegin: 0
    preferredHighlightEnd: Math.max(0, height - cellHeight)
    highlightMoveDuration: Theme.normal
    keyNavigationEnabled: true
    // The model is the count: tiles whose words or covers change are updated
    // in place, not made again.
    model: entries.length
    function choose(key) { const i = entries.findIndex(t => t.key === key); currentIndex = Math.max(0, i) }
    CardLens { id: lens; view: tiles }
    MoreBelow { view: tiles; drop: 0 }
    delegate: Item {
        id: slot
        required property int index
        readonly property var tile: tiles.entries[index] || ({})
        readonly property Item lensTarget: card
        width: tiles.cellWidth
        height: tiles.cellHeight
        opacity: Ui.fits(y, height, tiles.contentY, tiles.height) ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        StoreCategoryCard {
            id: card
            lensed: lens.wanted
            anchors.centerIn: parent
            width: parent.width - tiles.gap
            height: parent.height - tiles.gap
            title: slot.tile.title || ""
            line: slot.tile.line || ""
            items: slot.tile.items || []
            search: !!slot.tile.search
            icon: slot.tile.icon || ""
            selected: tiles.activeFocus && slot.index === tiles.currentIndex
            onActivated: { tiles.currentIndex = slot.index; tiles.forceActiveFocus(); tiles.activated(slot.tile) }
        }
    }
    Keys.onPressed: (event) => {
        Sounds.step(tiles, event)
        if (Buttons.is(event, Buttons.a)) {
            const t = entries[currentIndex]
            if (t) tiles.activated(t)
            event.accepted = true
        } else if (event.key === Qt.Key_Up && currentIndex < columns) {
            tiles.leftTop()
            event.accepted = true
        }
    }
}
