import QtQuick
import Mudos

// Friends where the theme is hard-edged, as the right pane of a screen
// (PagesView: a category a network, and one of the in-game menu): the list,
// and in its place a friend's conversation once one is opened. B goes back to
// the list.
FocusScope {
    id: friends
    property var shell
    property bool bare: true
    property string network: ""
    property bool inGame: false
    property string heading: network ? Format.providerName(network) : inGame ? qsTr("Friends") : qsTr("All friends")
    property var friend: null
    readonly property Item chat: chatLoader.item
    readonly property var on: list.shown.filter(f => f.state !== "offline")
    readonly property string paneTitle: chat ? chat.title : heading
    readonly property string detail: chat ? chat.status(chat.friend) : list.overview.ready ? qsTr("%1 online").arg(Format.number(on.length)) : ""
    readonly property var hints: chat ? chat.hints : list.hints

    FriendsView {
        id: list
        anchors.fill: parent
        focus: !friends.friend
        visible: !friends.friend
        shell: friends.shell
        flat: true
        compact: friends.inGame
        wide: true
        listWidth: width
        filter: friends.network
        onFriendPicked: friend => friends.friend = friend
    }
    Loader {
        id: chatLoader
        anchors.fill: parent
        active: !!friends.friend
        focus: active
        sourceComponent: FriendPage {
            shell: friends.shell
            friend: friends.friend
            embedded: true
            onBackRequested: { friends.friend = null; list.forceActiveFocus() }
        }
        onLoaded: item.forceActiveFocus()
    }
}
