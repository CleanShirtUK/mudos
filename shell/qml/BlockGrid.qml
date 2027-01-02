import QtQuick
import Mudos

// Hard-edged grids of covers, in the right pane (PaneView): five across, the
// first at the pane's own start. It ends over the hints and stops on whole
// rows, so the top one is never cut. Its owner gives the delegate, whose
// cell has half the gap all round its card.
GridView {
    id: grid
    // Blades: a list, a game to a row (BlockCard).
    readonly property int columns: Theme.bladed ? 1 : 5
    readonly property var fit: Ui.paneFit(parent.width, foot, parent.height)
    readonly property real cardWidth: fit.cardWidth
    property bool grooved: false     // Blades: a groove beside it draws the lines round the chosen one
    property int foot: 0             // under each picture, for what it says (BlockCard)
    readonly property real cardHeight: fit.cardHeight
    x: Theme.bladed ? 0 : 24 - fit.gapX / 2
    y: -fit.gapY / 2
    width: columns * cellWidth + 0.5
    height: Theme.bladed ? Ui.wholeRows(parent.height, activeFocus) : parent.height - y
    cellWidth: fit.cellWidth
    cellHeight: fit.cellHeight
    bottomMargin: Theme.bladed ? 44 : Ui.rest(height, cellHeight)
    keyNavigationEnabled: true
    highlightRangeMode: GridView.ApplyRange
    preferredHighlightBegin: 0
    preferredHighlightEnd: height - bottomMargin
    highlightMoveDuration: Theme.normal
    cacheBuffer: 800
    onCountChanged: if (count && (currentIndex < 0 || currentIndex >= count)) currentIndex = 0
    function toStart() { currentIndex = 0; contentY = originY }
}
