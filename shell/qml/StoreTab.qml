import QtQuick
import Mudos

// The Store space: every store's shop at once (StoreView), in the room the
// layout leaves for it.
FocusScope {
    id: tab
    // Its hints, for a bar shared between spaces (its layout sets ownHints
    // false and draws them itself: one bar that rolls, not two crossing).
    property bool ownHints: true
    readonly property var hints: view.hints
    property var shell
    property real topInset: 150      // room for the layout's own bar
    property bool showTitle: false
    function arrive() { view.arrive() }
    function toList() { view.toList() }
    readonly property bool sheetOpen: view.typing

    StoreView {
        id: view
        focus: true
        shell: tab.shell
        anchors { fill: parent; topMargin: view.flat ? 0 : tab.topInset }
        sideMargin: Theme.margin
        bottomFade: 140
        footRoom: 124
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: Theme.margin; bottomMargin: 48 }
        hints: view.hints
        docked: !tab.ownHints || view.flat   // on its pane there
    }
}
