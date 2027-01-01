import QtQuick
import Mudos

// One achievement on a game's page: its name, how it is earned, and how many
// have it (or that you do).
Item {
    id: card
    property var entry: ({})         // {name, description, unlocked, hidden, rarity}
    property bool selected: false
    signal tapped()
    readonly property bool secret: !!entry.hidden && !entry.unlocked
    readonly property color ink: selected ? Theme.selectedText : Theme.text
    readonly property color inkDim: selected ? Theme.selectedTextDim : Theme.textDim
    width: 411
    height: Theme.panes ? 172 : 184
    Rectangle {
        anchors.fill: parent
        radius: Theme.radius
        color: Theme.panes ? Theme.surfaceHigh : Theme.fade(Theme.surfaceHigh, 0.86)
    }
    ChosenBlock { anchors.fill: parent; radius: Theme.radius; visible: card.selected }
    Column {
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 24; topMargin: 20 }
        spacing: 12
        Text {
            width: parent.width
            text: card.secret ? qsTr("Hidden achievement") : card.entry.name || ""
            textFormat: Text.PlainText
            color: card.ink
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
            font.weight: Theme.panes ? Theme.labelWeight : Font.Bold
            fontSizeMode: Theme.panes ? Text.FixedSize : Text.HorizontalFit
            minimumPixelSize: Theme.textSmall
            elide: Text.ElideRight
        }
        Text {
            width: parent.width
            text: card.secret ? qsTr("Keep playing to find out") : card.entry.description || ""
            textFormat: Text.PlainText
            color: card.inkDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            elide: Text.ElideRight
        }
        Facts {
            width: parent.width
            ink: card.inkDim
            glyph: card.inkDim
            items: [card.entry.unlocked ? { icon: "check", text: qsTr("Unlocked"), tone: card.selected ? "" : "good" }
                    : card.entry.rarity >= 0 ? { icon: "people", text: qsTr("%1% have it").arg(Format.number(card.entry.rarity, 1)) }
                    : { icon: "trophy", text: card.entry.name ? qsTr("Not unlocked yet") : "" }]
        }
    }
    TapHandler { onTapped: { Ui.touchMode = true; card.tapped() } }
}
