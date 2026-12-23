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
    property bool danger: true       // red, with Cancel selected first
    visible: false
    z: 100

    // danger false: a plain question, its answer selected first.
    function ask(title, body, confirmText, onConfirm, danger) {
        dialog.title = title
        dialog.body = body
        dialog.confirmText = confirmText
        dialog.onConfirm = onConfirm
        dialog.danger = danger !== false
        visible = true
        menu.currentIndex = dialog.danger ? 0 : 1
        menu.forceActiveFocus()
    }
    function close() {
        visible = false
        if (returnFocus) returnFocus.forceActiveFocus()
    }

    // Modal: B closes it, and no other key reaches what is behind it.
    Keys.onPressed: (event) => { if (Buttons.is(event, Buttons.b)) close(); event.accepted = true }

    Pour { id: pour; shown: dialog.visible; card: pourCard }
    Rectangle { anchors.fill: parent; color: Theme.scrim; opacity: pour.dim }
    Rectangle {
        id: pourCard
        anchors.centerIn: parent
        transform: pour.scale
        opacity: pour.fade
        width: 760
        height: col.implicitHeight + 96
        color: "transparent"
        PanelSurface { anchors.fill: parent; solid: true }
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
                    { text: dialog.confirmText, danger: dialog.danger,
                      action: () => { const f = dialog.onConfirm; dialog.close(); if (f) f() } },
                ]
            }
        }
    }
}
