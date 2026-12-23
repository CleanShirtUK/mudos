import QtQuick
import Mudos

// The Store space: every store's shop at once (StoreView), in the room the
// layout leaves for it.
FocusScope {
    id: tab
    // Its hints, for a bar shared between spaces (LiquidHome sets ownHints
    // false and draws them itself: one bar that rolls, not two crossing).
    property bool ownHints: true
    readonly property var hints: view.hints
    property var shell
    property real topInset: 150      // room for the layout's own bar
    // A footer band the layout draws at the bottom of this space (Blades):
    // the content stops above it and the hints sit in it.
    property real footer: 0
    property bool showTitle: false

    StoreView {
        id: view
        focus: true
        shell: tab.shell
        // In Blades (`footer > 0`), extend flush to the inner panel border so
        // artwork dissolves cleanly into the panel edge instead of clipping mid-panel.
        anchors {
            fill: parent
            topMargin: tab.topInset
            leftMargin: tab.footer > 0 ? -28 : 0
            rightMargin: tab.footer > 0 ? -28 : 0
            bottomMargin: tab.footer > 0 ? tab.footer + 4 : 0
        }
        sideMargin: tab.footer > 0 ? 38 : Theme.margin
        bottomFade: tab.footer > 0 ? 115 : 140
        footRoom: tab.footer > 0 ? 12 : 124
    }
    HintBar {
        pill: tab.footer <= 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: tab.footer > 0 ? 6 : Theme.margin; bottomMargin: tab.footer > 0 ? (tab.footer - height) / 2 : 48 }
        hints: view.hints
        docked: !tab.ownHints
    }
}
