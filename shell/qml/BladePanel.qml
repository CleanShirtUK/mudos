import QtQuick
import Mudos

// Blades: what there is to know about the chosen row, in a frame beside the
// list: what it is across its top, its picture with its facts, then what it is
// about.
//   info: { kicker, title, art, facts: [{icon, text}], about }
Rectangle {
    id: panel
    property var info: null
    readonly property var art: (info && info.art) || ({})
    visible: !!info
    radius: Theme.radiusLarge
    color: Qt.rgba(1, 1, 1, 0.07)
    border.width: 2
    border.color: Qt.rgba(0, 0, 0, 0.46)
    Rectangle { anchors { fill: parent; margins: 2 } radius: parent.radius - 2; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.30) }

    component Caption: Rectangle {
        property alias text: word.text
        x: 3; width: panel.width - 6; height: 58
        color: Qt.rgba(0, 0, 0, 0.13)
        Text {
            id: word
            x: 25; width: parent.width - 50
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
            elide: Text.ElideRight
        }
    }
    Caption { y: 3; radius: panel.radius - 3; text: panel.info && panel.info.kicker || "" }
    Item {
        id: shown
        x: 28; y: 84
        width: 204; height: 306
        readonly property string source: [panel.art.cover, panel.art.wide, panel.art.landscape, panel.art.hero].find(u => u && !Ui.artMissing(u)) || ""
        readonly property bool upright: source === panel.art.cover
        GameArt { anchors.fill: parent; art: panel.art; title: ""; provider: panel.info && panel.info.provider || "" }
        Rectangle { anchors { fill: parent; margins: -2 } color: "transparent"; border.width: 2; border.color: Qt.rgba(0, 0, 0, 0.45) }
    }
    Column {
        x: shown.x + shown.width + 30
        y: shown.y - 4
        width: panel.width - x - 28
        spacing: 16
        Text {
            id: name
            width: parent.width
            text: panel.info && panel.info.title || ""
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
            font.weight: Font.Bold
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        Facts { width: parent.width; room: shown.height - name.height - 12; items: panel.info && panel.info.facts || [] }
    }
    Caption { id: second; y: shown.y + shown.height + 26; visible: about.text !== ""; text: qsTr("About") }
    Text {
        id: about
        x: 28; y: second.y + second.height + 18
        width: panel.width - 56
        height: panel.height - y - 20
        text: ((panel.info && panel.info.about) || "").replace(/\s+/g, " ").trim()
        textFormat: Text.PlainText
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        lineHeight: 1.16
        wrapMode: Text.WordWrap
        maximumLineCount: Math.max(1, Math.floor(height / (Theme.textSmall * 1.36)))
        elide: Text.ElideRight
    }
}
