import QtQuick
import Mudos

// A game's wide picture with its logo on it, or without one its name: on
// Home's cards (WideCard), and wherever else a game is shown wide.
Item {
    id: face
    property var game: ({})
    readonly property var pictures: (game && game.art) || ({})
    property size decodeSize: Qt.size(640, 360)
    property bool named: true          // off where its name is beside it, too small to read on it
    // In here a thing is hidden by its opacity: Rounded draws from a hidden
    // item, where one whose `visible` comes later is never drawn.
    Rectangle { anchors.fill: parent; color: Theme.surface }
    GameArt {
        id: art
        anchors.fill: parent
        kind: "hero"
        art: face.pictures
        title: ""
        provider: (face.game && face.game.provider) || ""
        decodeSize: face.decodeSize
    }
    // A picture chosen for the hero has no name on it; the others do.
    readonly property bool bare: !art.ready || art.source === pictures.hero
    Rectangle {
        anchors.fill: parent
        opacity: face.bare ? 1 : 0
        color: Qt.rgba(0, 0, 0, logo.usable ? 0.3 : face.named ? 0.42 : 0)
    }
    Image {
        id: logo
        readonly property string address: face.pictures.logo && !Ui.artMissing(face.pictures.logo) ? face.pictures.logo : ""
        readonly property bool usable: status === Image.Ready
        opacity: face.bare && usable ? 1 : 0
        anchors.centerIn: parent
        width: parent.width * 0.68
        height: parent.height * 0.6
        source: art.artUrl(address)
        sourceSize: Qt.size(440, 220)
        fillMode: Image.PreserveAspectFit
        asynchronous: true
        mipmap: true
        onStatusChanged: if (status === Image.Error) Ui.markArtMissing(address)
    }
    Text {
        opacity: face.named && face.bare && (logo.address === "" || logo.status === Image.Error) ? 1 : 0
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 16 }
        text: (face.game && face.game.title) || ""
        textFormat: Text.PlainText
        color: "white"
        font.family: Theme.headingFont
        font.pixelSize: Theme.textBody
        font.weight: Font.Bold
        wrapMode: Text.WordWrap
        maximumLineCount: 3
        elide: Text.ElideRight
    }
}
