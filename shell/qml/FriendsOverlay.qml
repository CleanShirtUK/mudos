import QtQuick
import QtQuick.Controls.Basic
import Mudos

// Compact in-game Friends & Chat overlay inside the STEAM_OVERLAY window so
// the player can read/reply to messages without ever leaving the game for Home.
FocusScope {
    id: root
    property var shell
    signal closed()

    property var activeFriend: null

    function reset() {
        activeFriend = null
        Qt.callLater(() => view.forceActiveFocus())
    }

    Keys.onPressed: (event) => {
        if (event.accepted) return
        if (Buttons.is(event, Buttons.b)) {
            if (activeFriend) {
                activeFriend = null
                Qt.callLater(() => view.forceActiveFocus())
            } else {
                closed()
            }
            event.accepted = true
        }
    }

    Rectangle { anchors.fill: parent; color: Theme.scrim }

    PanelSurface {
        id: panel
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: Theme.panes ? 0 : 24 }
        width: root.activeFriend ? (Theme.panes ? 1340 : 980) : Theme.panes ? 780 : 760
        side: "left"
        readonly property int inset: 40
        Behavior on width { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

        Column {
            id: header
            visible: !Theme.panes      // the bar says it
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: panel.inset; topMargin: 40
                      rightMargin: panel.inset }
            spacing: 8
            Text {
                text: root.activeFriend ? (root.activeFriend.name || "Chat") : "Friends"
                color: Theme.text
                font.family: Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.textTitle
                font.weight: Theme.displayWeight
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
                width: parent.width
            }
            Text {
                visible: text !== ""
                text: root.activeFriend ? (root.activeFriend.activity || root.activeFriend.state || "") : ""
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
                width: parent.width
            }
        }

        FocusScope {
            anchors { left: parent.left; right: parent.right; top: Theme.panes ? parent.top : header.bottom; bottom: overlayHints.top
                      margins: panel.inset; topMargin: Theme.panes ? 127 : 24; bottomMargin: 24
                      rightMargin: panel.inset }
            focus: true

            FriendsView {
                id: view
                anchors.fill: parent
                compact: true
                visible: !root.activeFriend
                focus: !root.activeFriend
                shell: root.shell
                onFriendPicked: (friend) => {
                    root.activeFriend = friend
                    Qt.callLater(() => chatLoader.forceActiveFocus())
                }
            }

            Loader {
                id: chatLoader
                anchors.fill: parent
                active: !!root.activeFriend
                visible: active
                focus: active
                sourceComponent: Component {
                    FriendPage {
                        shell: root.shell
                        friend: root.activeFriend
                        embedded: true
                        onBackRequested: {
                            root.activeFriend = null
                            Qt.callLater(() => view.forceActiveFocus())
                        }
                    }
                }
                onLoaded: item.forceActiveFocus()
            }
        }

        HintBar {
            id: overlayHints
            anchors { left: parent.left; bottom: parent.bottom; leftMargin: panel.inset; bottomMargin: 40 }
            seated: true
            hints: [{ button: "a", text: "Select" }, { button: "b", text: root.activeFriend ? "Back to Friends" : "Back to Guide" }]
        }
    }
}
