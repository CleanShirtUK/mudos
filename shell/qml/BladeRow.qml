import QtQuick
import Mudos

// Blades: a game in a list (BlockCard, in a BlockGrid of one column). Its icon
// and its name, and at the end what there is to say. Chosen, its icon grows,
// what it is said under the name, and the rows after it make room.
Item {
    id: row
    property var of: ({ selected: false, parent: null, width: 0, height: 74, title: "", about: "", tag: "", price: "", art: ({}), progress: -2, failures: 0 })   // the BlockCard
    readonly property bool selected: of.selected
    readonly property Item cell: of.parent
    readonly property var view: cell ? cell.GridView.view : null
    readonly property int grow: 44
    readonly property bool after: !!view && view.activeFocus && cell.index > view.currentIndex
    readonly property string said: [of.price, of.tag].filter(s => s).join("   ")
    y: after ? grow : 0
    width: of.width
    height: of.height + (selected ? grow : 0)
    BladeLight { visible: row.selected; anchors { fill: parent; topMargin: 1; bottomMargin: 1 } }
    Item {
        id: icon
        x: 20
        anchors.verticalCenter: parent.verticalCenter
        width: row.selected ? 96 : 52; height: width
        clip: true
        readonly property var pictures: of.art || ({})
        Rectangle { anchors.fill: parent; color: Qt.rgba(0, 0, 0, 0.18); visible: picture.status !== Image.Ready }
        Image {
            id: picture
            readonly property string from: { of.failures; return [icon.pictures.icon, icon.pictures.cover, icon.pictures.wide].find(u => u && !Ui.artMissing(u)) || "" }
            anchors.fill: parent
            source: !from ? "qrc:/qt/qml/Mudos/assets/game-cover-placeholder.svg" : /^https?:/.test(from) ? "image://art/" + encodeURIComponent(from) : from
            readonly property bool square: from !== "" && from === icon.pictures.icon
            sourceSize: square ? Qt.size(192, 192) : Qt.size(192, 288)
            fillMode: Image.PreserveAspectCrop
            verticalAlignment: Image.AlignTop
            asynchronous: true
            onStatusChanged: if (status === Image.Error && from) { Ui.markArtMissing(from); of.failures++ }
        }
        Rectangle { anchors.fill: parent; color: "transparent"; border.width: 1; border.color: Qt.rgba(0, 0, 0, 0.4) }
    }
    Column {
        x: icon.x + icon.width + 20
        width: value.x - x - 20
        anchors.verticalCenter: parent.verticalCenter
        spacing: 2
        Text {
            width: parent.width
            text: of.title
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
            elide: Text.ElideRight
        }
        Text {
            visible: row.selected && text !== ""
            width: parent.width
            text: of.about
            textFormat: Text.PlainText
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            elide: Text.ElideRight
        }
    }
    Text {
        id: value
        anchors { right: parent.right; rightMargin: 24; verticalCenter: parent.verticalCenter }
        width: Math.min(implicitWidth, row.width * 0.45)
        text: row.said
        textFormat: Text.PlainText
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        elide: Text.ElideRight
    }
    ProgressStrip { visible: of.progress > -2; x: icon.x + icon.width + 20; width: parent.width - x - 24; height: 6; anchors { bottom: parent.bottom; bottomMargin: 6 } value: of.progress }
    BladeRule { visible: !(row.view && row.view.grooved && row.view.activeFocus && (row.selected || row.cell.index === row.view.currentIndex - 1)); width: parent.width; anchors.bottom: parent.bottom }
}
