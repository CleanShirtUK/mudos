import QtQuick
import Mudos

// Home: installed games, most recent first, each cover held in a slab of
// glass; the selected game's art fills the scene behind, so every slab bends
// it. A plays, X opens its page.
FocusScope {
    id: tab
    property var shell
    readonly property var current: row.currentItem && row.count ? row.currentItem.game : null
    readonly property bool currentRunning: !!current && shell && shell.runningId === current.id
    onCurrentChanged: if (activeFocus || visible) Ui.liquidHero = current
    onVisibleChanged: if (visible) Ui.liquidHero = current

    GameFilter {
        id: games
        installedOnly: true
        sort: "recent"
        onCountChanged: if (count && (row.currentIndex < 0 || row.currentIndex >= count)) row.currentIndex = 0
    }
    Column {
        visible: !!tab.current
        x: Theme.margin; y: 210
        width: parent.width - 2 * Theme.margin
        spacing: 12
        Text {
            width: parent.width
            text: tab.current ? tab.current.title : ""
            color: "white"
            font.family: Theme.displayFont
            font.pixelSize: Theme.textHero
            font.weight: Font.Bold
            elide: Text.ElideRight
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
        }
        Text {
            text: {
                const g = tab.current
                if (!g) return ""
                if (tab.currentRunning) return "Paused · " + Format.sourceName(g)
                const parts = [Format.sourceName(g)]
                if (g.lastPlayed) parts.push("Played " + Format.ago(g.lastPlayed))
                if (g.playtime >= 60) parts.push(Format.duration(g.playtime))
                return parts.join("  ·  ")
            }
            color: Qt.rgba(1, 1, 1, 0.85)
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }
    ListView {
        id: row
        focus: true
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; bottomMargin: 140 }
        height: 420
        orientation: ListView.Horizontal
        leftMargin: Theme.margin; rightMargin: Theme.margin
        spacing: 34
        model: games
        clip: false
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: Theme.margin
        preferredHighlightEnd: width - Theme.margin - 300
        highlightMoveDuration: Theme.normal
        keyNavigationEnabled: true
        cacheBuffer: 1200
        delegate: Item {
            id: card
            required property var model
            readonly property var game: model.game
            readonly property bool chosen: ListView.isCurrentItem && row.activeFocus
            width: 236; height: 380
            anchors.verticalCenter: parent ? parent.verticalCenter : undefined
            scale: chosen ? 1.1 : 1
            z: chosen ? 2 : 1
            Behavior on scale { SpringAnimation { spring: 4; damping: 0.3 } }
            LiquidGlass {   // the slab the cover sits in
                anchors { fill: parent; margins: -24 }
                radius: 40
                bevel: 30
                refraction: card.chosen ? 80 : 45
                aberration: card.chosen ? 1.3 : 0.8
                frost: 3
                shine: card.chosen ? 1.4 : 0.9
                tint: card.chosen ? Theme.fade(Theme.accent, 0.18) : Qt.rgba(1, 1, 1, 0.05)
            }
            Rounded {
                anchors.fill: parent
                radius: 20
                GameArt { anchors.fill: parent; art: card.game.art; title: card.game.title; provider: card.game.provider }
            }
        }
        Keys.onPressed: (event) => {
            if (!tab.current) {
                if (Buttons.is(event, Buttons.a)) { tab.shell.showTab(2); event.accepted = true }
                return
            }
            if (Buttons.is(event, Buttons.a)) { tab.shell.launch(tab.current.id); event.accepted = true }
            else if (event.key === Buttons.x) {
                tab.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: tab.shell, gameId: tab.current.id })
                event.accepted = true
            } else if (event.key === Buttons.y && tab.currentRunning) { tab.shell.quitGame(); event.accepted = true }
        }
    }
    Text {
        visible: games.count === 0
        anchors.centerIn: parent
        text: "No games installed yet"
        color: "white"; font.family: Theme.displayFont; font.pixelSize: Theme.textTitle; font.weight: Font.Bold
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 48 }
        hints: !tab.current ? [{ button: "a", text: "Open Available" }]
             : tab.currentRunning ? [{ button: "a", text: "Resume" }, { button: "y", text: "Quit game" }, { button: "x", text: "Details" }]
             : [{ button: "a", text: "Play" }, { button: "x", text: "Details" }]
    }
}
