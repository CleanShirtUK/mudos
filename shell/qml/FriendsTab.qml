import QtQuick
import Mudos

// The Friends space: every network's friends in one list (FriendsView), in
// the room the layout leaves for it.
FocusScope {
    id: tab
    // Its hints, for a bar shared between spaces (LiquidHome sets ownHints
    // false and draws them itself: one bar that rolls, not two crossing).
    property bool ownHints: true
    readonly property var hints: view.hints
    property var shell
    property real topInset: 150      // room for the layout's own bar
    property real footer: 0          // a footer band the layout draws (Blades)
    property bool showTitle: false

    FriendsView {
        id: view
        focus: true
        shell: tab.shell
        anchors { fill: parent; topMargin: tab.topInset; bottomMargin: tab.footer > 0 ? tab.footer + 8 : 130
                  leftMargin: tab.footer > 0 ? 6 : Theme.margin; rightMargin: tab.footer > 0 ? 6 : Theme.margin }
    }
    HintBar {
        pill: tab.footer <= 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: tab.footer > 0 ? 6 : Theme.margin; bottomMargin: tab.footer > 0 ? (tab.footer - height) / 2 : 48 }
        hints: view.hints
        docked: !tab.ownHints
    }
}
