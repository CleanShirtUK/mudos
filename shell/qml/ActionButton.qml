import QtQuick
import Mudos

// One button in a row of them (ActionRow, Home): its icon, its word and the
// controller button that does the same (`button`). Chosen, it is the accent;
// where the theme is hard-edged, with the solid shadow every chosen thing has.
Item {
    id: key
    property string text: ""
    property string detail: ""       // beside the word: a size, how far along
    property string icon: ""
    property string button: ""       // "x": pressing it does this from anywhere
    property bool primary: false     // the one thing the page is for
    property bool selected: false
    property bool available: true
    property bool danger: false
    property string busy: ""         // what it is doing since it was pressed
    signal tapped()

    readonly property bool filled: selected && available
    readonly property color ink: filled || selected && Theme.panes ? Theme.selectedText
        : danger && !Theme.panes ? Theme.bad : Theme.text   // hard: red beside the accent reads as chosen
    readonly property real corner: Theme.pill(height)
    implicitHeight: primary || Theme.panes ? 92 : 76
    implicitWidth: Math.max(primary ? 280 : 0, words.implicitWidth + (Theme.panes ? 62 : primary ? 80 : 56))
    height: implicitHeight
    width: implicitWidth
    opacity: Theme.panes ? (available || selected ? 1 : 0.5) : busy ? 0.7 : available ? 1 : selected ? 0.8 : 0.5
    Behavior on opacity { NumberAnimation { duration: Theme.fast } }

    Rectangle {
        anchors.fill: parent
        radius: key.corner
        color: Theme.panes ? (key.selected && !key.available ? Theme.accent : Theme.glassy ? Theme.surfaceHigh : Theme.surface) : Theme.fade(Theme.background, 0.66)
        border.width: Theme.glassy ? 0 : Theme.hard ? Theme.edge : key.selected ? 2 : 1
        border.color: key.selected && !key.available ? Theme.accent : Theme.hard ? Theme.text : Theme.fade(Theme.text, 0.22)
    }
    ChosenBlock {
        anchors.fill: parent
        radius: key.corner
        visible: key.filled
    }
    Row {
        id: words
        anchors.centerIn: parent
        spacing: Theme.panes ? 16 : 14
        Icon {
            anchors.verticalCenter: parent.verticalCenter
            name: key.icon
            size: key.primary ? 36 : 30
            color: key.ink
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: key.busy || key.text
            textFormat: Text.PlainText
            color: key.ink
            style: key.filled ? Text.Raised : Text.Normal
            styleColor: Theme.emboss
            font.family: Theme.headingFont
            font.pixelSize: key.primary && !Theme.panes ? Theme.textLarge : Theme.textBody
            font.weight: Theme.panes ? Theme.labelWeight : key.primary ? Font.Bold : Font.DemiBold
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            visible: text !== "" && !key.busy
            text: key.detail
            textFormat: Text.PlainText
            color: key.filled ? Theme.selectedTextDim : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        ButtonHint {
            anchors.verticalCenter: parent.verticalCenter
            visible: key.button !== ""
            button: key.button || "a"
            spacing: 0
        }
    }
    TapHandler { onTapped: { Ui.touchMode = true; key.tapped() } }
}
