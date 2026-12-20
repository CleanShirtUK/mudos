import QtQuick
import Mudos

// The dock: the seven spaces, a divider, then recently played games. The
// selected tile swells and its neighbours with it, its name floats above,
// and a running game has a small triangle under it. A opens a space or plays
// a game; up goes to the open window.
FocusScope {
    id: dock
    property var shell
    property int selected: 0
    readonly property real base: 112
    signal openSpace(int index)
    signal toWindow()

    readonly property var spaces: [
        { name: "Games", icon: "gamepad", color: "#2f7fe0", space: 0 },
        { name: "Library", icon: "library", color: "#b8762a", space: 1 },
        { name: "Available", icon: "bag", color: "#3fa63a", space: 2 },
        { name: "Store", icon: "cart", color: "#d0453a", space: 3 },
        { name: "Friends", icon: "people", color: "#2aa3a0", space: 4 },
        { name: "Tools", icon: "tools", color: "#6d7883", space: 5 },
        { name: "System", icon: "gear", color: "#8c949c", space: 6 },
    ]
    GameFilter { id: recent; installedOnly: true; playedOnly: true; sort: "recent" }
    // (Built in a function: as a binding body this crashes qmlcachegen 6.12.)
    function makeItems() {
        const list = spaces.concat([{ divider: true }])
        const n = Math.min(6, recent.count)
        for (let i = 0; i < n; i++) list.push({ name: recent.get(i).title, game: recent.get(i) })
        return list
    }
    readonly property var items: { recent.revision; recent.count; return makeItems() }
    function step(d) {
        let i = selected + d
        if (items[i] && items[i].divider) i += d
        if (i >= 0 && i < items.length) selected = i
    }
    function iconCenter(space) {   // where a space's tile is, for windows to shrink into
        const t = tiles.itemAt(space)
        return t ? t.mapToItem(dock.parent, t.width / 2, t.height / 2) : Qt.point(dock.width / 2, dock.y)
    }

    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Left) { step(-1); event.accepted = true }
        else if (event.key === Qt.Key_Right) { step(1); event.accepted = true }
        else if (event.key === Qt.Key_Up) { toWindow(); event.accepted = true }
        else if (Buttons.is(event, Buttons.a)) {
            const it = items[selected]
            // OBS-01: A opens a game's page; X plays it.
            if (it.game) shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: shell, gameId: it.game.id })
            else openSpace(it.space)
            event.accepted = true
        } else if (event.key === Buttons.x && items[selected].game) {
            shell.launch(items[selected].game.id)
            event.accepted = true
        }
    }

    Rectangle {   // the shelf
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 14 }
        width: row.width + 48
        height: dock.base * 0.62
        radius: 14
        color: Qt.rgba(1, 1, 1, 0.32)
        border.color: Qt.rgba(1, 1, 1, 0.7)
        Rectangle { anchors { fill: parent; margins: 1 } radius: 13; color: "transparent"; border.color: Qt.rgba(0, 0, 0, 0.15) }
    }
    Row {
        id: row
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 34 }
        spacing: 10
        Repeater {
            id: tiles
            model: dock.items
            Item {
                id: tile
                required property var modelData
                required property int index
                readonly property real d: Math.abs(index - dock.selected)
                readonly property real swell: dock.activeFocus ? Math.max(0, 1 - d / 2.4) : (d === 0 ? 0.3 : 0)
                property real size: modelData.divider ? 4 : dock.base * (1 + 0.55 * swell)
                Behavior on size { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
                width: modelData.divider ? 14 : size
                height: modelData.divider ? dock.base * 0.7 : size
                anchors.bottom: parent.bottom

                Rectangle {   // divider
                    visible: !!tile.modelData.divider
                    anchors.centerIn: parent
                    width: 2; height: parent.height
                    color: Qt.rgba(0, 0, 0, 0.35)
                }
                Item {   // a space: a gel tile with its symbol
                    visible: !!tile.modelData.icon
                    anchors.fill: parent
                    Rectangle {
                        anchors { fill: parent; margins: parent.width * 0.06 }
                        radius: width * 0.22
                        border.color: Qt.darker(tile.modelData.color || "#888", 1.6)
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: Qt.lighter(tile.modelData.color || "#888", 1.55) }
                            GradientStop { position: 0.5; color: tile.modelData.color || "#888" }
                            GradientStop { position: 1.0; color: Qt.darker(tile.modelData.color || "#888", 1.35) }
                        }
                        Rectangle {
                            anchors { left: parent.left; right: parent.right; top: parent.top; margins: parent.width * 0.06 }
                            height: parent.height * 0.45
                            radius: parent.radius * 0.8
                            gradient: Gradient {
                                GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.75) }
                                GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0.08) }
                            }
                        }
                        Image {
                            anchors.centerIn: parent
                            width: parent.width * 0.56; height: width
                            source: tile.modelData.icon ? "qrc:/qt/qml/Mudos/icons/" + tile.modelData.icon + ".svg" : ""
                            sourceSize: Qt.size(192, 192)
                        }
                    }
                }
                Rounded {   // a game: its cover
                    visible: !!tile.modelData.game
                    anchors { fill: parent; margins: parent.width * 0.06 }
                    radius: 10
                    GameArt {
                        anchors.fill: parent
                        decodeSize: Qt.size(220, 220)
                        art: tile.modelData.game ? tile.modelData.game.art : ({})
                        title: tile.modelData.game ? tile.modelData.game.title : ""
                        provider: tile.modelData.game ? tile.modelData.game.provider : ""
                    }
                }
                Canvas {   // running: a small triangle under the tile
                    visible: !!tile.modelData.game && dock.shell && dock.shell.runningId === tile.modelData.game.id
                    anchors { horizontalCenter: parent.horizontalCenter; top: parent.bottom; topMargin: 6 }
                    width: 14; height: 8
                    onPaint: { const c = getContext("2d"); c.fillStyle = "#111"; c.beginPath(); c.moveTo(0, 8); c.lineTo(7, 0); c.lineTo(14, 8); c.fill() }
                }
                Rectangle {   // the name, floating above
                    visible: tile.index === dock.selected && dock.activeFocus && !tile.modelData.divider
                    anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.top; bottomMargin: 14 }
                    width: label.implicitWidth + 36; height: label.implicitHeight + 14
                    radius: height / 2
                    color: Qt.rgba(0, 0, 0, 0.72)
                    Text {
                        id: label
                        anchors.centerIn: parent
                        text: tile.modelData.name || ""
                        color: "white"
                        font.family: Theme.font
                        font.pixelSize: Theme.textBody
                        font.weight: Font.Bold
                    }
                }
            }
        }
    }
}
