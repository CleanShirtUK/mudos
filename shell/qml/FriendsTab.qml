import QtQuick
import Mudos

// The Friends space: every network's friends in one list (FriendsView), in
// the room the layout leaves for it.
FocusScope {
    id: tab
    // Its hints, for a bar shared between spaces (its layout sets ownHints
    // false and draws them itself: one bar that rolls, not two crossing).
    property bool ownHints: true
    readonly property var hints: view.hints
    property var shell
    property real topInset: 150      // room for the layout's own bar
    property bool showTitle: false

    FriendsView {
        id: view
        focus: true
        shell: tab.shell
        listWidth: Math.min(Theme.hubListWidth, width * 0.58)
        asideX: listWidth + 48
        anchors { fill: parent; topMargin: tab.topInset; bottomMargin: 130
                  leftMargin: Theme.margin; rightMargin: Theme.margin }
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: Theme.margin; bottomMargin: 48 }
        hints: view.hints
        docked: !tab.ownHints
    }
}
