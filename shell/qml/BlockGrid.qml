import QtQuick
import Mudos

// Hard-edged grids of covers, in the right pane (PaneView): five across, the
// first at the pane's own start. The next row runs off the foot of the screen,
// and the last stops clear of the hints. Its owner gives the delegate, whose
// cell has half the gap all round its card.
GridView {
    id: grid
    // Blades: a list, a game to a row (BlockCard).
    readonly property int columns: Theme.bladed ? 1 : 5
    readonly property real gap: Theme.bladed ? 0 : 40
    readonly property real cardWidth: Theme.bladed ? parent.width : 232
    property int foot: 0             // under each picture, for what it says (BlockCard)
    readonly property real cardHeight: Theme.bladed ? 74 : 348 + foot
    x: Theme.bladed ? 0 : 24 - gap / 2
    y: Theme.bladed ? 0 : -gap / 2
    width: columns * cellWidth + 0.5
    height: Theme.bladed ? Ui.wholeRows(parent.height, activeFocus) : parent.height - y
    cellWidth: cardWidth + gap
    cellHeight: cardHeight + gap
    bottomMargin: Theme.bladed ? 44 : 108
    keyNavigationEnabled: true
    highlightRangeMode: GridView.ApplyRange
    preferredHighlightBegin: 0
    preferredHighlightEnd: height - bottomMargin
    highlightMoveDuration: Theme.normal
    cacheBuffer: 800
    onCountChanged: if (count && (currentIndex < 0 || currentIndex >= count)) currentIndex = 0
    function toStart() { currentIndex = 0; contentY = originY }
}
