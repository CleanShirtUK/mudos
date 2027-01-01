import QtQuick
import Mudos

// A game to keep for nothing, in the hard-edged Store: its picture as wide as
// the page, its name over the foot of it, the store and the last day.
Item {
    id: tile
    property var game: ({})
    property bool selected: false
    signal activated()
    readonly property var best: { const o = game.offers || []; return o.find(x => x.store === game.best) || o[0] || {} }
    z: selected ? 2 : 1
    Rectangle {
        visible: tile.selected && Theme.hard
        anchors { fill: parent; leftMargin: 12; topMargin: 12; rightMargin: -12; bottomMargin: -12 }
        color: Theme.accent
    }
    Rectangle { anchors.fill: parent; radius: Theme.radius; color: Theme.surface }
    Rounded {
        id: face
        anchors.fill: parent
        GameArt {
            anchors.fill: parent
            kind: "hero"
            art: ({ cover: (tile.game.art || {}).cover || "", landscape: (tile.game.art || {}).wide || "", hero: (tile.game.art || {}).hero || (tile.game.art || {}).wide || "" })
            provider: tile.best.store || "other"
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.3; color: Theme.fade(Theme.background, 0) }
                GradientStop { position: 1.0; color: Theme.fade(Theme.background, 0.88) }
            }
        }
    }
    Column {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 40; rightMargin: 40; bottomMargin: 36 }
        spacing: 12
        HeroTitle { width: parent.width; text: tile.game.title || "" }
        Facts {
            width: parent.width
            spacing: 12
            items: [{ icon: "bag", text: tile.game.freeFrom ? qsTr("Free from %1").arg(Format.date(new Date(tile.game.freeFrom)))
                                       : tile.best.store ? qsTr("Free on %1").arg(Format.providerName(tile.best.store)) : "" },
                    { icon: "calendar", text: tile.best.until ? qsTr("Until %1").arg(Format.date(new Date(tile.best.until))) : "" }]
        }
    }
    CoverGlass { anchors.fill: parent; picture: face; shown: tile.selected }
    Rectangle { visible: Theme.hard; anchors.fill: parent; color: "transparent"; border.width: Theme.edge; border.color: Theme.text }
    TapHandler { onTapped: { Ui.touchMode = true; tile.activated() } }
}
