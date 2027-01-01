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
    anchors { leftMargin: Ui.overLeft(parent); rightMargin: Ui.overRight(parent) }
    visible: false
    z: 100
    onVisibleChanged: Ui.modalShown(dialog, visible)
    Component.onCompleted: { const over = Ui.whole(parent); if (over !== parent) parent = over }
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
    Rectangle { anchors.fill: parent; color: Theme.crossed ? Qt.rgba(0.125, 0.13, 0.16, 0.95) : Theme.scrim; opacity: pour.fade }
    Repeater {   // the cross: the whole screen, between two fine lines
        model: Theme.crossed ? [195, dialog.height - 205] : []
        Rectangle { required property var modelData; y: modelData; width: dialog.width; height: 2; color: Qt.rgba(1, 1, 1, 0.42); opacity: pour.fade }
    }
    Rectangle {
        id: pourCard
        // Blades: a sheet at the right, its question on the band across it.
        x: Theme.bladed ? parent.width - width : (parent.width - width) / 2
        y: Theme.bladed ? 0 : (parent.height - height) / 2
        opacity: pour.fade
        width: 760
        height: Theme.bladed ? parent.height : 40 + col.implicitHeight + 24 + keys.height + keys.anchors.margins
        color: "transparent"
        PanelSurface { visible: !Theme.crossed; anchors.fill: parent; solid: true; side: Theme.bladed ? "right" : "" }
        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 40; topMargin: Theme.bladed ? 16 : 40 }
            spacing: Theme.panes ? 13 : 16
            Text {
                width: parent.width
                height: Theme.bladed ? 104 : implicitHeight
                verticalAlignment: Theme.bladed ? Text.AlignVCenter : Text.AlignTop
                fontSizeMode: Theme.bladed ? Text.Fit : Text.FixedSize
                minimumPixelSize: Theme.textSmall
                text: dialog.title
                textFormat: Text.PlainText
                color: Theme.barText
                font.family: Theme.headingFont
                font.pixelSize: Theme.textLarge
                font.weight: Theme.headingWeight
                wrapMode: Text.WordWrap
            }
            Text {
                width: parent.width
                visible: !!dialog.body
                text: dialog.body
                textFormat: Text.PlainText
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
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
            opacity: Theme.crossed ? 0 : 1
            seated: true
            ink: Theme.bladed ? Theme.barText : Theme.textDim
            anchors { right: parent.right; bottom: parent.bottom; margins: Theme.panes ? Theme.inset : 32 }
            hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
        }
    }
}
