import QtQuick
import Mudos

// "Are you sure?" with the safe choice selected by default.
FocusScope {
    id: dialog
    property Item returnFocus: null
    property string title: ""
    property string body: ""
    property string confirmText: "OK"
    property var onConfirm: null
    visible: false
    z: 100

    function ask(title, body, confirmText, onConfirm) {
        dialog.title = title
        dialog.body = body
        dialog.confirmText = confirmText
        dialog.onConfirm = onConfirm
        visible = true
        menu.currentIndex = 0
        menu.forceActiveFocus()
    }
    function close() {
        visible = false
        if (returnFocus) returnFocus.forceActiveFocus()
    }

    Keys.onPressed: (event) => { if (Buttons.is(event, Buttons.b)) { close(); event.accepted = true } }

    Rectangle { anchors.fill: parent; color: Theme.scrim }
    Rectangle {
        anchors.centerIn: parent
        width: 760
        height: col.implicitHeight + 96
        radius: Theme.radius * 2
        color: Theme.backgroundRaised
        border.color: Theme.line
        Column {
            id: col
            anchors { fill: parent; margins: 48 }
            spacing: 20
            Text {
                width: parent.width
                text: dialog.title
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
            }
            Text {
                width: parent.width
                visible: !!dialog.body
                text: dialog.body
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.WordWrap
            }
            Item { width: 1; height: 8 }
            MenuList {
                id: menu
                width: parent.width
                items: [
                    { text: "Cancel", action: () => dialog.close() },
                    { text: dialog.confirmText, danger: true,
                      action: () => { const f = dialog.onConfirm; dialog.close(); if (f) f() } },
                ]
            }
        }
    }
}
