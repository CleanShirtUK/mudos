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
    readonly property bool blade: Theme.layout === "blades"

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
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: root.blade ? 0 : 24 }
        width: root.activeFriend ? 980 : root.blade ? Math.round(parent.width * 0.415) : 760
        bladeForm: "guide"
        bladeLabel: "Friends"
        readonly property int inset: root.blade ? 72 : 44
        Behavior on width { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

        Column {
            id: header
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: panel.inset; topMargin: 34
                      rightMargin: root.blade ? panel.bladeRightInset : panel.inset }
            spacing: 6
            Text {
                text: root.activeFriend ? (root.activeFriend.name || "Chat") : "Friends"
                color: root.blade ? "white" : Theme.text
                font.family: Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.textTitle
                font.weight: Font.DemiBold
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
                width: parent.width
            }
            Text {
                visible: text !== ""
                text: root.activeFriend ? (root.activeFriend.activity || root.activeFriend.state || "") : ""
                color: root.blade ? "white" : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
                width: parent.width
            }
        }

        FocusScope {
            anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: overlayHints.top
                      margins: panel.inset; topMargin: root.blade ? 68 : 24; bottomMargin: 20
                      rightMargin: root.blade ? panel.bladeRightInset : panel.inset }
            clip: true
            focus: true

            FriendsView {
                id: view
                anchors.fill: parent
                compact: true
                onBlade: root.blade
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
                        onBlade: root.blade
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
            anchors { left: parent.left; bottom: parent.bottom; leftMargin: panel.inset; bottomMargin: root.blade ? 33 : 44 }
            pill: !root.blade
            hints: [{ button: "a", text: "Select" }, { button: "b", text: root.activeFriend ? "Back to Friends" : "Back to Guide" }]
        }
    }
}
