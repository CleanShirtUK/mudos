import QtQuick
import Mudos

// Blades: an achievement as a small framed picture, faint until it is unlocked.
Item {
    id: tile
    property var entry: ({})
    property bool selected: false
    signal tapped()
    readonly property bool secret: !!entry.hidden && !entry.unlocked
    readonly property string source: secret ? "" : (entry.unlocked ? entry.icon : entry.iconLocked || entry.icon) || ""
    Rectangle {
        anchors.fill: parent
        radius: Theme.radius
        color: Qt.rgba(0, 0, 0, 0.07)
        border.width: 2
        border.color: Qt.rgba(0, 0, 0, 0.42)
        Rectangle { anchors { fill: parent; margins: 2 } radius: parent.radius - 2; color: "transparent"; border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.28) }
    }
    BladeLight { visible: tile.selected; anchors.fill: parent; tile: true; radius: Theme.radius }
    Image {
        id: picture
        anchors { fill: parent; margins: 11 }
        source: tile.source
        sourceSize: Qt.size(160, 160)
        fillMode: Image.PreserveAspectFit
        asynchronous: true
        opacity: tile.entry.unlocked ? 1 : 0.6
    }
    Icon { anchors.centerIn: parent; visible: picture.status !== Image.Ready; name: "trophy"; size: parent.width * 0.42; color: Theme.textDim }
    TapHandler { onTapped: { Ui.touchMode = true; tile.tapped() } }
}
