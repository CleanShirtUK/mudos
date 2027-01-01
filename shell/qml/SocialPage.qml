import QtQuick
import Mudos

// Friends as a page of its own, for layouts that open it from a list (the
// cross bar, teletext, the Guide over a game). Elsewhere it is a space:
// FriendsTab.
SubPage {
    zone: "friends"
    id: page
    title: "Friends"
    hints: view.hints.concat([{ button: "b", text: "Back" }])
    FriendsView { id: view; anchors.fill: parent; focus: true; shell: page.shell }
}
