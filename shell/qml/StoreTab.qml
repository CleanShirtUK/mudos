import QtQuick
import Mudos

// The Store space: every store's shop at once (StoreView), in the room the
// layout leaves for it.
FocusScope {
    id: tab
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
        anchors { fill: parent; topMargin: tab.topInset; bottomMargin: tab.footer > 0 ? tab.footer + 8 : 130 }
        sideMargin: tab.footer > 0 ? 6 : Theme.margin
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: tab.footer > 0 ? 6 : Theme.margin; bottomMargin: tab.footer > 0 ? (tab.footer - height) / 2 : 56 }
        hints: view.hints
    }
}
