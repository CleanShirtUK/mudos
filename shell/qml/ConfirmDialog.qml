import QtQuick
import Mudos

// "Are you sure?" with the safe choice selected by default.
FocusScope {
    id: dialog
    property Item returnFocus: null
    property string title: ""
    property string body: ""
    property string confirmText: "OK"
    property string cancelText: ""
    property var onConfirm: null
    property string otherText: ""    // a second answer, between Cancel and the first
    property var onOther: null
    property bool danger: true       // red, with Cancel selected first
    visible: false
    z: 100
    onVisibleChanged: Ui.modalShown(dialog, visible)
    Component.onDestruction: Ui.modalShown(dialog, false)

    // danger false: a plain question, its answer selected first.
    function ask(title, body, confirmText, onConfirm, danger, cancelText, otherText, onOther) {
        dialog.title = title
        dialog.body = body
        dialog.confirmText = confirmText
        dialog.onConfirm = onConfirm
        dialog.cancelText = cancelText || ""
        dialog.danger = danger !== false
        dialog.otherText = otherText || ""
        dialog.onOther = onOther || null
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

    Pour { id: pour; shown: dialog.visible }
    Rectangle { anchors.fill: parent; color: Theme.scrim; opacity: pour.fade }
    Rectangle {
        id: pourCard
        anchors.centerIn: parent
        opacity: pour.fade
        width: 760
        height: 40 + col.implicitHeight + 24 + keys.height + 32
        color: "transparent"
        PanelSurface { anchors.fill: parent; solid: true }
        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 40 }
            spacing: 16
            Text {
                width: parent.width
                text: dialog.title
                textFormat: Text.PlainText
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
                textFormat: Text.PlainText
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.WordWrap
            }
            Item { width: 1; height: 8 }
            MenuList {   // its rows' words in line with the question's
                id: menu
                x: -24
                width: parent.width + 48
                backed: false   // the card is its panel
                items: [
                    { text: dialog.cancelText || qsTr("Cancel"), action: () => dialog.close() },
                ].concat(dialog.otherText ? [{ text: dialog.otherText, danger: dialog.danger,
                      action: () => { const f = dialog.onOther; dialog.close(); if (f) f() } }] : []).concat([
                    { text: dialog.confirmText, danger: dialog.danger,
                      action: () => { const f = dialog.onConfirm; dialog.close(); if (f) f() } },
                ])
            }
        }
        HintBar {
            id: keys
            anchors { right: parent.right; bottom: parent.bottom; margins: 32 }
            hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
        }
    }
}
